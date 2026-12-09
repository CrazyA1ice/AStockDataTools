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
import backtest_lifecycle_evidence_pilot as E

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

def numeric(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError):
        return None

def diagnostic(row):
    """Describe raw suspension variants; never change admission here."""
    if row is None:return "DATE_ABSENT"
    if row.get("tradestatus")!="0":return "NON_SUSPENDED_STATUS"
    v,a=(numeric(row.get(k)) for k in ("volume","amount"))
    if v is None or a is None:return "STATUS0_TURNOVER_MISSING"
    if v!=0 or a!=0:return "STATUS0_NONZERO_TURNOVER"
    prices=[numeric(row.get(k)) for k in ("open","high","low","close","preclose")]
    if any(x is None for x in prices):return "STATUS0_ZERO_TURNOVER_PRICE_MISSING"
    if all(x==0 for x in prices):return "STATUS0_ZERO_TURNOVER_ALL_PRICE_ZERO"
    if min(prices)<=0:return "STATUS0_ZERO_TURNOVER_NONPOSITIVE_PRICE"
    if len(set(prices[:4]))==1:
        return "STATUS0_FLAT_MATCH_PRECLOSE" if prices[0]==prices[4] else "STATUS0_FLAT_DIFFERENT_PRECLOSE"
    return "STATUS0_ZERO_TURNOVER_NONFLAT_PRICE"

def receipt_job(path,jobs,reports):
    """Validate identity, raw schema and exact target set before skipping a query."""
    doc=P.load(path)
    s=doc["summary"];k=(str(s["year"]),s["symbol"])
    if k not in jobs:return None
    report=reports[k[0]]
    expected=report.get("source_day_sha256_after") or report["source_day_sha256"]
    if s.get("formal_day_sha256")!=expected:return None
    P.require(path.name==k[0]+"-"+k[1]+".json" and tuple(doc["fields"])==FIELDS
              and s.get("formal_market_files_written") is False,"BAOSTOCK_RECEIPT_IDENTITY")
    calendar={date.fromisoformat(x) for x in report["calendar"]}
    raw=parse_rows(doc["provider_rows"],k[1],calendar)
    records=doc["records"]
    P.require(len(records)==len(jobs[k])==s["target_days"]
              and {date.fromisoformat(x["day"]) for x in records}==jobs[k]
              and len(raw)==s["provider_rows"]
              and dict(Counter(x["classification"] for x in records))==s["classes"],
              "BAOSTOCK_RECEIPT_SCOPE")
    return k,doc

def existing_receipts(work,jobs,reports):
    seen={}
    for path in sorted(work.glob("baostock-day-pilot-*/*.json")):
        if path.name=="receipt.json":continue
        result=receipt_job(path,jobs,reports)
        if result is None:continue
        k,doc=result
        if k in seen:
            P.require(seen[k]["provider_rows"]==doc["provider_rows"],"BAOSTOCK_CONFLICTING_REPEAT:"+str(k))
        seen[k]=doc
    return seen

def interrupted_jobs(work,jobs,reports,reviewed):
    """An unfinished query intent is operational evidence only, not a receipt."""
    interrupted=set()
    for path in sorted(work.glob("baostock-day-pilot-*/*.intent")):
        item=P.load(path)
        k=(str(item["year"]),item["symbol"])
        if k not in jobs or k in reviewed:continue
        doc=reports[k[0]]
        expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        if item.get("formal_day_sha256")!=expected:continue
        P.require(item.get("format")=="baostock_day_query_intent_v1"
                  and path.name==k[0]+"-"+k[1]+".intent"
                  and item.get("target_dates")==sorted(str(d) for d in jobs[k]),
                  "BAOSTOCK_INTENT_SCOPE")
        interrupted.add(k)
    return interrupted

