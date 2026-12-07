#!/usr/bin/env python3
"""PR125/127 targeted historical DAY gap repair; no historical minute audit.

Reproduce the two frozen samples from their actual reader algorithm. Local
evidence only: missing keys stay unknown until a dated source supports them.
QMT positive traded DAY candidates must match same-stock/year raw-price,
quantity, amount and timestamp conventions, AND both existing higher-period
aggregates before physical annual append. Never overwrite a purchased bar.
"""
from __future__ import annotations
import argparse,csv,json,math,os,re,shutil
from collections import Counter,defaultdict
from datetime import date,datetime,timedelta
from hashlib import sha256
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import local_layout as L
import live_sync as LIVE
import market_month_storage as S
import qmt_backtest_bulk_private as Q
from qmt_1m_probe import parse_time
import prepare_paid241_nov_replacement as P
import rollup_week_month as R

SCOPES=((2011,2020,64,2432,17606),(2021,2025,256,1212,16476))
FIELDS=tuple(L.COLS[2:])
FORMAT="backtest_pr125_pr127_targeted_day_v1"

def require(ok,reason):
    if not ok: raise ValueError(reason)

def group(sym):
    if re.fullmatch(r"SH(?:60|68)\d{4}",sym): return "SH"
    if re.fullmatch(r"SZ(?:00|30)\d{4}",sym): return "SZ"
    return None

def choose(days,per_exchange):
    initial=sorted(days)[:12]
    require(len(initial)==12,"FROZEN_SAMPLE_INITIAL_DATES")
    eligible=set.intersection(*(days[d] for d in initial))
    selected=[]
    for ex in ("SH","SZ"):
        codes=sorted((s for s in eligible if group(s)==ex),
                     key=lambda s:(sha256(("PR093-EARLY-2024:"+s).encode()).hexdigest(),s))
        require(len(codes)>=per_exchange,"FROZEN_SAMPLE_UNIVERSE")
        selected.extend(codes[:per_exchange])
    return tuple(selected)

def aliases(symbols):
    a=[]
    for s in symbols:
        ex,n=s[:2],s[2:]
        long={"SH":"XSHG","SZ":"XSHE","BJ":"BSE"}[ex]
        a.append(s)
        for sep in (".",":","-"):
            a.extend((n+sep+ex,n+sep+long))
    return sorted(set(a))

def annual(base,period,year):
    p=base/period/(str(year)+".parquet")
    require(p.is_file() and not p.is_symlink(),"MISSING_ANNUAL:"+str(p))
    require(not any((base/period/f"{year}-{m:02}.parquet").exists()
                    for m in range(1,13)),"ANNUAL_MONTHLY_COEXISTENCE")
    return p

def selected_rows(path,symbols,columns=L.COLS):
    d=ds.dataset(str(path),format="parquet")
    L.validate_schema(d.schema)
    # Read only actual matching aliases; no minute or all-period scan.
    names=set()
    for batch in d.scanner(columns=["symbol"],batch_size=131072).to_batches():
        for raw in pc.unique(batch.column(0)).to_pylist():
            if L.normal_symbol(raw) in symbols: names.add(raw)
    if names:
        yield from (row for batch in d.scanner(columns=list(columns),
                   filter=ds.field("symbol").isin(sorted(names)),batch_size=65536).to_batches()
                    for row in batch.to_pylist())

