#!/usr/bin/env python3
"""Bounded independent historical DAY evidence pilot. No QMT or market writes.

Provider status is provisional; absence is never suspension. Only explicit
zero-turnover suspended rows with a calibrated same-symbol/year price basis
are credited as provider evidence, not as exchange-confirmed lifecycle.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
import subprocess
import sys
import math
import backtest_exact_gap_source_pilot as P
import backtest_day_gap_queue as Q

FIELDS=("date","code","open","high","low","close","preclose","volume","amount","adjustflag","tradestatus","isST")
VALUES=("open","high","low","close","volume","amount")
CONTROL_JOBS=(("2025","SH601995"),("2025","SH603003"),("2025","SZ000622"))

def choose(jobs,queue):
    selected=[k for k in CONTROL_JOBS if k in jobs]
    for year in ("2025","2015","2016"):
        for j in queue["priority_jobs"]:
            k=(j["year"],j["symbol"])
            if j["year"]==year and k not in selected:
                selected.append(k)
                break
    return selected

def parse_rows(rows,symbol,calendar):
    result={}
    code=symbol[:2].lower()+"."+symbol[2:]
    for row in rows:
        P.require(len(row)==len(FIELDS),"BAOSTOCK_FIELD_COUNT")
        item=dict(zip(FIELDS,row))
        d=date.fromisoformat(item["date"])
        P.require(d in calendar and d not in result and item["code"]==code
                  and item["adjustflag"]=="3" and item["tradestatus"] in ("0","1"),"BAOSTOCK_ROW_SCOPE")
        try:
            for f in VALUES+("preclose",):item[f]=float(item[f])
        except (TypeError,ValueError):
            item["numeric_invalid"]=True
        result[d]=item
    return result

def suspended(row):
    if not row or row.get("numeric_invalid") or row.get("tradestatus")!="0":return False
    try:
        o,h,l,c,p,v,a=(row[k] for k in ("open","high","low","close","preclose","volume","amount"))
        return all(math.isfinite(x) for x in (o,h,l,c,p,v,a)) and p>0 and o==h==l==c==p and v==a==0
    except (TypeError,KeyError):return False

def evaluate(gaps,raw,gate,valid):
    results=[]
    for d in sorted(gaps):
        r=raw.get(d)
        if r is None:status="PROVIDER_DATE_ABSENT_UNKNOWN"
        elif suspended(r):status="PROVIDER_SUSPENSION_EVIDENCE" if gate else "SUSPENSION_STATUS_UNCALIBRATED"
        elif r.get("tradestatus")=="1" and not r.get("numeric_invalid") and valid(r):
            status="POSITIVE_TRADED_ROW_CALIBRATED" if gate else "POSITIVE_TRADED_ROW_UNCALIBRATED"
        else:status="PROVIDER_ROW_INCONSISTENT"
        results.append({"day":str(d),"classification":status})
    return results

def collect(bs,year,symbol):
    code=symbol[:2].lower()+"."+symbol[2:]
    rs=bs.query_history_k_data_plus(code,",".join(FIELDS),start_date=year+"-01-01",
                                   end_date=year+"-12-31",frequency="d",adjustflag="3")
    P.require(rs.error_code=="0","BAOSTOCK_QUERY:"+str(rs.error_msg))
    P.require(tuple(rs.fields)==FIELDS,"BAOSTOCK_SCHEMA")
    rows=[]
    while rs.next():
        rows.append(rs.get_row_data())
        P.require(len(rows)<=366,"BAOSTOCK_ROW_LIMIT")
    P.require(rs.error_code=="0","BAOSTOCK_CURSOR:"+str(rs.error_msg))
    return rows

def run(root,work):
    import backtest_targeted_day_repair as H
    import baostock as bs
    dj,dr,_,_=P.plan(work)
    queue=Q.build(dr,P.attempted(work,"day",dj))
    selected=choose(dj,queue)
    base=H.L.storage_root(root)
    out=work/("baostock-day-pilot-"+datetime.now(H.L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir()
    print("BAOSTOCK_PILOT_PLAN="+json.dumps({"jobs":selected,"formal_market_files_written":False}),flush=True)
    P.require(bool(selected),"NO_PILOT_JOBS")
    login=bs.login()
    P.require(login.error_code=="0","BAOSTOCK_LOGIN:"+str(login.error_msg))
    summaries=[]
    try:
        for year,symbol in selected:
            print("BAOSTOCK_PILOT_START="+json.dumps({"year":year,"symbol":symbol}),flush=True)
            doc=dr[year]
            source=H.annual(base,"day",int(year))
            digest=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
            P.require(H.L.hash_file(source)==digest,"STALE_DAY_SOURCE:"+year)
            original={}
            for r in H.selected_rows(source,{symbol}):
                d=H.L.market_ts_day(r["ts"])
                P.require(d not in original and H.valid(r,False),"INVALID_FORMAL_CONTROL")
                original[d]=r
            calendar={date.fromisoformat(x) for x in doc["calendar"]}
            gaps=dj[(year,symbol)]
            P.require(gaps<=calendar and not gaps.intersection(original),"STALE_GAP_KEYS")
            rows=collect(bs,year,symbol)
            raw=parse_rows(rows,symbol,calendar)
            traded={d:r for d,r in raw.items() if r["tradestatus"]=="1" and not r.get("numeric_invalid") and H.valid(r)}
            gate=H.calibrate(original,traded)
            records=evaluate(gaps,raw,gate,H.valid)
            formal_suspension_conflicts=sorted(str(d) for d in original if H.valid(original[d]) and suspended(raw.get(d)))
            if formal_suspension_conflicts:
                for r in records:
                    if r["classification"]=="PROVIDER_SUSPENSION_EVIDENCE":
                        r["classification"]="SUSPENSION_STATUS_CONFLICTING_CONTROL"
            P.require(H.L.hash_file(source)==digest,"FORMAL_DAY_CHANGED")
            summary={"year":year,"symbol":symbol,"target_days":len(gaps),"provider_rows":len(rows),
                     "positive_controls":sum(H.valid(original[d]) for d in set(original)&set(traded)),
                     "calibration":gate,"formal_day_sha256":digest,
                     "formal_suspension_conflicts":formal_suspension_conflicts,
                     "classes":dict(Counter(r["classification"] for r in records)),
                     "formal_market_files_written":False,"qmt_download_calls":0}
            H.S._save(out/(year+"-"+symbol+".json"),{"summary":summary,"fields":list(FIELDS),
                     "provider_rows":rows,"records":records})
            summaries.append(summary)
            print("BAOSTOCK_PILOT_JOB="+json.dumps(summary,sort_keys=True),flush=True)
    finally:
        bs.logout()
    counts=Counter()
    for r in summaries:counts.update(r["classes"])
    result={"format":"backtest_baostock_day_pilot_v1","jobs":len(summaries),
            "classes":dict(counts),"calibrated_jobs":sum(r["calibration"] is not None for r in summaries),
            "formal_market_files_written":False,"qmt_download_calls":0,"run_dir":str(out)}
    H.S._save(out/"receipt.json",{"summary":result,"jobs":summaries})
    print("BAOSTOCK_PILOT_RESULT="+json.dumps(result,sort_keys=True),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--worker",action="store_true")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    if not a.worker:
        cmd=[sys.executable,"-u","-B",str(Path(__file__).resolve()),"--root",str(a.root),"--work",str(a.work),"--worker"]
        try:sys.exit(subprocess.run(cmd,timeout=240,check=False).returncode)
        except subprocess.TimeoutExpired:
            print("BAOSTOCK_PILOT_TIMEOUT=240; completed per-job receipts retained",flush=True)
            sys.exit(124)
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)

if __name__=="__main__":main()
