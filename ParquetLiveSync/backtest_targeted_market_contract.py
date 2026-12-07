#!/usr/bin/env python3
"""Target the remaining exact 2026 minute exceptions and publish a consumer contract.
No formal file writes, no historical reconversion, no QMT download.
Uses current formal DAY and exact legacy/quarantine keys plus old receipt metadata.
"""
from __future__ import annotations
import argparse,json,math,re
from collections import Counter,defaultdict
from datetime import date,datetime
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
import pyarrow.dataset as ds
import local_layout as L
import market_month_storage as S
import market_derived_cycles as D
import live_sync as LIVE
import update_market as U
import qmt_backtest_bulk_private as Q
import reconcile_paid241_nov_day_exceptions as E
import backtest_targeted_day_repair as H

START=date(2026,10,14);END=date(2026,11,26)
KNOWN9={("2026-11-25",s) for s in
    ("SZ300119","SZ300120","SZ300121","SZ300122","SZ300123","SZ300124","SZ300125","SH605336","SZ300462")}
NOV_EXCEPTION_SHA="940a2b14c3d3d4f2ae324fd6491ce557563f87eb7d1aad590320ccffcdccfa9a"
PERIODS=("1min","5min","15min","30min","60min","day","week","month")

def require(ok,msg):
    if not ok:raise ValueError(msg)

def key(row):
    return str(L.market_ts_day(row["ts"])),L.normal_symbol(row["symbol"])

def month_path(base,period,month):
    p=base/period/(month+".parquet")
    require(p.is_file() and not p.is_symlink(),"MISSING_PHYSICAL_MONTH:"+str(p))
    return p

def day_rows(base,month):
    p=month_path(base,"day",month);before=L.hash_file(p)
    rows={}
    for r in pq.read_table(p,columns=list(L.COLS)).to_pylist():
        k=key(r);require(k not in rows,"DUPLICATE_FORMAL_DAY:"+str(k))
        rows[k]=r
    require(L.hash_file(p)==before,"DAY_CHANGED_DURING_READ")
    return rows,before

def minute_groups(path,keys):
    """Project only known symbols and retain only exact requested keys."""
    symbols={s for d,s in keys};groups=defaultdict(list)
    if not symbols:return groups
    # These are post-migration physical monthly files with known supported
    # symbol styles, unlike unverified purchased annual history.
    dataset=ds.dataset(str(path),format="parquet")
    L.validate_schema(dataset.schema)
    aliases=H.aliases(symbols)
    aliases=sorted(set(aliases)|{x.lower() for x in aliases})
    lo=date.fromisoformat(min(d for d,s in keys))
    hi=date.fromisoformat(max(d for d,s in keys))
    from datetime import timedelta
    begin=int(datetime(lo.year,lo.month,lo.day,tzinfo=L.UTC8).timestamp()*1000)
    finish=hi+timedelta(days=1)
    end=int(datetime(finish.year,finish.month,finish.day,tzinfo=L.UTC8).timestamp()*1000)
    predicate=ds.field("symbol").isin(aliases)&(ds.field("ts")>=begin)&(ds.field("ts")<end)
    for batch in dataset.scanner(columns=list(L.COLS),filter=predicate,batch_size=65536).to_batches():
        for r in batch.to_pylist():
            k=key(r)
            if k in keys: groups[k].append(r)
    return groups

def grid_type(rows):
    labels=[]
    for r in rows:
        t=datetime.fromtimestamp(r["ts"]/1000,L.UTC8)
        if t.second or t.microsecond:return "OFF_MINUTE"
        labels.append((t.hour,t.minute))
    if len(labels)!=len(set(labels)):return "DUPLICATE_MINUTES"
    slots=set(labels)
    if slots==Q.GRID:return "NATIVE_241"
    if slots==Q.GRID-{(9,30)}:return "LEGACY_240"
    return "ABSENT" if not slots else "INCOMPLETE_OR_WRONG_GRID"