def batch_choose(queue,reviewed,limit,*,deferred=None,retry_interrupted=False):
    deferred=set(deferred or ())
    eligible=(lambda k:k in deferred) if retry_interrupted else (lambda k:k not in deferred)
    # QMT attempts are not evidence about independent BaoStock coverage.
    jobs=[j for j in queue["jobs"] if j["observed_days"]>=5
          and (j["year"],j["symbol"]) not in reviewed
          and eligible((j["year"],j["symbol"]))]
    jobs.sort(key=lambda j:(0 if j["year"] in ("2015","2016") else 1,
                           -int(j["year"]),-j["unresolved_keys"],j["symbol"]))
    return [(j["year"],j["symbol"]) for j in jobs[:limit]]

def diagnose_receipts(work,jobs,reports):
    seen=existing_receipts(work,jobs,reports)
    counts=Counter();by_year={};known=Counter()
    for (year,symbol),doc in sorted(seen.items()):
        rows={x[0]:dict(zip(FIELDS,x)) for x in doc["provider_rows"]}
        c=Counter()
        for r in doc["records"]:
            kind=diagnostic(rows.get(r["day"]))
            c[kind]+=1
            notice=E.evidence_class(symbol,date.fromisoformat(r["day"]))
            if notice:known[notice+"|"+kind]+=1
        counts.update(c)
        by_year.setdefault(year,Counter()).update(c)
    return {"reviewed_jobs":len(seen),"raw_patterns":dict(counts),
            "patterns_by_year":{y:dict(c) for y,c in sorted(by_year.items())},
            "notice_pattern_overlap":dict(known),"formal_market_files_written":False,
            "qmt_download_calls":0,"provider_queries":0}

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