def inventory(base,first,last,per,emit,*,frozen=None):
    if frozen is None:
        p=annual(base,"day",first);d=ds.dataset(str(p),format="parquet")
        discovery=defaultdict(set)
        lo=int(datetime(first,1,1,tzinfo=L.UTC8).timestamp()*1000)
        hi=int(datetime(first,3,1,tzinfo=L.UTC8).timestamp()*1000)
        for batch in d.scanner(columns=["ts","symbol"],filter=(ds.field("ts")>=lo)&(ds.field("ts")<hi)).to_batches():
            for r in batch.to_pylist():
                sym=L.normal_symbol(r["symbol"])
                if group(sym): discovery[L.market_ts_day(r["ts"])].add(sym)
        selected=choose(discovery,per)
    else:
        selected=tuple(frozen)
        require(len(selected)==2*per and len(set(selected))==2*per
                and Counter(group(s) for s in selected)=={"SH":per,"SZ":per},"FROZEN_SAMPLE_INVALID")
    wanted=set(selected)
    rows={s:{} for s in selected};sessions={};hashes={}
    for y in range(first,last+1):
        p=annual(base,"day",y);hashes[y]=L.hash_file(p)
        d=ds.dataset(str(p),format="parquet");L.validate_schema(d.schema)
        dates=set();names=set()
        for b in d.scanner(columns=["ts","symbol"],batch_size=131072).to_batches():
            dates.update(L.market_ts_day(t) for t in pc.unique(b.column(0)).to_pylist())
            names.update(v for v in pc.unique(b.column(1)).to_pylist() if L.normal_symbol(v) in wanted)
        require(dates and all(t.year==y and t.weekday()<5 for t in dates),"DAY_DATE_SCOPE")
        sessions[y]=dates
        if names:
            for b in d.scanner(columns=list(L.COLS),filter=ds.field("symbol").isin(sorted(names)),
                               batch_size=65536).to_batches():
                for r in b.to_pylist():
                    sym=L.normal_symbol(r["symbol"]);day=L.market_ts_day(r["ts"])
                    require(day not in rows[sym] and valid(r,False),"INVALID_OR_DUPLICATE_SAMPLE_DAY")
                    rows[sym][day]=r
        require(L.hash_file(p)==hashes[y],"SAMPLE_SOURCE_CHANGED")
        emit("BACKTEST_DAY_SAMPLE_YEAR="+json.dumps({"year":y,"sessions":len(dates),
             "sample_missing":sum(len(dates-set(rows[s])) for s in selected)}))
    return selected,rows,sessions,hashes

def valid(r,traded=True):
    try:
        o,h,l,c,v,a=(float(r[k]) for k in FIELDS)
        return (all(math.isfinite(x) for x in (o,h,l,c,v,a)) and
                0<l<=min(o,c)<=max(o,c)<=h and min(v,a)>=0 and
                (not traded or min(v,a)>0))
    except (ValueError,TypeError,KeyError): return False

def day_stamp(raw):
    s=str(raw).strip()
    if re.fullmatch(r"\d{8}",s): return datetime.strptime(s,"%Y%m%d").replace(tzinfo=L.UTC8)
    if re.fullmatch(r"\d{13}\.0",s): raw=int(float(s))
    return parse_time(raw)

def qmt_rows(frame,start,end):
    if frame is None or not hasattr(frame,"iterrows"): return {}
    out={}
    for idx,r in frame.iterrows():
        d=Q.parse_daily_date(r["time"] if "time" in frame.columns else idx)
        require(start<=d<=end and d not in out,"QMT_DAY_WINDOW_OR_DUPLICATE")
        vals={f:float(r[f]) for f in FIELDS}
        # Zero-turnover rows are evidence only, never candidates.
        out[d]=vals
    return out

def close(a,b,rel=.005,absolute=.02):
    return math.isclose(float(a),float(b),rel_tol=rel,abs_tol=absolute)

def calibrate(original,raw):
    """All available positive overlap; five minimum, unique factors.
    A single mismatching price/quantity anchor blocks that stock-year.
    """
    common=sorted(d for d in set(original)&set(raw)
                  if valid(original[d]) and valid(raw[d]))
    if len(common)<5: return None
    if any(not all(close(original[d][f],raw[d][f],.001,.015) for f in FIELDS[:4])
           for d in common): return None
    vols=[k for k in (1.,100.,.01) if all(close(original[d]["volume"],raw[d]["volume"]*k,.01,100.) for d in common)]
    amts=[k for k in (1.,1000.,.001) if all(close(original[d]["amount"],raw[d]["amount"]*k,.01,1000.) for d in common)]
    offsets={original[d]["ts"]-int(datetime(d.year,d.month,d.day,tzinfo=L.UTC8).timestamp()*1000) for d in common}
    if len(vols)!=1 or len(amts)!=1 or len(offsets)!=1: return None
    offset=next(iter(offsets))
    if not 0<=offset<86400000: return None
    return {"volume_factor":vols[0],"amount_factor":amts[0],"day_offset_ms":offset,
            "anchors":len(common),"first_anchor":str(common[0]),"last_anchor":str(common[-1])}