def formal_class(rows,ref):
    rows=sorted(rows,key=lambda r:r["ts"])
    grid=grid_type(rows)
    if grid!="NATIVE_241":
        return grid
    if ref is None:return "MINUTES_PRESENT_DAY_ABSENT"
    try:
        U.verify_materialized_ohlc(rows,ref)
        return "FULL_241_DAY_MATCH"
    except ValueError as exc:
        if str(exc) not in ("Independent official DAY materialized OHLC discrepancy: open",
                           "QMT materialized minute extrema exceed official DAY envelope"):
            return "FULL_241_DAY_CONFLICT:"+str(exc)
        try:
            d=E.exception_detail(rows,ref,str(exc))
            if d["classification"]=="ZERO_TURNOVER_QUOTE_ONLY":
                return "FULL_241_ZERO_TURNOVER_QUOTE_ONLY"
        except (ValueError,TypeError,KeyError,IndexError):
            pass
        return "FULL_241_DAY_CONFLICT:"+str(exc)

def old_day_gaps(work,refs):
    folder=work/"qmt_backtest_bulk"/"shards"/"day"
    windows=(("20261014-20261127",943),("20261128-20261130",89))
    records=[];coverage=[]
    for prefix,expected in windows:
        count=0;files=0;seen=set()
        for p in sorted(folder.glob(prefix+"-*.receipt.json")):
            if p.is_symlink():raise ValueError("LINKED_PRIVATE_DAY_RECEIPT")
            doc=S._json(p)
            require(doc.get("format")==Q.FORMAT and doc.get("period")=="1d","DAY_RECEIPT_IDENTITY")
            dates=doc.get("window",[])
            require(len(dates)==2 and "".join(dates[0].split("-"))+"-"+"".join(dates[1].split("-"))==prefix,"DAY_RECEIPT_WINDOW")
            s=L.normal_symbol(doc["stock"])
            require(s not in seen,"DAY_RECEIPT_DUPLICATE_STOCK");seen.add(s)
            cov=doc.get("coverage",{});rejected=cov.get("rejected",{})
            require(isinstance(rejected,dict),"DAY_RECEIPT_REJECTED_SHAPE")
            for d,reason in rejected.items():
                require(dates[0]<=d<=dates[1],"DAY_RECEIPT_GAP_OUTSIDE_WINDOW")
                ref=refs.get((d,s))
                records.append({"day":d,"symbol":s,"prior_qmt_reason":reason,
                    "classification":"FORMAL_DAY_PRESENT" if ref is not None and H.valid(ref)
                    else "FORMAL_DAY_ZERO_OR_INVALID" if ref is not None else "FORMAL_DAY_ABSENT_UNKNOWN"})
                count+=1
            files+=1
        coverage.append({"window":prefix,"receipts":files,"recorded_qmt_gaps":count,
             "prior_expected_gaps":expected,"matches_prior_gap_count":count==expected,
             "receipt_scope_matches_original":files==5225 and count==expected})
    return records,coverage

