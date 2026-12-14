#!/usr/bin/env python3
"""Bounded new-symbol ST coverage pilot for 2025 and 2026.

Read existing daily bars only for controls. Never repair or synthesize market
rows. Durable per-symbol/year receipts permit cache-only replay; interrupted
requests are not retried implicitly. This is a sample, not universe coverage.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
import json
from pathlib import Path
import re
import pyarrow as pa
import pyarrow.parquet as pq
import backtest_exact_gap_source_pilot as P
import backtest_baostock_day_pilot as B
import backtest_targeted_day_repair as H
import backtest_day_status_evidence as D
import backtest_historical_st_evidence as ST
import local_layout as L
import market_month_storage as S

END=date(2026,12,9)
GROUPS=("SH_MAIN","SZ_MAIN","CHINEXT","STAR")

def board(s):
    for name,pattern in zip(GROUPS,(r"SH60[0135][0-9]{3}",r"SZ00[0123][0-9]{3}",
                                  r"SZ30[01][0-9]{3}",r"SH688[0-9]{3}")):
        if re.fullmatch(pattern,s):return name
    return None

def choose(old,new,excluded,n=4):
    eligible=(set(old)&set(new))-set(excluded)
    result=[]
    for g in GROUPS:
        items=sorted(s for s in eligible if board(s)==g)
        P.require(len(items)>=n,"ST_PILOT_BOARD_SCOPE:"+g)
        # Spread deterministic positions across the eligible code range;
        # this is convenience coverage, not a probability sample.
        result.extend(items[(i*len(items))//n] for i in range(n))
    return sorted(result)

def symbols(path):
    result=set();latest=None
    with pq.ParquetFile(path) as pf:
        L.validate_schema(pf.schema_arrow)
        for batch in pf.iter_batches(columns=["symbol","ts"],batch_size=131072):
            for s in set(batch.column(0).to_pylist()):
                v=L.normal_symbol(s)
                if board(v):result.add(v)
            stamps=batch.column(1).to_pylist()
            if stamps:
                d=L.market_ts_day(max(stamps))
                latest=max(latest,d) if latest else d
    P.require(latest is not None,"ST_PILOT_EMPTY_DAY")
    return result,latest

def dates(start,end):
    return {start+timedelta(days=i) for i in range((end-start).days+1)
            if (start+timedelta(days=i)).weekday()<5}

def fetch(bs,s,start,end):
    rs=bs.query_history_k_data_plus(s[:2].lower()+"."+s[2:],",".join(B.FIELDS),
                                  start_date=str(start),end_date=str(end),frequency="d",adjustflag="3")
    P.require(rs.error_code=="0" and tuple(rs.fields)==B.FIELDS,"ST_PILOT_QUERY:"+str(rs.error_msg))
    rows=[]
    while rs.next():
        rows.append(rs.get_row_data())
        P.require(len(rows)<=366,"ST_PILOT_ROW_LIMIT")
    P.require(rs.error_code=="0","ST_PILOT_CURSOR:"+str(rs.error_msg))
    return rows

def reconcile(s,raw,original,hashes,digest):
    traded={d:r for d,r in raw.items() if r["tradestatus"]=="1" and not r.get("numeric_invalid") and H.valid(r)}
    positive={d:r for d,r in original.items() if H.valid(r)}
    gate=H.calibrate(positive,traded)
    conflict=any(raw.get(d,{}).get("tradestatus")=="0" for d in positive)
    rows=[];counts=Counter()
    for d in sorted(positive):
        r=raw.get(d)
        if r is None:status="PROVIDER_DATE_ABSENT"
        elif not gate or conflict:status="JOB_UNCALIBRATED_OR_CONFLICTING"
        elif d not in traded:status="PROVIDER_NONTRADED_OR_INVALID"
        elif r.get("isST") not in ("0","1"):status="ST_UNKNOWN"
        else:
            status="ST_TRUE" if r["isST"]=="1" else "ST_FALSE"
            pre=B.numeric(r.get("preclose"))
            rows.append(dict(symbol=s,d=d,is_st=r["isST"]=="1",
                             provider_preclose=pre if pre is not None and pre>0 else None,
                             receipt_sha256=digest,formal_day_sha256=hashes[d]))
        counts[status]+=1
    P.require(sum(counts.values())==len(positive),"ST_PILOT_CONSERVATION")
    return rows,dict(counts),gate,conflict

def run(root,work,pin,batch_jobs):
    base=L.storage_root(root);mp=work/"historical-st-evidence.json";sp=work/"historical-st-evidence.parquet"
    P.require(L.hash_file(mp)==pin,"ST_PILOT_MANIFEST_PIN")
    m=P.load(mp)
    P.require(m["format"]=="backtest_historical_st_evidence_v1"
              and m["historical_pit_certified"] is False and L.hash_file(sp)==m["parquet_sha256"],
              "ST_PILOT_SOURCE")
    with pq.ParquetFile(sp) as pf:
        P.require(pf.schema_arrow==ST.SCHEMA and pf.metadata.num_rows==m["rows"],"ST_PILOT_SOURCE_SCHEMA")
        excluded=set(pf.read(columns=["symbol"]).column("symbol").to_pylist())
    annual=H.annual(base,"day",2025)
    P.require(L.hash_file(annual)==m["annual_day_sha256"]["2025"],"ST_PILOT_2025_PIN")
    monthly=[base/"day"/f"2026-{i:02}.parquet" for i in range(1,END.month+1)]
    P.require(not (base/"day"/"2026.parquet").exists() and all(p.is_file() and not p.is_symlink() for p in monthly),
              "ST_PILOT_2026_LAYOUT")
    allpaths=[annual,*monthly]
    pins={p:L.hash_file(p) for p in allpaths}
    old,_=symbols(annual);new,latest=symbols(monthly[-1])
    end=min(latest,END)
    P.require(end.year==2026 and end.month==END.month,"ST_PILOT_LATEST_DATE")
    selected=choose(old,new,excluded)
    out=work/"st-coverage-pilot-2025-2026";P.require(not out.is_symlink(),"ST_PILOT_OUTPUT_LINK")
    out.mkdir(exist_ok=True)
    plan={"format":"backtest_st_coverage_pilot_plan_v1","source_st_sha256":pin,
          "symbols":selected,"end_2026":str(end),"formal_sources":{str(p):h for p,h in pins.items()}}
    planpath=out/"plan.json"
    if planpath.exists():P.require(P.load(planpath)==plan,"ST_PILOT_FROZEN_INPUT_CHANGED")
    else:S._save(planpath,plan)
    planhash=L.hash_file(planpath)
    # One daily-file pass per period for only the selected symbols' controls.
    controls=defaultdict(dict);bindings=defaultdict(dict)
    for p in allpaths:
        for r in H.selected_rows(p,set(selected)):
            d=L.market_ts_day(r["ts"]);s=L.normal_symbol(r["symbol"])
            if d.year==2026 and d>end:continue
            y=2025 if p==annual else 2026
            P.require(d.year==y and (y==2025 or d.month==int(p.stem[-2:])) and H.valid(r,False)
                      and d not in controls[(y,s)],"ST_PILOT_FORMAL_CONTROL")
            controls[(y,s)][d]=r;bindings[(y,s)][d]=pins[p]
    for p,h in pins.items():P.require(L.hash_file(p)==h,"ST_PILOT_FORMAL_CHANGED")
    jobs=[(y,s) for y in (2025,2026) for s in selected]
    fresh=[];deferred=[]
    for y,s in jobs:
        name=f"{y}-{s}"
        if (out/(name+".json")).exists():continue
        if (out/(name+".intent")).exists():deferred.append(name);continue
        fresh.append((y,s))
    selected_jobs=fresh[:batch_jobs];calls=0
    if selected_jobs:
        import baostock as bs
        P.require(bs.login().error_code=="0","ST_PILOT_LOGIN")
        try:
            for y,s in selected_jobs:
                name=f"{y}-{s}";start=date(y,1,1);stop=date(y,12,31) if y==2025 else end
                identity={"format":"backtest_st_coverage_pilot_receipt_v1","plan_sha256":planhash,
                          "year":y,"symbol":s,"start":str(start),"end":str(stop),"fields":list(B.FIELDS)}
                S._save(out/(name+".intent"),identity)
                print("ST_COVERAGE_QUERY="+name,flush=True);calls+=1
                rows=fetch(bs,s,start,stop)
                B.parse_rows(rows,s,dates(start,stop))
                S._save(out/(name+".json"),{**identity,"provider_rows":rows})
        finally:bs.logout()
    result=[];counts=Counter();by_year=defaultdict(Counter);completed=0;calibrated=0;receipts=[]
    for y,s in jobs:
        p=out/f"{y}-{s}.json"
        if not p.exists():continue
        start=date(y,1,1);stop=date(y,12,31) if y==2025 else end
        r=P.load(p)
        P.require(r["format"]=="backtest_st_coverage_pilot_receipt_v1" and r["plan_sha256"]==planhash
                  and r["year"]==y and r["symbol"]==s and r["start"]==str(start) and r["end"]==str(stop)
                  and tuple(r["fields"])==B.FIELDS,"ST_PILOT_RECEIPT_SCOPE")
        raw=B.parse_rows(r["provider_rows"],s,dates(start,stop));digest=D.receipt_digest(r)
        rows,c,gate,conflict=reconcile(s,raw,controls[(y,s)],bindings[(y,s)],digest)
        result.extend(rows);counts.update(c);by_year[str(y)].update(c);completed+=1
        calibrated+=bool(gate and not conflict)
        receipts.append({"year":y,"symbol":s,"rows":len(rows),"counts":c,"calibration":gate,
                         "control_conflict":conflict,"receipt_sha256":digest})
    P.require(len({(r["symbol"],r["d"]) for r in result})==len(result)==counts["ST_TRUE"]+counts["ST_FALSE"],
              "ST_PILOT_KEYS")
    for p,h in pins.items():P.require(L.hash_file(p)==h,"ST_PILOT_FINAL_FORMAL_CHANGED")
    P.require(L.hash_file(mp)==pin and L.hash_file(sp)==m["parquet_sha256"] and L.hash_file(planpath)==planhash,
              "ST_PILOT_FINAL_INPUT")
    dest=out/"st-coverage-pilot.parquet";tmp=dest.with_suffix(".parquet.part")
    P.require(not dest.is_symlink() and not tmp.exists(),"ST_PILOT_PARQUET_SCOPE")
    table=pa.Table.from_pylist(sorted(result,key=lambda r:(r["symbol"],r["d"])),schema=ST.SCHEMA)
    pq.write_table(table,tmp,compression="zstd")
    with pq.ParquetFile(tmp) as pf:P.require(pf.read().equals(table),"ST_PILOT_ROUNDTRIP")
    tmp.replace(dest)
    report={"format":"backtest_st_coverage_pilot_v1","scope":"16_NEW_SH_SZ_SYMBOLS_2025_2026",
            "symbols":selected,"end_2026":str(end),"planned_jobs":len(jobs),"completed_jobs":completed,
            "calibrated_nonconflicting_jobs":calibrated,"deferred_jobs":deferred,
            "remaining_jobs":len(jobs)-completed,"new_rows":len(result),"counts":dict(counts),
            "counts_by_year":{y:dict(c) for y,c in sorted(by_year.items())},
            "receipt_details":receipts,"plan_sha256":planhash,"parquet_sha256":L.hash_file(dest),
            "historical_pit_certified":False,"universe_complete":False,"formal_market_files_written":False,
            "qmt_download_calls":0,"provider_queries_this_run":calls,"unknown_key_policy":"UNKNOWN_NO_FORWARD_FILL"}
    S._save(out/"manifest.json",report)
    print("ST_COVERAGE_PILOT="+json.dumps({**{k:v for k,v in report.items() if k!="receipt_details"},
                                          "manifest_sha256":L.hash_file(out/"manifest.json")},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--st-sha256",required=True);p.add_argument("--batch-jobs",type=int,default=32)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink() and re.fullmatch(r"[0-9a-f]{64}",a.st_sha256)
              and 0<=a.batch_jobs<=32,"ST_PILOT_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.st_sha256,a.batch_jobs)
if __name__=="__main__":main()