def candidate(symbol,d,raw,gate):
    row={"symbol":symbol,"ts":int(datetime(d.year,d.month,d.day,tzinfo=L.UTC8).timestamp()*1000)+gate["day_offset_ms"],
         **{f:float(raw[f]) for f in FIELDS}}
    row["volume"]*=gate["volume_factor"];row["amount"]*=gate["amount_factor"]
    require(valid(row),"INVALID_CANDIDATE")
    return row

def life_date(value):
    s=str(value or "").strip()
    if not re.fullmatch(r"\d{8}",s) or s in ("00000000","99999999","20991231"): return None
    try: return datetime.strptime(s,"%Y%m%d").date()
    except ValueError: return None

def classify(d,raw,gate,observed,meta):
    if raw is not None:
        if valid(raw): return "TRADED_DAY_CANDIDATE" if gate else "TRADED_BUT_BASIS_UNPROVEN"
        if raw.get("volume")==0 and raw.get("amount")==0: return "SOURCE_ZERO_TURNOVER_NOT_CONFIRMED_SUSPENSION"
        return "SOURCE_INVALID_BAR"
    opened=life_date(meta.get("OpenDate"));expired=life_date(meta.get("ExpireDate"))
    if observed and opened and opened<=min(observed) and d<opened:
        return "PRELISTING_PROVIDER_METADATA"
    if observed and expired and expired>=max(observed) and d>expired:
        return "POST_EXPIRY_PROVIDER_METADATA"
    return "UNKNOWN_NO_TRADED_SOURCE"

def rollup_gate(base,year,original,candidates):
    """Only publish a DAY addition if both purchased week/month already
    reconcile with the completed daily aggregate. No overwriting those bars.
    Boundary ISO weeks are held for explicit cross-year evidence.
    """
    syms={s for s,d in candidates}
    if not syms:return set(),{},{}
    daily={(s,d):r for s in syms for d,r in original[s].items() if d.year==year}
    current={**daily,**candidates};confirmed=set(candidates)
    evidence={};source_hashes={}
    for period in ("week","month"):
        p=annual(base,period,year);digest=L.hash_file(p)
        bars=list(selected_rows(p,syms))
        require(L.hash_file(p)==digest,"ROLLUP_SOURCE_CHANGED")
        source_hashes[str(p)]=digest
        matches=defaultdict(list)
        for r in bars:
            s=L.normal_symbol(r["symbol"]);d=L.market_ts_day(r["ts"])
            matches[(s,R.period_key(d,period))].append(r)
        buckets=defaultdict(list)
        for (s,d),r in current.items():
            buckets[(s,R.period_key(d,period))].append((d,r))
        for k in candidates:
            s,d=k;key=R.period_key(d,period)
            if period=="week" and (R.start_of(key,period).year!=year or
                                    (R.next_start(key,period)-timedelta(days=1)).year!=year):
                confirmed.discard(k);evidence.setdefault(k,[]).append("CROSS_YEAR_WEEK");continue
            raw=sorted(buckets[(s,key)]);rs=[r for _,r in raw]
            agg={"open":rs[0]["open"],"high":max(r["high"] for r in rs),
                 "low":min(r["low"] for r in rs),"close":rs[-1]["close"],
                 "volume":math.fsum(r["volume"] for r in rs),"amount":math.fsum(r["amount"] for r in rs)}
            old=matches[(s,key)]
            ok=(len(old)==1 and L.market_ts_day(old[0]["ts"])==raw[-1][0] and R.all_match(agg,old[0]))
            if not ok: confirmed.discard(k);evidence.setdefault(k,[]).append(period.upper()+"_NOT_RECONCILED")
    # No partial publication of a bucket that was validated using ALL its
    # candidates: propagate exclusions until the selected subset is closed.
    while True:
        blocked=set(candidates)-confirmed
        badweeks={(s,R.period_key(d,"week")) for s,d in blocked}
        badmonths={(s,R.period_key(d,"month")) for s,d in blocked}
        drop={k for k in confirmed if (k[0],R.period_key(k[1],"week")) in badweeks or
              (k[0],R.period_key(k[1],"month")) in badmonths}
        if not drop: break
        for k in drop: evidence.setdefault(k,[]).append("RELATED_BUCKET_NOT_RECONCILED")
        confirmed-=drop
    return confirmed,evidence,source_hashes