def latest_state(root,work):
    workspace=work/"market_update";base=L.storage_root(root)
    state=S.state_for(root,workspace=workspace)
    derived=D._ledger(root,workspace)
    entries=state["periods"]["1min"]
    checks={};cutoffs={}
    for p in ("1min",)+D.PERIODS:
        mapping=entries if p=="1min" else derived["months"][p]
        latest=max(mapping) if mapping else None
        if not latest:continue
        info=mapping[latest];target=month_path(base,p,latest)
        days=info.get("days" if p=="1min" else "processed_days",[])
        cutoffs[p]=max(days) if days else None
        checks[p]={"latest_month":latest,"ledger_sha256":info["sha256"],
                   "physical_sha_matches_ledger":L.hash_file(target)==info["sha256"],
                   "rows":pq.ParquetFile(target).metadata.num_rows}
        if p!="1min":
            checks[p]["source_minute_sha_matches"]=info.get("source_month_sha256")==entries[latest]["sha256"]
    day_state=S._json(work/"state.json")
    day_commits=day_state.get("local_month_materializations",{})
    if day_commits:
        k=max(day_commits);entry=day_commits[k];target=base/k
        require(target.resolve()==Path(entry["target"]).resolve(),"DAY_LEDGER_TARGET_CHANGED")
        checks["day"]={"latest_file":k,"physical_sha_matches_ledger":L.hash_file(target)==entry["sha256"]}
        with pq.ParquetFile(target) as pf:
            days={str(L.market_ts_day(t)) for b in pf.iter_batches(columns=["ts"]) for t in set(b.column(0).to_pylist())}
        cutoffs["day"]=max(days) if days else None
    for p in ("week","month"):
        files=sorted(x for x in (base/p).glob("2026-??.parquet") if x.is_file() and not x.is_symlink())
        if files:
            target=files[-1]
            with pq.ParquetFile(target) as pf:
                days={str(L.market_ts_day(t)) for b in pf.iter_batches(columns=["ts"]) for t in set(b.column(0).to_pylist())}
                checks[p]={"latest_file":str(target),"rows":pf.metadata.num_rows,"latest_bar_label":max(days) if days else None}
            cutoffs[p]=max(days) if days else None
    daily_periods=("1min",)+D.PERIODS+("day",)
    latest_common=min(cutoffs[p] for p in daily_periods) if all(cutoffs.get(p) for p in daily_periods) else None
    complete_keys=all(p in checks and checks[p].get("physical_sha_matches_ledger") is True
                      for p in ("1min",)+D.PERIODS+("day",))
    aligned=all(checks.get(p,{}).get("source_minute_sha_matches") is True for p in D.PERIODS)
    recent_coverage=[]
    for path in sorted((workspace/"daily").glob("2026-*.json")):
        if path.stem<"2026-11-27":continue
        rec=S._json(path)
        if rec.get("format")!=U.FORMAT or rec.get("date")!=path.stem:
            raise ValueError("RECENT_DAILY_RECEIPT_IDENTITY")
        accepted=rec["stock_days_accepted"];expected=rec["expected_stock_days"]
        bad=rec["quarantined"]
        require(isinstance(bad,dict) and accepted+len(bad)==expected
                and rec["rows"]==241*accepted and rec["minute_grid_contract"]==S.PAID_241_CONTRACT,
                "RECENT_DAILY_RECEIPT_PARTITION:"+path.stem)
        month=path.stem[:7];m=entries.get(month,{})
        published=("DAILY:"+path.stem+":"+rec["sha256"]) in m.get("sources",[])
        recent_coverage.append({"date":path.stem,"accepted":accepted,"expected":expected,
            "quarantined":bad,"minute_candidate_sha256":rec["sha256"],
            "committed_source_in_ledger":published,
            "derived_dates_credited":all(path.stem in derived["months"][p].get(month,{}).get("processed_days",[]) for p in D.PERIODS),
            "bj_volume_policy_verified":rec.get("bj_daily_gate")==U.BJ_DAILY_GATE if
                rec.get("expected_stockdays_by_market",{}).get("BJ",0) else None})
    # Recent scheduled receipt is execution evidence, never inferred from Ready.
    run=work/"last-afternoon-unified.json"
    receipt=None
    if run.is_file() and not run.is_symlink():
        r=S._json(run)
        receipt={k:r.get(k) for k in ("format","status","invocation","china_start","finished_local","steps_expected","steps_completed","errors","validation","log_path")}
        receipt["receipt_sha256"]=L.hash_file(run)
    first_scheduled_run_after_recovery=bool(receipt and receipt.get("invocation")=="Scheduled"
        and str(receipt.get("china_start",""))[:19]>="2026-12-07T20:05:00")
    return {"cutoffs":cutoffs,"minute_and_day_common_cutoff":latest_common,
            "latest_minute_day_files_match_ledgers":complete_keys,
            "latest_derived_source_sha_aligned":aligned,
            "latest_file_checks":checks,"daily_receipt_coverage":recent_coverage,"last_unified_receipt":receipt,
            "post_cutover_scheduled_receipt_observed":first_scheduled_run_after_recovery,
            "closed_week_month_only":True}

