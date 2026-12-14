#!/usr/bin/env python3
"""Explain failed DAY calibration, and enumerate remaining independent-source jobs.

Read only frozen gap reports, existing BaoStock receipts and selected annual
DAY controls. Never relax the calibration gate or publish any market rows.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_baostock_day_pilot as B
import backtest_day_gap_queue as Q

def explain(original,traded,H):
    common=sorted(d for d in set(original)&set(traded)
                  if H.valid(original[d]) and H.valid(traded[d]))
    price={}
    for field in ("open","high","low","close"):
        bad=[d for d in common if not H.close(original[d][field],traded[d][field],.001,.015)]
        if bad:
            price[field]={"count":len(bad),"examples":[{"day":str(d),
                "formal":original[d][field],"provider":traded[d][field]} for d in bad[:5]]}
    def factors(field,options,absolute):
        return [{"factor":k,"mismatches":sum(not H.close(original[d][field],
                    traded[d][field]*k,.01,absolute) for d in common)} for k in options]
    volume=factors("volume",(1.,100.,.01),100.)
    amount=factors("amount",(1.,1000.,.001),1000.)
    offsets=sorted({original[d]["ts"]-int(datetime(d.year,d.month,d.day,tzinfo=H.L.UTC8).timestamp()*1000)
                    for d in common})
    reasons=[]
    if len(common)<5:reasons.append("INSUFFICIENT_POSITIVE_ANCHORS")
    if price:reasons.append("PRICE_MISMATCH")
    for name,items in (("VOLUME",volume),("AMOUNT",amount)):
        n=sum(x["mismatches"]==0 for x in items)
        if n!=1:reasons.append(name+("_FACTOR_AMBIGUOUS" if n>1 else "_FACTOR_NO_MATCH"))
    if len(offsets)!=1 or not 0<=offsets[0]<86400000:reasons.append("DAY_TIMESTAMP_OFFSET")
    # Explicitly identify the factor-one outliers without excluding them.
    turnover_outliers=[]
    for d in common:
        fields={}
        for field,absolute in (("volume",100.),("amount",1000.)):
            formal=float(original[d][field]);provider=float(traded[d][field])
            if not H.close(formal,provider,.01,absolute):
                fields[field]={"formal":formal,"provider":provider,
                    "delta_formal_minus_provider":formal-provider,
                    "formal_over_provider":formal/provider if provider else None}
        if fields:
            turnover_outliers.append({"day":str(d),"fields":fields,
                "ohlc_all_match":all(H.close(original[d][k],traded[d][k],.001,.015)
                                    for k in ("open","high","low","close"))})
    gate=H.calibrate(original,traded)
    P.require((gate is None)==bool(reasons),"CALIBRATION_DIAGNOSTIC_DISAGREES")
    return {"positive_anchors":len(common),"reasons":reasons,"price_mismatches":price,
            "volume_factors":volume,"amount_factors":amount,"day_offsets_ms":offsets,
            "calibration":gate,"factor_one_turnover_outliers":turnover_outliers}

def queue_summary(queue,reviewed):
    counts={}
    for j in queue["jobs"]:
        year=j["year"];k=(year,j["symbol"])
        kind=("REVIEWED" if k in reviewed else "READY_FOR_PROVIDER_QUERY"
              if j["observed_days"]>=5 else "INSUFFICIENT_ANNUAL_CONTROLS")
        c=counts.setdefault(year,Counter())
        c[kind+"_jobs"]+=1;c[kind+"_keys"]+=j["unresolved_keys"]
    return {y:dict(c) for y,c in sorted(counts.items())}

def run(root,work):
    import backtest_targeted_day_repair as H
    jobs,reports,_,_=P.plan(work)
    seen=B.existing_receipts(work,jobs,reports)
    queue=Q.build(reports,set())
    deferred=B.interrupted_jobs(work,jobs,reports,seen)
    base=H.L.storage_root(root)
    failures=[];hashes={}
    for year,doc in sorted(reports.items()):
        path=H.annual(base,"day",int(year))
        digest=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(path)==digest,"CALIBRATION_DIAGNOSTIC_STALE_DAY:"+year)
        hashes[year]=digest
        symbols={s for (y,s),r in seen.items() if y==year and r["summary"]["calibration"] is None}
        if not symbols:continue
        controls={s:{} for s in symbols}
        for r in H.selected_rows(path,symbols):
            s=H.L.normal_symbol(r["symbol"]);d=H.L.market_ts_day(r["ts"])
            P.require(d not in controls[s] and H.valid(r,False),"CALIBRATION_DIAGNOSTIC_INVALID_CONTROL")
            controls[s][d]=r
        calendar={date.fromisoformat(x) for x in doc["calendar"]}
        for s in sorted(symbols):
            receipt=seen[(year,s)]
            raw=B.parse_rows(receipt["provider_rows"],s,calendar)
            traded={d:r for d,r in raw.items() if r["tradestatus"]=="1"
                    and not r.get("numeric_invalid") and H.valid(r)}
            detail=explain(controls[s],traded,H)
            P.require(detail["calibration"] is None,"CALIBRATION_DIAGNOSTIC_RECEIPT_DRIFT")
            detail.update(year=year,symbol=s,target_days=len(jobs[(year,s)]))
            failures.append(detail)
            print("DAY_CALIBRATION_FAILURE="+json.dumps(detail,sort_keys=True),flush=True)
        P.require(H.L.hash_file(path)==digest,"CALIBRATION_DIAGNOSTIC_SOURCE_CHANGED:"+year)
    summary={"format":"backtest_day_calibration_diagnostic_v1","reviewed_jobs":len(seen),
             "failed_jobs":len(failures),
             "factor_one_turnover_outlier_stockdays":sum(len(x["factor_one_turnover_outliers"]) for x in failures),"failed_target_keys":sum(x["target_days"] for x in failures),
             "reasons":dict(Counter(reason for x in failures for reason in x["reasons"])),
             "queue_by_year":queue_summary(queue,seen),
             "remaining_query_jobs":len(B.batch_choose(queue,seen,len(queue["jobs"]),deferred=deferred)),
             "interrupted_query_jobs":sorted(deferred),
             "interrupted_query_keys":sum(len(jobs[k]) for k in deferred),
             "formal_market_files_written":False,"provider_queries":0,"qmt_download_calls":0}
    H.S._save(work/"day-calibration-diagnostic.json",{"summary":summary,"failures":failures,"annual_day_sha256":hashes})
    print("DAY_CALIBRATION_DIAGNOSTIC="+json.dumps(summary,sort_keys=True),flush=True)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)

if __name__=="__main__":main()