def apply_year(base,year,items,old_sha,work):
    """Append exact missing stockdays, preserve every old row, atomic per year.
    Immutable pre/post hashes and backup make interrupted replay distinguishable.
    """
    p=annual(base,"day",year);folder=work/"annual_repairs"/str(year)/old_sha
    folder.mkdir(parents=True,exist_ok=True);journal=folder/"journal.json"
    keys={(L.normal_symbol(r["symbol"]),L.market_ts_day(r["ts"])) for r in items}
    require(len(keys)==len(items),"CANDIDATE_DUPLICATE")
    require(not journal.exists(),"EXISTING_YEAR_REPAIR_JOURNAL_REVIEW_REQUIRED:"+str(year))
    require(L.hash_file(p)==old_sha,"ANNUAL_DAY_CHANGED")
    require(not any((L.normal_symbol(r["symbol"]),L.market_ts_day(r["ts"])) in keys
                    for r in selected_rows(p,{s for s,d in keys},("ts","symbol"))),"DAY_KEY_ALREADY_EXISTS")
    scratch=folder/"day.parquet"
    require(not scratch.exists() and not scratch.is_symlink(),"ANNUAL_STAGE_EXISTS")
    with pq.ParquetFile(p) as pf:
        schema=pf.schema_arrow;L.validate_schema(schema)
        require(set(schema.names)==set(L.COLS),"UNSUPPORTED_EXTRA_DAY_COLUMNS")
        old_n=pf.metadata.num_rows
        # Preserve actual raw symbol spelling per security, not a new alias.
        names=defaultdict(set)
        for r in selected_rows(p,{s for s,d in keys},("symbol","ts")):
            names[L.normal_symbol(r["symbol"])].add(r["symbol"])
        require(all(len(names[s])==1 for s,d in keys),"AMBIGUOUS_SYMBOL_STYLE")
        extra=pa.Table.from_pylist([{**r,"symbol":next(iter(names[L.normal_symbol(r["symbol"])]))}
                                   for r in sorted(items,key=lambda r:(r["symbol"],r["ts"]))],schema=schema)
        with pq.ParquetWriter(scratch,schema,compression="zstd") as w:
            for b in pf.iter_batches(batch_size=65536): w.write_batch(b)
            w.write_table(extra,row_group_size=len(items))
    # Full old logical prefix readback, new suffix exact; no old value changed.
    with pq.ParquetFile(p) as src,pq.ParquetFile(scratch) as dst:
        require(dst.metadata.num_rows==old_n+len(items) and src.schema_arrow==dst.schema_arrow,"ANNUAL_STAGE_FOOTER")
        import itertools
        # Read back by written row groups; streaming old values, no huge key set.
        for i,b in enumerate(src.iter_batches(batch_size=65536)):
            require(dst.read_row_group(i).equals(pa.Table.from_batches([b]),check_metadata=False),"ANNUAL_OLD_PREFIX_DRIFT")
        require(dst.read_row_group(dst.num_row_groups-1).equals(extra,check_metadata=False),"ANNUAL_NEW_SUFFIX_DRIFT")
    require(L.hash_file(p)==old_sha,"ANNUAL_DAY_CHANGED_DURING_STAGE")
    new_sha=L.hash_file(scratch);backup=folder/("before-"+old_sha[:16]+".parquet")
    P.backup_once(p,backup,old_sha)
    S._save(journal,{"format":FORMAT,"year":year,"old":old_sha,"new":new_sha,
                    "backup":str(backup),"rows_added":len(items),"keys":[[s,str(d)] for s,d in sorted(keys)]})
    temp=p.with_name(p.name+".backtest-day-repair.part")
    require(not temp.exists() and not temp.is_symlink(),"ANNUAL_SWAP_TEMP_EXISTS")
    shutil.copyfile(scratch,temp)
    require(L.hash_file(temp)==new_sha and L.hash_file(p)==old_sha,"ANNUAL_SWAP_PRECHECK")
    os.replace(temp,p)
    require(L.hash_file(p)==new_sha,"ANNUAL_SWAP_POSTCHECK")
    S._save(folder/"complete.json",{"format":FORMAT,"journal_sha256":L.hash_file(journal)})
    return len(items)