def adjustment_coverage(base):
    root=base/"qmt_extra"/"adjustments";codes=0;rows=0;dates=[]
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            if folder.is_symlink() or not folder.is_dir():continue
            files=sorted(x for x in (folder/"snapshots").glob("*.parquet") if x.is_file() and not x.is_symlink())
            if not files:continue
            latest=files[-1]
            with pq.ParquetFile(latest) as pf:
                require(set(("asof","symbol","item","index","payload_json"))<=set(pf.schema_arrow.names),"ADJUSTMENT_SCHEMA_CHANGED")
                n=pf.metadata.num_rows
                if not n:continue
                codes+=1;rows+=n
                dates.append(latest.name[:10])
    return {"path":str(root),"securities_with_nonempty_latest_snapshot":codes,
            "latest_snapshot_footer_rows_sum":rows,
            "earliest_latest_snapshot_asof":min(dates) if dates else None,
            "latest_snapshot_asof":max(dates) if dates else None,
            "asof_not_event_date":True,"complete_history_or_pit_not_certified":True}

def purchased_factor_coverage(base):
    folder=base/"复权因子"
    if not folder.is_dir() or folder.is_symlink():
        return {"path":str(folder),"status":"NOT_PRESENT"}
    files=sorted(folder.rglob("*.parquet"))
    require(len(files)<=32,"PURCHASED_FACTOR_FOOTER_BUDGET")
    rows=groups=0;mins=[];maxs=[];stats_groups=0;nulls=0;schema=[]
    for p in files:
        require(p.is_file() and not p.is_symlink() and not any(q.is_symlink() for q in p.parents if q.is_relative_to(folder)),
                "PURCHASED_FACTOR_LINKED_PATH")
        with pq.ParquetFile(p) as pf:
            rows+=pf.metadata.num_rows;groups+=pf.metadata.num_row_groups
            schema.append({"file":str(p.relative_to(folder)),"rows":pf.metadata.num_rows,
                "fields":{field.name:str(field.type) for field in pf.schema_arrow}})
            if "d" not in pf.schema_arrow.names:continue
            index=pf.schema_arrow.get_field_index("d")
            for i in range(pf.metadata.num_row_groups):
                st=pf.metadata.row_group(i).column(index).statistics
                if st is None:continue
                if st.has_min_max and type(st.min) is date and type(st.max) is date:
                    mins.append(st.min);maxs.append(st.max);stats_groups+=1
                if st.has_null_count:nulls+=st.null_count
    return {"path":str(folder),"files":len(files),"footer_rows":rows,"row_groups":groups,
        "date_min_from_footer":str(min(mins)) if mins else None,
        "date_max_from_footer":str(max(maxs)) if maxs else None,
        "row_groups_with_date_minmax":stats_groups,
        "reported_null_date_rows_lower_bound":nulls,"file_schema":schema,
        "factor_direction_and_price_adjustment_certified":False,
        "event_coverage_verified":False,"row_values_read":False}

