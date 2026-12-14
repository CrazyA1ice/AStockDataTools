#!/usr/bin/env python3
"""Inspect the remaining exact DAY keys without changing admitted evidence.

Blank turnover is not zero. A failed annual calibration stays failed.
Optional bounded provider probes for previously unreviewed residual jobs
are isolated from ordinary receipt admission and cannot authorize trading.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
from pathlib import Path
import subprocess
import sys
import backtest_exact_gap_source_pilot as P
import backtest_baostock_day_pilot as B
import backtest_day_status_evidence as D
import backtest_day_evidence_closeout as C

def pattern(row,calibrated,conflict,valid):
    if row is None:return "DATE_ABSENT_UNKNOWN"
    if conflict:return "PROVIDER_CONTROL_CONFLICT"
    if row["tradestatus"]=="1":
        return ("TRADED_ROW_REQUIRES_FORMAL_REVIEW" if not row.get("numeric_invalid")
                and valid(row) else "INVALID_TRADED_ROW")
    if B.suspended(row):
        return ("STRICT_SHAPE_CALIBRATED_REVIEW" if calibrated
                else "STRICT_SHAPE_UNCALIBRATED")
    raw=[row.get(f) for f in ("volume","amount")]
    numeric=[B.numeric(x) for x in raw]
    # Missing fields must actually be blank, not nonfinite or malformed.
    if any(v is None and x not in ("",None) for x,v in zip(raw,numeric)):
        return "STATUS0_INVALID_TURNOVER"
    if any(v is not None and v!=0 for v in numeric):
        return "STATUS0_NONZERO_TURNOVER"
    if all(v is not None for v in numeric):
        return "STATUS0_OTHER_INCONSISTENCY"
    prices=[B.numeric(row.get(f)) for f in ("open","high","low","close","preclose")]
    if all(v is not None and v>0 for v in prices) and len(set(prices))==1:
        return ("STATUS0_BLANK_TURNOVER_FLAT_CALIBRATED" if calibrated
                else "STATUS0_BLANK_TURNOVER_FLAT_UNCALIBRATED")
    if all(v is None for v in prices):
        return "STATUS0_BLANK_TURNOVER_NO_PRICE"
    return "STATUS0_BLANK_TURNOVER_OTHER_PRICE"

def classify_residual(row,raw,valid):
    if raw is None and row["status"]=="UNREVIEWED_UNKNOWN":
        return "NO_PROVIDER_QUERY"
    return pattern(raw,row.get("provider_calibrated",False),
                   row.get("provider_control_conflict",False),valid)

def run(root,work,probe_jobs):
    import backtest_targeted_day_repair as H
    jobs,reports,_,_=P.plan(work)
    cp=work/"day-evidence-closeout.json";dp=work/"day-status-evidence.json"
    closeout=P.load(cp);day=P.load(dp)
    P.require(closeout["format"]=="backtest_day_evidence_closeout_v1"
              and closeout["evidence_input_sha256"]["day-status-evidence.json"]==H.L.hash_file(dp),
              "RESIDUAL_CLOSEOUT_BINDING")
    base=H.L.storage_root(root);hashes={}
    for year,doc in reports.items():
        path=H.annual(base,"day",int(year))
        expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(path)==expected==closeout["annual_day_sha256"][year],
                  "RESIDUAL_DAY_SHA:"+year)
        hashes[year]=expected
    for name,digest in closeout["evidence_input_sha256"].items():
        P.require(name in ("baostock-stock-basic-snapshot.json","day-status-evidence.json",
                  "exchange-delist-evidence.json","stock-basic-evidence.json")
                  and H.L.hash_file(work/name)==digest,"RESIDUAL_EVIDENCE_SHA")
    prior=C.index(day["records"]);all_rows=C.index(closeout["records"])
    P.require(set(prior)==set(all_rows) and all(r["status"]==prior[k]["status"]
              for k,r in all_rows.items()),"RESIDUAL_KEY_SCOPE")
    targets={k:r for k,r in all_rows.items() if r["evidence_tier"]=="RESIDUAL_REVIEW"}
    P.require(len(targets)==closeout["counts"]["RESIDUAL_REVIEW"],"RESIDUAL_COUNT")
    receipts=B.existing_receipts(work,jobs,reports)
    raw_by_job={}
    grouped=defaultdict(list)
    for k,r in targets.items():
        y,s,d=k;grouped[(str(y),s)].append(r)
    missing=[]
    for (y,s),rows in sorted(grouped.items()):
        if (y,s) not in receipts:
            P.require(all(r["status"]=="UNREVIEWED_UNKNOWN" for r in rows),"RESIDUAL_MISSING_RECEIPT")
            missing.append((y,s));continue
        doc=receipts[(y,s)]
        digest=D.receipt_digest(doc)
        P.require(all(r.get("provider_receipt_content_sha256")==digest for r in rows),
                  "RESIDUAL_RECEIPT_BINDING")
        calendar={date.fromisoformat(d) for d in reports[y]["calendar"]}
        raw_by_job[(y,s)]=B.parse_rows(doc["provider_rows"],s,calendar)
    new_queries=0;probe_errors={}
    probe_dir=work/"day-residual-provider-probes"
    if probe_jobs:
        import baostock as bs
        probe_dir.mkdir(exist_ok=True)
        for y,s in missing[:probe_jobs]:
            dest=probe_dir/(y+"-"+s+".json")
            dates=sorted(r["day"] for r in grouped[(y,s)])
            if dest.exists():
                doc=P.load(dest)
                P.require(doc["format"]=="backtest_residual_provider_probe_v1"
                          and doc["year"]==y and doc["symbol"]==s
                          and doc["formal_day_sha256"]==hashes[y] and doc["target_dates"]==dates,
                          "RESIDUAL_PROBE_BINDING")
            else:
                print("DAY_RESIDUAL_PROBE_START="+json.dumps({"year":y,"symbol":s,"keys":len(dates)}),flush=True)
                # The child has no market writer and returns raw rows only.
                try:
                    cmd=[sys.executable,"-u","-B",str(Path(__file__).resolve()),
                         "--probe-worker",y,s]
                    new_queries+=1
                    result=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",
                                          errors="replace",timeout=60)
                    P.require(result.returncode==0,"RESIDUAL_PROVIDER_CHILD:"+result.stderr[-300:])
                    lines=[x for x in result.stdout.splitlines() if x.startswith("RAW_PROVIDER_ROWS=")]
                    P.require(len(lines)==1,"RESIDUAL_PROVIDER_OUTPUT")
                    doc={"format":"backtest_residual_provider_probe_v1","year":y,"symbol":s,
                         "formal_day_sha256":hashes[y],"target_dates":dates,
                         "provider_rows":json.loads(lines[0].split("=",1)[1])}
                    calendar={date.fromisoformat(d) for d in reports[y]["calendar"]}
                    B.parse_rows(doc["provider_rows"],s,calendar)
                    H.S._save(dest,doc)
                except (subprocess.TimeoutExpired,ValueError) as exc:
                    probe_errors[y+"-"+s]=str(exc)[:300]
                    continue
            calendar={date.fromisoformat(d) for d in reports[y]["calendar"]}
            raw_by_job[(y,s)]=B.parse_rows(doc["provider_rows"],s,calendar)
    counts=Counter();by_prior=defaultdict(Counter);details=[]
    for (y,s,d),r in sorted(targets.items()):
        k=(str(y),s);raw=raw_by_job.get(k,{}).get(date.fromisoformat(d))
        status=(classify_residual(r,raw,H.valid) if k not in raw_by_job or raw is not None
                else "DATE_ABSENT_UNKNOWN")
        counts[status]+=1;by_prior[r["status"]][status]+=1
        details.append({"year":y,"symbol":s,"day":d,"prior_status":r["status"],
                        "diagnostic":status,"raw_provider":raw,
                        "calibrated":r.get("provider_calibrated",False),
                        "allow_synthetic_bar":False,"authorize_trade_from_gap":False})
    for y,digest in hashes.items():
        P.require(H.L.hash_file(H.annual(base,"day",int(y)))==digest,"RESIDUAL_DAY_CHANGED")
    result={"format":"backtest_day_residual_review_v1","counts":dict(counts),
            "by_prior_status":{k:dict(c) for k,c in sorted(by_prior.items())},
            "residual_keys":len(details),"records":details,"unreviewed_job_groups":len(missing),
            "probe_errors":probe_errors,"provider_queries":new_queries,"qmt_download_calls":0,
            "closeout_sha256":H.L.hash_file(cp),"formal_market_files_written":False,
            "strict_gate_changed":False,"historical_pit_master_certified":False}
    dest=work/"day-residual-review.json";H.S._save(dest,result)
    print("DAY_RESIDUAL_REVIEW="+json.dumps({k:v for k,v in result.items() if k!="records"},
          sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path);p.add_argument("--work",type=Path)
    p.add_argument("--probe-jobs",type=int,default=0)
    p.add_argument("--probe-worker",nargs=2)
    a=p.parse_args()
    if a.probe_worker:
        import baostock as bs
        y,s=a.probe_worker
        login=bs.login()
        P.require(login.error_code=="0","RESIDUAL_LOGIN")
        try:rows=B.collect(bs,y,s)
        finally:bs.logout()
        print("RAW_PROVIDER_ROWS="+json.dumps(rows),flush=True)
        return
    P.require(a.root is not None and a.work is not None and 0<=a.probe_jobs<=5
              and a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"RESIDUAL_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.probe_jobs)
if __name__=="__main__":main()