def existing_h5_evidence():
    """Reuse only the 2016 partition of the prior sealed 22,274 key snapshot.
    22,273 of its keys are in 2026, outside the historical PR samples.
    Never convert the private H5 candidate or treat it as certified units.
    """
    root=Path(__file__).resolve().parents[1]/"H5ParquetReconciler"/"work"/"unified_parquet"/"candidate_snapshots"
    result={}
    if not root.is_dir() or root.is_symlink():return result
    for mf in sorted(root.glob("candidates_*/manifest.json")):
        if mf.is_symlink() or mf.parent.is_symlink():continue
        try:
            doc=S._json(mf)
            if (doc.get("source_version_sha256")!="e53e076f4eabf80a987d4e6e0bd7e4c239a8ea947f26a13cd455b66e39528b23"
                    or doc.get("total_h5_only_candidate_rows")!=22274
                    or doc.get("candidate_source_units_certified") is not False):continue
            part=doc["partitions"]["2016"]
            if part["relative_file"]!="year=2016/day.parquet" or part["rows"]!=1:continue
            p=mf.parent/"year=2016"/"day.parquet"
            if not p.is_file() or p.is_symlink() or L.hash_file(p)!=part["sha256"]:continue
            rr=pq.read_table(p,columns=["ts","symbol"]).to_pylist()
            if len(rr)!=1:continue
            k=(L.normal_symbol(rr[0]["symbol"]),L.market_ts_day(rr[0]["ts"]))
            result[k]={"source":"prior private H5 key candidate; units not certified",
                       "partition_sha256":part["sha256"]}
        except (ValueError,OSError,KeyError):continue
    return result