def run(root,work,out,*,cache_budget=5,emit=print):
    root,work,out=map(Path,(root,work,out));base=L.storage_root(root)
    require(out.parent==work and out.name=="backtest_targeted_repair","PRIVATE_REPORT_LOCATION")
    out.mkdir(parents=True,exist_ok=True)
    refs={};day_sha={}
    for month in ("2026-10","2026-11"):
        rr,h=day_rows(base,month);refs.update(rr);day_sha[month]=h
    legacy=set(S.OCT_LEGACY_EXCEPTIONS)
    prior=work/"qmt_backtest_bulk"/"repair_241_month"/"2026-11-day-exceptions.json"
    manifest_status="UNAVAILABLE";previous=set()
    if prior.is_file() and not prior.is_symlink() and L.hash_file(prior)==NOV_EXCEPTION_SHA:
        doc=S._json(prior);previous={(x["day"],x["symbol"]) for x in doc["exceptions"]}
        require(len(previous)==317,"NOV_MANIFEST_EXCEPTION_COUNT")
        manifest_status="PINNED_317_EXCEPTION_MANIFEST_REUSED"
    # DAY reference is the currently materialized official DAY source, not
    # a claim that every historical listed security is represented.
    bj={(d,s) for (d,s),r in refs.items() if s.startswith("BJ")
        and START<=date.fromisoformat(d)<=END and H.valid(r)}
    bj_days={d for d,s in bj}
    wanted=legacy|KNOWN9|previous|bj
    state=S.state_for(root,workspace=work/"market_update")["periods"]["1min"]
    found={};sources={}
    for month in ("2026-10","2026-11"):
        p=month_path(base,"1min",month);digest=L.hash_file(p)
        require(digest==state[month]["sha256"],"FORMAL_MINUTE_LEDGER_CHANGED:"+month)
        subset={k for k in wanted if k[0].startswith(month)}
        found.update(minute_groups(p,subset))
        require(L.hash_file(p)==digest,"FORMAL_MINUTE_CHANGED")
        sources[month]=digest
        emit("BACKTEST_TARGETED_MINUTE_MONTH="+json.dumps({"month":month,"target_stockdays":len(subset)}))
    records=[]
    for k in sorted(wanted):
        d,s=k;rows=found.get(k,[])
        item={"day":d,"symbol":s,"legacy_exception":k in legacy,"prior_nine":k in KNOWN9,
            "prior_317":k in previous,"bj_history_window":k in bj,
            "rows":len(rows),"formal_day_positive":H.valid(refs.get(k,{}) or {}),
            "classification":formal_class(rows,refs.get(k))}
        records.append(item)
    # Cache-only check of five known exceptions, then bounded missing BJ keys.
    # Already corrected formal values are never scaled or rewritten.
    ready=[];attempts=0
    if cache_budget:
        from xtquant import xtdata
        retry=sorted((x for x in records if x["legacy_exception"] and x["classification"] in ("LEGACY_240","ABSENT","INCOMPLETE_OR_WRONG_GRID")),
                     key=lambda r:(r["day"],r["symbol"]))
        retry+=sorted((x for x in records if x["bj_history_window"] and x["classification"]=="ABSENT"),
                      key=lambda r:(r["day"],r["symbol"]))
        # Historical SZ calibration uses same sealed normal daily calibration.
        try:calib=D._sealed_calibration(root)
        except Exception:calib=None
        for item in retry[:cache_budget]:
            d,s=item["day"],item["symbol"];k=(d,s);attempts+=1
            try:
                if not item["formal_day_positive"]:raise ValueError("NO_POSITIVE_FORMAL_DAY")
                raw=U._native_cache_day(xtdata,s[2:]+"."+s[:2],date.fromisoformat(d))
                table=U.normal_qmt_day(raw,s[2:]+"."+s[:2],date.fromisoformat(d),refs[k],calib,
                   bj_gate=U.BJ_DAILY_GATE if s.startswith("BJ") else None,
                   allow_zero_turnover_quote_only=True)
                ready.extend(table.to_pylist())
                item["cache_recheck"]="NEW_REAL_241_PRIVATE_CANDIDATE"
            except Exception as exc:
                item["cache_recheck"]="UNRESOLVED:"+type(exc).__name__+":"+str(exc)[:180]
    if ready:
        p=out/"minute-241-cache-candidates.parquet"
        pq.write_table(pa.Table.from_pylist(ready,schema=S.SCHEMA),p,compression="zstd")
        candidate_sha=L.hash_file(p)
    else:candidate_sha=None
    gaps,receipt_coverage=old_day_gaps(work,refs)
    report={"format":"backtest_targeted_2026_market_status_v1","day_sha256":day_sha,
            "minute_sha256":sources,"prior_317_manifest":manifest_status,
            "known_legacy": [r for r in records if r["legacy_exception"]],
            "prior_nine":[r for r in records if r["prior_nine"]],
            "prior_317_current_counts":dict(Counter(r["classification"] for r in records if r["prior_317"])),
            "bj_history_formal_positive_day_stockdays":len(bj),
            "bj_days_with_positive_day_reference":sorted(bj_days),
            "bj_history_current_counts":dict(Counter(r["classification"] for r in records if r["bj_history_window"])),
            "bj_missing_day_reference_not_classified_as_nontrading":True,
            "qmt_day_gap_receipt_coverage":receipt_coverage,
            "qmt_day_gap_formal_counts":dict(Counter(r["classification"] for r in gaps)),
            "cache_only_attempts":attempts,"new_private_candidate_stockdays":len(ready)//241,
            "candidate_sha256":candidate_sha,"formal_market_files_written":False,"qmt_download_calls":0}
    S._save(out/"minute-exact-review.json",{"report":report,"records":records})
    S._save(out/"qmt-day-gap-exact-review.json",{"receipt_coverage":receipt_coverage,"records":gaps})
    status=latest_state(root,work)
    contract={"format":"backtest_formal_parquet_read_contract_v1","root":str(base.resolve()),
        "periods":list(PERIODS),"historical_layout":"YYYY.parquet; current year YYYY-MM.parquet; never load both",
        "schema":{"symbol":"string","ts":"int64","open":"float64","high":"float64","low":"float64",
                  "close":"float64","volume":"float64","amount":"float64"},
        "key":["normalized_symbol","ts"],"timezone":"Asia/Shanghai; epoch milliseconds",
        "symbols":"SH/SZ/BJ prefix or recognized exchange suffix; no guessed code mapping",
        "minute_grid":{"1min":"09:30 independent plus 240 end labels; exact five October historical exceptions",
                       "higher_minutes":"48/16/8/4 complete-stockday buckets; 09:30 included once in first bucket",
                       "historical_pre_cutover_grid":"vendor historical labels not globally certified"},
        "units":{"price":"CNY per share operational for traded A-share scope",
                 "volume":"shares for verified 2026 daily/QMT cutover; raw QMT lots x100 once",
                 "amount":"CNY for verified 2026 cutover; raw QMT x1",
                 "historical_vendor_all_year_units_certified":False},
        "price_adjustment":{"QMT_new_minute_request":"none","purchased_historical_basis":"UNKNOWN_VENDOR_NOT_CERTIFIED",
                            "no_implicit_adjustment":True},
        "week_month":"closed periods only; last traded label per accepted 2026 rollup rule",
        "status":status,"legacy_240_exceptions":report["known_legacy"],
        "adjustments":adjustment_coverage(base),
        "purchased_factor_source":purchased_factor_coverage(base),
        "lifecycle":{"source":"QMT current instrument OpenDate/ExpireDate candidates in targeted DAY workflow",
                     "complete_point_in_time_security_master_certified":False,
                     "historical_suspension_ST_limit_prices_code_change":"UNKNOWN_UNLESS_EXPLICIT_DATED_EVIDENCE",
                     "calendar":"per-year QMT exchange calendar and observed calendar distinction in sample gap reports"},
        "exact_gap_reports":{"minute":str(out/"minute-exact-review.json"),
                             "prior_qmt_day":str(out/"qmt-day-gap-exact-review.json"),
                             "daily_sample":str(out/"last-day-repair.json")},
        "known_scope_limit":"no guarantee of every listed security or all historical bars; no fabricated zero-volume bars",
        "research_only":True,"actual_tradeability_certified":False}
    S._save(out/"backtest-data-contract.json",contract)
    emit("BACKTEST_MINUTE_REVIEW="+json.dumps(report,sort_keys=True))
    emit("BACKTEST_CONTRACT_STATUS="+json.dumps({"cutoffs":status["cutoffs"],
         "latest_minute_day_files_match_ledgers":status["latest_minute_day_files_match_ledgers"],
         "latest_derived_source_sha_aligned":status["latest_derived_source_sha_aligned"],
         "post_cutover_scheduled_receipt_observed":status["post_cutover_scheduled_receipt_observed"],
         "adjustments":contract["adjustments"],"purchased_factor_source":{k:v for k,v in contract["purchased_factor_source"].items() if k!="file_schema"},"contract":str(out/"backtest-data-contract.json")},sort_keys=True))
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--cache-budget",type=int,default=5)
    a=p.parse_args();require(0<=a.cache_budget<=100,"CACHE_BUDGET")
    run(a.root,a.work,a.work/"backtest_targeted_repair",cache_budget=a.cache_budget)

if __name__=="__main__":main()