def run(root,work,*,batch_jobs=0,diagnose=False,retry_interrupted=False):
    import backtest_targeted_day_repair as H
    dj,dr,_,_=P.plan(work)
    base=H.L.storage_root(root)
    if diagnose:
        # Hash all represented annual files before interpreting saved receipts.
        seen=existing_receipts(work,dj,dr)
        for year in sorted({k[0] for k in seen}):
            doc=dr[year];expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
            P.require(H.L.hash_file(H.annual(base,"day",int(year)))==expected,"STALE_DIAGNOSTIC_DAY:"+year)
        result=diagnose_receipts(work,dj,dr)
        H.S._save(work/"baostock-raw-diagnostic.json",result)
        print("BAOSTOCK_RAW_DIAGNOSTIC="+json.dumps(result,sort_keys=True),flush=True)
        return result
    import baostock as bs
    queue=Q.build(dr,set() if batch_jobs else P.attempted(work,"day",dj))
    reviewed=existing_receipts(work,dj,dr) if batch_jobs else {}
    deferred=interrupted_jobs(work,dj,dr,reviewed) if batch_jobs else set()
    selected=batch_choose(queue,reviewed,batch_jobs,deferred=deferred,
                          retry_interrupted=retry_interrupted) if batch_jobs else choose(dj,queue)
    print("BAOSTOCK_DEFERRED="+json.dumps({"interrupted_jobs":sorted(deferred),
                    "retry_interrupted":retry_interrupted,"reviewed_jobs":len(reviewed),
                    "remaining_fresh_jobs":len(batch_choose(queue,reviewed,len(queue["jobs"]),deferred=deferred))},
                    sort_keys=True),flush=True)
    # Skip only receipts whose sealed annual file is still current.
    for year in sorted({k[0] for k in reviewed}):
        doc=dr[year];expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(H.annual(base,"day",int(year)))==expected,"STALE_REVIEWED_DAY:"+year)
    if not selected:
        print("BAOSTOCK_BATCH_NO_NEW_JOBS="+json.dumps({"reviewed_jobs":len(reviewed),"interrupted_jobs":sorted(deferred)}),flush=True)
        return {"jobs":0}
    out=work/("baostock-day-pilot-"+datetime.now(H.L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir()
    print("BAOSTOCK_PILOT_PLAN="+json.dumps({"jobs":selected,"reviewed_jobs":len(reviewed),"formal_market_files_written":False}),flush=True)
    P.require(bool(selected),"NO_PILOT_JOBS")
    # Read each selected annual file once for its exact selected symbols.
    controls={k:{} for k in selected}
    sources={}
    for year in sorted({y for y,s in selected}):
        doc=dr[year]
        source=H.annual(base,"day",int(year))
        digest=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(source)==digest,"STALE_DAY_SOURCE:"+year)
        symbols={s for y,s in selected if y==year}
        for r in H.selected_rows(source,symbols):
            symbol=H.L.normal_symbol(r["symbol"])
            original=controls[(year,symbol)]
            d=H.L.market_ts_day(r["ts"])
            P.require(d not in original and H.valid(r,False),"INVALID_FORMAL_CONTROL")
            original[d]=r
        P.require(H.L.hash_file(source)==digest,"FORMAL_CONTROLS_CHANGED:"+year)
        sources[year]=(source,digest)
    login=bs.login()
    P.require(login.error_code=="0","BAOSTOCK_LOGIN:"+str(login.error_msg))
    summaries=[]
    try:
        for year,symbol in selected:
            print("BAOSTOCK_PILOT_START="+json.dumps({"year":year,"symbol":symbol}),flush=True)
            doc=dr[year]
            source,digest=sources[year]
            original=controls[(year,symbol)]
            calendar={date.fromisoformat(x) for x in doc["calendar"]}
            gaps=dj[(year,symbol)]
            P.require(gaps<=calendar and not gaps.intersection(original),"STALE_GAP_KEYS")
            # Commit the exact intent before entering a potentially blocking provider call.
            # A later valid receipt supersedes this marker, even after process termination.
            H.S._save(out/(year+"-"+symbol+".intent"),{
                "format":"baostock_day_query_intent_v1","year":year,"symbol":symbol,
                "formal_day_sha256":digest,"target_dates":sorted(str(d) for d in gaps)})
            print("BAOSTOCK_QUERY_BEGIN="+json.dumps({"year":year,"symbol":symbol}),flush=True)
            rows=collect(bs,year,symbol)
            print("BAOSTOCK_QUERY_END="+json.dumps({"year":year,"symbol":symbol,"rows":len(rows)}),flush=True)
            raw=parse_rows(rows,symbol,calendar)
            traded={d:r for d,r in raw.items() if r["tradestatus"]=="1" and not r.get("numeric_invalid") and H.valid(r)}
            gate=H.calibrate(original,traded)
            records=evaluate(gaps,raw,gate,H.valid)
            formal_suspension_conflicts=sorted(str(d) for d in original if H.valid(original[d]) and suspended(raw.get(d)))
            if formal_suspension_conflicts:
                for r in records:
                    if r["classification"]=="PROVIDER_SUSPENSION_EVIDENCE":
                        r["classification"]="SUSPENSION_STATUS_CONFLICTING_CONTROL"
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
    for year,(source,digest) in sources.items():
        P.require(H.L.hash_file(source)==digest,"FORMAL_DAY_CHANGED:"+year)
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
    p.add_argument("--batch-jobs",type=int,default=0)
    p.add_argument("--diagnose",action="store_true")
    p.add_argument("--retry-interrupted",action="store_true")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    P.require(0<=a.batch_jobs<=30 and not (a.batch_jobs and a.diagnose),"BAOSTOCK_BATCH_SCOPE")
    P.require(not a.retry_interrupted or a.batch_jobs>0,"BAOSTOCK_RETRY_SCOPE")
    if not a.worker:
        cmd=[sys.executable,"-u","-B",str(Path(__file__).resolve()),"--root",str(a.root),"--work",str(a.work),"--worker","--batch-jobs",str(a.batch_jobs)]
        if a.diagnose:cmd.append("--diagnose")
        if a.retry_interrupted:cmd.append("--retry-interrupted")
        try:sys.exit(subprocess.run(cmd,timeout=240,check=False).returncode)
        except subprocess.TimeoutExpired:
            print("BAOSTOCK_PILOT_TIMEOUT=240; completed per-job receipts retained",flush=True)
            sys.exit(124)
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,batch_jobs=a.batch_jobs,diagnose=a.diagnose,
                                     retry_interrupted=a.retry_interrupted)

if __name__=="__main__":main()
