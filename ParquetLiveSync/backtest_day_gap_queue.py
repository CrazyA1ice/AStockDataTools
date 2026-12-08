#!/usr/bin/env python3
"""Read-only exact historical DAY work queue, no new market scan or provider call.

Reuse PR125/127 frozen matrices and the issuer-notice pilot. A missing row,
a terminal gap, and a provider download intent do not prove nontrading.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_lifecycle_evidence_pilot as E

def build(reports,attempts):
    jobs=[]; totals=Counter(); years={}
    for year,doc in sorted(reports.items(),reverse=True):
        P.require(str(doc["year"])==year and doc["format"]=="backtest_pr125_pr127_targeted_day_v1"
                  and doc.get("calendar_qmt_verified") is True,"DAY_QUEUE_REPORT_IDENTITY")
        calendar={date.fromisoformat(d) for d in doc["calendar"]}
        P.require(len(calendar)==len(doc["calendar"]) and all(str(d.year)==year for d in calendar),"DAY_QUEUE_CALENDAR")
        symbols=set(doc["sample_symbols"]); grouped={}
        for r in doc["records"]:
            s=r["symbol"];d=date.fromisoformat(r["day"])
            P.require(s in symbols and d in calendar,"DAY_QUEUE_KEY_SCOPE")
            by=grouped.setdefault(s,{})
            P.require(d not in by,"DAY_QUEUE_DUPLICATE_KEY")
            by[d]=r
        confirmed={}
        if year=="2025":
            for security in E.classify_report(doc):
                P.require(not security["observed_nontrading_conflicts"] or
                          not any(x["classification"]!=x["original_classification"] for x in security["records"]),
                          "DAY_QUEUE_CONFLICTING_NOTICE")
                for r in security["records"]:
                    if r["classification"] in ("DELISTED_EXCHANGE_NOTICE","SUSPENDED_EXCHANGE_ISSUER_NOTICE") and r["classification"]!=r["original_classification"]:
                        confirmed[(r["symbol"],date.fromisoformat(r["day"]))]=r["classification"]
        yc=Counter()
        for s,by in sorted(grouped.items()):
            observed=calendar-set(by)|{d for d,r in by.items() if r["classification"]=="REPAIRED_REAL_TRADED_DAY"}
            classes=Counter(); targets=[]
            for d,r in sorted(by.items()):
                original=r["classification"]
                if original=="REPAIRED_REAL_TRADED_DAY": status=original
                elif (s,d) in confirmed:status=confirmed[(s,d)]
                else:
                    status="UNRESOLVED"
                    targets.append(d)
                classes[status]+=1
            yc.update(classes)
            if not targets:continue
            inside=sum(bool(observed and min(observed)<d<max(observed)) for d in targets)
            jobs.append({"year":year,"symbol":s,"unresolved_keys":len(targets),
                         "observed_days":len(observed),"interior_keys":inside,
                         "outside_observed_span_keys":len(targets)-inside,
                         "first_gap":str(min(targets)),"last_gap":str(max(targets)),
                         "prior_download_intent":(year,s) in attempts,
                         "classes":dict(classes),"target_dates":[str(d) for d in targets]})
        P.require(sum(yc.values())==len(doc["records"]),"DAY_QUEUE_CONSERVATION")
        years[year]=dict(yc);totals.update(yc)
    # A gap surrounded by actual observations and at least five controls
    # is a better repair experiment, not a proven traded day.
    eligible=[j for j in jobs if j["observed_days"]>=5 and j["interior_keys"]>0 and not j["prior_download_intent"]]
    eligible.sort(key=lambda j:(-int(j["year"]),-j["interior_keys"],j["symbol"]))
    return {"counts":dict(totals),"counts_by_year":years,"jobs":jobs,
            "priority_jobs":eligible,"unresolved_jobs":len(jobs),
            "eligible_jobs":len(eligible),"historical_pit_master_certified":False}

def run(root,work):
    import backtest_targeted_day_repair as H
    jobs,reports,_,_=P.plan(work)
    attempts=P.attempted(work,"day",jobs)
    base=H.L.storage_root(root)
    hashes={}
    for year,doc in reports.items():
        source=H.annual(base,"day",int(year))
        expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(source)==expected,"STALE_DAY_QUEUE_SOURCE:"+year)
        hashes[year]=expected
    result=build(reports,attempts)
    for year,expected in hashes.items():
        P.require(H.L.hash_file(H.annual(base,"day",int(year)))==expected,"DAY_QUEUE_SOURCE_CHANGED:"+year)
    result.update(format="backtest_day_gap_queue_v1",annual_day_sha256=hashes,
                  formal_market_files_written=False,qmt_download_calls=0)
    H.S._save(work/"day-gap-queue.json",result)
    summary={k:v for k,v in result.items() if k not in ("jobs","priority_jobs","annual_day_sha256")}
    summary["next_ten"]=[{k:v for k,v in j.items() if k!="target_dates"} for j in result["priority_jobs"][:10]]
    print("DAY_GAP_QUEUE="+json.dumps(summary,sort_keys=True),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)
if __name__=="__main__":main()