def run(root,work,*,download_budget=0,apply=False,emit=print):
    from xtquant import xtdata
    base=L.storage_root(root);work=Path(work)
    require(work.name=="backtest_targeted_repair" and not work.is_symlink(),"PRIVATE_WORK_SCOPE")
    work.mkdir(parents=True,exist_ok=True)
    all_results=[];remaining=download_budget
    run_dir=work/("run-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    run_dir.mkdir(exist_ok=False)
    frozen_dir=work/"frozen_samples";frozen_dir.mkdir(exist_ok=True)
    h5_candidates=existing_h5_evidence()
    attempts_dir=work/"download_attempts";attempts_dir.mkdir(exist_ok=True)
    for first,last,per,prior_sessions,prior_missing in SCOPES:
        sample_path=frozen_dir/f"PR-{first}-{last}.json"
        frozen=None
        if sample_path.exists():
            old_sample=S._json(sample_path)
            require(old_sample.get("format")==FORMAT and old_sample.get("scope")==[first,last],"FROZEN_SAMPLE_IDENTITY")
            frozen=old_sample["symbols"]
        selected,rows,sessions,hashes=inventory(base,first,last,per,emit,frozen=frozen)
        observed_missing=sum(len(ds-set(rows[s])) for ds in sessions.values() for s in selected)
        emit("BACKTEST_SAMPLE_RECONCILIATION="+json.dumps({"scope":[first,last],"sample":len(selected),
             "observed_sessions":sum(map(len,sessions.values())),"original_sessions":prior_sessions,
             "missing":observed_missing,"original_missing":prior_missing,
             "aggregate_matches_original":observed_missing==prior_missing and sum(map(len,sessions.values()))==prior_sessions}))
        if frozen is None:
            S._save(sample_path,{"format":FORMAT,"scope":[first,last],"symbols":list(selected),
                "initial_annual_source_sha256":{str(k):v for k,v in hashes.items()},
                "reconstructed_aggregate_matches_pr":observed_missing==prior_missing and sum(map(len,sessions.values()))==prior_sessions})
        # Explicit historical exchange calendar independent of Parquet date presence.
        calendar={};calendar_unverified={}
        for year in range(first,last+1):
            start,end=date(year,1,1),date(year,12,31)
            try:
                actual=set(Q.read_calendar_before_download(xtdata,start,end))
                require(sessions[year]<=actual,"SOURCE_DATE_NOT_IN_QMT_CALENDAR:"+str(year))
                calendar[year]=actual
            except Exception as exc:
                # Preserve original exact missing sample even if QMT calendar
                # service lacks a historical year. No apply for that year.
                calendar[year]=set(sessions[year])
                calendar_unverified[year]=str(exc)[:180]
                emit("BACKTEST_CALENDAR_UNVERIFIED="+json.dumps({"year":year,"reason":calendar_unverified[year]}))
        meta={}
        for s in selected:
            try:
                detail=xtdata.get_instrument_detail(s[2:]+"."+s[:2])
                meta[s]=detail if isinstance(detail,dict) else {}
            except Exception: meta[s]={}
        sample_dir=run_dir/f"sample-{first}-{last}";sample_dir.mkdir(exist_ok=False)
        life=[]
        for sym in selected:
            m=meta[sym]
            dates=[str(d) for d in (life_date(m.get("OpenDate")),life_date(m.get("ExpireDate"))) if d is not None]
            life.append({"symbol":sym,"provider_OpenDate":str(m.get("OpenDate","")),
                "provider_ExpireDate":str(m.get("ExpireDate","")),
                "provider_metadata_present":bool(m),"usable_dated_fields":len(dates),
                "first_observed_sample_day":str(min(rows[sym])) if rows[sym] else None,
                "last_observed_sample_day":str(max(rows[sym])) if rows[sym] else None,
                "source":"QMT current metadata, not complete historical PIT identity"})
        S._save(sample_dir/"lifecycle.json",{"records":life,"historical_lifecycle_certified":False})
        S._save(sample_dir/"calendar.json",{"source":"QMT SH trading calendar; not purchased bar dates",
            "unverified_years":{str(k):v for k,v in calendar_unverified.items()},
            "years":{str(y):[str(d) for d in sorted(days)] for y,days in calendar.items()}})
        for year in range(first,last+1):
            start,end=date(year,1,1),date(year,12,31)
            gaps={s:calendar[year]-set(rows[s]) for s in selected}
            wanted=[s for s in selected if gaps[s]]
            found={};errors={}
            for i in range(0,len(wanted),20):
                group=wanted[i:i+20];codes=[s[2:]+"."+s[:2] for s in group]
                try: frames=Q.read_qmt(xtdata,codes,"1d",start,end)
                except Exception as exc:
                    frames={};errors.update({s:str(exc)[:180] for s in group})
                for s,code in zip(group,codes):
                    try: found[s]=qmt_rows(frames.get(code),start,end)
                    except Exception as exc: found[s]={};errors[s]=str(exc)[:180]
                # Download only bounded still-empty within-observed-span keys.
                need=[s for s in group if not (attempts_dir/f"{year}-{s}.json").exists() and
                    any(d not in found[s] and min(rows[s])<=d<=max(rows[s]) for d in gaps[s])]
                if year in calendar_unverified: need=[]
                if need and remaining>0:
                    sub=need[:remaining];remaining-=len(sub)
                    dl=[s[2:]+"."+s[:2] for s in sub]
                    try:
                        for sym in sub:
                            attempt=attempts_dir/f"{year}-{sym}.json"
                            with attempt.open("x",encoding="utf-8") as out:
                                json.dump({"year":year,"symbol":sym,"period":"1d","start":str(start),"end":str(end)},out)
                                out.flush();os.fsync(out.fileno())
                        xtdata.download_history_data2(dl,period="1d",start_time=start.strftime("%Y%m%d"),
                            end_time=end.strftime("%Y%m%d"),callback=None,incrementally=False)
                        fresh=Q.read_qmt(xtdata,dl,"1d",start,end)
                        for s,code in zip(sub,dl): found[s]=qmt_rows(fresh.get(code),start,end)
                    except Exception as exc: errors.update({s:str(exc)[:180] for s in sub})
            candidates={};records={}
            for s in wanted:
                raw=found.get(s,{})
                original={d:r for d,r in rows[s].items() if d.year==year}
                gate=calibrate(original,raw)
                for d in sorted(gaps[s]):
                    status=classify(d,raw.get(d),gate,rows[s],meta[s])
                    k=(s,d);records[k]={"sample":f"{first}-{last}","symbol":s,"day":str(d),
                        "prior_h5_private_candidate_evidence":h5_candidates.get(k),
                        "original_pr_calendar":d in sessions[year],"classification":status,
                        "source_error":errors.get(s),"calibration":gate if status.startswith("TRADED") else None}
                    if status=="TRADED_DAY_CANDIDATE":
                        if year in calendar_unverified:
                            records[k]["classification"]="TRADED_DAY_CALENDAR_UNVERIFIED"
                        elif not gate["first_anchor"]<=str(d)<=gate["last_anchor"]:
                            records[k]["classification"]="TRADED_DAY_OUTSIDE_CALIBRATION_ANCHORS"
                        else:
                            candidates[k]=candidate(s,d,raw[d],gate)
            # Exact independently supported candidates; existing weekly/monthly
            # data must reconcile or the candidate is retained privately.
            try:
                ok,reasons,rollup_hashes=rollup_gate(base,year,rows,candidates)
            except (ValueError,OSError,KeyError) as exc:
                ok=set();reasons={k:["ROLLUP_GATE_UNAVAILABLE:"+str(exc)[:160]] for k in candidates};rollup_hashes={}
                emit("BACKTEST_ROLLUP_GATE_HELD="+json.dumps({"year":year,"reason":str(exc)[:200]}))
            for k in candidates:
                records[k]["classification"]="CONFIRMED_MISSING_DAY_ROLLUP_MATCH" if k in ok else "TRADED_DAY_ROLLUP_UNRESOLVED"
                records[k]["rollup_reasons"]=reasons.get(k,[])
            folder=sample_dir
            S._save(folder/f"{year}-gaps.json",{"format":FORMAT,"year":year,
                "source_day_sha256":hashes[year],"records":list(records.values()),
                "calendar":[str(d) for d in sorted(calendar[year])],"calendar_qmt_verified":year not in calendar_unverified,"sample_symbols":list(selected)})
            if candidates:
                pq.write_table(pa.Table.from_pylist(list(candidates.values()),schema=S.SCHEMA),
                               folder/f"{year}-candidates.parquet",compression="zstd")
            written=0
            if apply and ok:
                with LIVE.exclusive_writer():
                    require(all(L.hash_file(Path(p))==h for p,h in rollup_hashes.items()),"ROLLUP_EVIDENCE_CHANGED_BEFORE_APPLY")
                    written=apply_year(base,year,[candidates[k] for k in sorted(ok)],hashes[year],work)
                for k in ok: records[k]["classification"]="REPAIRED_REAL_TRADED_DAY"
                S._save(folder/f"{year}-gaps.json",{"format":FORMAT,"year":year,
                    "source_day_sha256_before":hashes[year],"source_day_sha256_after":L.hash_file(annual(base,"day",year)),
                    "records":list(records.values()),"calendar":[str(d) for d in sorted(calendar[year])],"sample_symbols":list(selected)})
            counts=Counter(r["classification"] for r in records.values())
            item={"year":year,"sample":len(selected),"original_calendar_missing":sum(len(sessions[year]-set(rows[s])) for s in selected),
                  "calendar_qmt_verified":year not in calendar_unverified,"calendar_matrix_missing":len(records),"classes":dict(counts),"formal_day_rows_added":written,
                  "exact_gap_report":str(folder/f"{year}-gaps.json")}
            all_results.append(item);emit("BACKTEST_DAY_REPAIR_YEAR="+json.dumps(item,sort_keys=True))
    result={"format":FORMAT,"status":"TARGETED_DAY_REPAIR_FINISHED","years":all_results,
            "rows_added":sum(r["formal_day_rows_added"] for r in all_results),
            "download_symbol_year_budget":download_budget,"download_symbol_year_attempts":download_budget-remaining,
            "historical_minutes_modified":False,"week_month_modified":False,"h5_modified":False,
            "run_dir":str(run_dir),"existing_h5_private_candidate_keys":len(h5_candidates),
            "unknown_is_not_suspension":True,"vendor_adjustment_basis_certified":False}
    S._save(work/"last-day-repair.json",result)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--download-budget",type=int,default=0)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    require(0<=a.download_budget<=200,"DOWNLOAD_BUDGET")
    print("BACKTEST_DAY_REPAIR_RESULT="+json.dumps(run(a.root,a.work,download_budget=a.download_budget,apply=a.apply),sort_keys=True),flush=True)

if __name__=="__main__": main()
