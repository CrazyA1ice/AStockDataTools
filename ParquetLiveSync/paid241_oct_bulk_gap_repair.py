#!/usr/bin/env python3
"""Resume-safe targeted historical recovery, four early-Oct sessions, SH/SZ only.
Uses existing calibrated private shards, never writes the official database.
Network download requires explicit flags; interrupted attempts are cache-only.
Group the same contiguous missing trading dates into <=20-stock API requests.
"""
from __future__ import annotations
import argparse
from collections import defaultdict, Counter
from datetime import date
import hashlib
import json
from pathlib import Path

import paid241_repair_inventory_readonly as I
import paid241_oct_guarded_download_pilot as P
import paid241_nov_missing_cache_stage as N

FORMAT = "paid241_oct_bulk_targeted_repair_v1"
DAYS = ("2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13")


def batches(keys):
    """No request includes a stockday outside the missing-key set."""
    by_stock = defaultdict(set)
    for day, sym in keys:
        I.require(day in DAYS and len(sym)==8 and sym[:2] in ("SH","SZ"),
                  "OCT_BULK_SCOPE_INVALID")
        by_stock[sym[2:]+"."+sym[:2]].add(day)
    groups = defaultdict(list)
    for code, dates in sorted(by_stock.items()):
        run = []
        for day in DAYS:
            if day in dates:
                run.append(day)
            elif run:
                groups[tuple(run)].append(code)
                run = []
        if run:
            groups[tuple(run)].append(code)
    jobs = []
    for dates, codes in sorted(groups.items()):
        for i in range(0,len(codes),20):
            jobs.append({"days":list(dates),"stocks":codes[i:i+20]})
    I.require(sum(len(j["days"])*len(j["stocks"]) for j in jobs)==len(keys),
              "OCT_BULK_KEY_CONSERVATION")
    return jobs


def keys_for(job):
    import qmt_backtest_bulk_private as B
    dates=job["days"]
    codes=B.stock_list(job["stocks"])
    I.require(type(dates) is list and dates and all(d in DAYS for d in dates)
              and dates==list(DAYS[DAYS.index(dates[0]):DAYS.index(dates[-1])+1])
              and all(c.endswith((".SH",".SZ")) for c in codes),
              "OCT_BULK_INTENT_SCOPE_INVALID")
    return {(day,c.split(".")[1]+c.split(".")[0]) for day in dates for c in codes}


def attempted_keys(folder, old_sha, identity, old):
    found=set()
    if not folder.exists():
        return found
    I.require(folder.is_dir() and not folder.is_symlink(),"OCT_BULK_INTENT_DIR_UNSAFE")
    for path in sorted(folder.glob("*.json")):
        I.require(path.is_file() and not path.is_symlink()
                  and path.stat().st_size<=65536,"OCT_BULK_INTENT_UNSAFE")
        doc=json.loads(path.read_bytes())
        I.require(doc.get("format")==FORMAT
                  and doc.get("old_sha")==old_sha
                  and doc.get("bridge_identity")==identity
                  and doc.get("formal_parquet_written") is False,
                  "OCT_BULK_PRIOR_INTENT_IDENTITY_DRIFT")
        keys=keys_for(doc["job"])
        I.require(keys<=old and not keys&found,"OCT_BULK_PRIOR_INTENT_KEY_CONFLICT")
        found.update(keys)
    return found


def run(root,workspace,stage,work,*,action="plan",download=False,
        allow_cache_mutation=False,max_batches=400,reader=None,emit=print):
    import qmt_backtest_bulk_private as B
    import qmt_backtest_calibrated_overlay as O
    import market_month_storage as S
    import local_layout as L
    I.require(action in ("plan","resume"),"OCT_BULK_ACTION_INVALID")
    I.require((download and allow_cache_mutation) if action=="resume"
              else not download and not allow_cache_mutation,
              "OCT_BULK_EXPLICIT_FLAGS_REQUIRED")
    I.require(type(max_batches) is int and 1<=max_batches<=1200,
              "OCT_BULK_BATCH_BOUND")
    work=B.check_work(work)
    old,sha=I.old_month(root,workspace,"2026-10")
    bridge,identity=I.pinned_bridge_sources(root,stage)
    overlay,_=I.verified_overlay_sources(root,work)
    _,pilot,pilot_codes=P.load_existing_intent(work)
    pilot_keys={(P.DAY,L.normal_symbol(c)) for c in pilot_codes}
    I.require(pilot.get("old_240_physical_sha256")==sha
              and pilot.get("pinned_bridge_identity_sha256")==identity
              and pilot_keys<=old and pilot_keys<=overlay|bridge,
              "OCT_BULK_PILOT_NOT_FULLY_VERIFIED")
    missing=old-(bridge|overlay)
    I.require(all(d in DAYS and s[:2] in ("SH","SZ","BJ") for d,s in missing),
              "OCT_BULK_UNEXPECTED_MISSING_SCOPE")
    eligible={k for k in missing if k[1][:2] in ("SH","SZ")}
    bj=len(missing-eligible)
    folder=work/"repair_241_attempts"/"oct_early_bulk"
    I.require(not folder.parent.is_symlink(),"OCT_BULK_INTENT_PARENT_UNSAFE")
    previous=attempted_keys(folder,sha,identity,old)
    recover=eligible&previous
    fresh=eligible-previous
    recovery_jobs=batches(recover)
    fresh_jobs=batches(fresh)
    base={"format":FORMAT,"old_sha":sha,"missing_SH_SZ_at_start":len(eligible),
          "missing_BJ_at_start":bj,"prior_attempt_missing":len(recover),
          "fresh_missing":len(fresh),"fresh_download_batches":len(fresh_jobs),
          "cache_recovery_batches":len(recovery_jobs),
          "formal_parquet_written":False,"market_task_changed":False}
    if action=="plan":
        return {**base,"status":"OCT_BULK_PLAN_ONLY","download_calls":0}
    if not eligible:
        return {**base,"status":"OCT_BULK_SH_SZ_COMPLETE","download_calls":0,
                "remaining_SH_SZ_estimate":0}
    if reader is None:
        from xtquant import xtdata as reader
    cal=O.load_cal(root,work)
    folder.mkdir(parents=True,exist_ok=True)
    counts=Counter()
    download_calls=0
    executed=0
    # One verified source census per invocation, not one per API request.
    # Attempted keys are never downloaded again even if batch composition changes.
    for is_fresh,jobs in ((False,recovery_jobs),(True,fresh_jobs)):
        for job in jobs:
            if executed>=max_batches:
                break
            if is_fresh:
                start,end=map(date.fromisoformat,(job["days"][0],job["days"][-1]))
                I.require(B.read_calendar_before_download(reader,start,end)==
                          [date.fromisoformat(d) for d in job["days"]],
                          "OCT_BULK_CALENDAR_CHANGED")
                digest=hashlib.sha256(B.canonical(job)).hexdigest()
                attempt=folder/(digest+".json")
                B._write_once(attempt,B.canonical({
                    "format":FORMAT,"old_sha":sha,"bridge_identity":identity,
                    "job":job,"formal_parquet_written":False,
                    "status":"ATTEMPT_NOT_SUCCESS_RECEIPT"}))
                emit("OCT_BULK_DOWNLOAD="+json.dumps({"batch":executed+1,**job}),flush=True)
                reader.download_history_data2(job["stocks"],period="1m",
                    start_time=start.strftime("%Y%m%d"),end_time=end.strftime("%Y%m%d"),
                    callback=None,incrementally=False)
                download_calls+=1
            batch_counts=Counter()
            for day in job["days"]:
                rows=N.cache_one(root,work,day,job["stocks"],reader=reader,
                       calibration=cal,historical_gap_repair=True,emit=lambda _:None)
                I.require(len(rows)==len(job["stocks"]),"OCT_BULK_RESULT_COUNT")
                for row in rows:
                    batch_counts[row["status"]]+=1
                    if row["status"]!="PRIVATE_241_RECOVERED_AND_CALIBRATED":
                        emit("OCT_BULK_GAP="+json.dumps(row,sort_keys=True))
            counts.update(batch_counts)
            executed+=1
            emit("OCT_BULK_BATCH="+json.dumps({"executed":executed,
                 "download":is_fresh,"days":job["days"],"stocks":len(job["stocks"]),
                 "result":dict(batch_counts)},sort_keys=True))
            if is_fresh and not batch_counts["PRIVATE_241_RECOVERED_AND_CALIBRATED"]:
                raise ValueError("OCT_BULK_ZERO_241_AFTER_DOWNLOAD_STOP")
    I.require(L.hash_file(S.target_path(root,"2026-10"))==sha,
              "OCT_BULK_ORIGINAL_PHYSICAL_CHANGED")
    recovered=counts["PRIVATE_241_RECOVERED_AND_CALIBRATED"]
    return {**base,"status":"OCT_BULK_PRIVATE_STAGE_COMPLETE_OR_PARTIAL",
            "executed_batches":executed,"download_calls":download_calls,
            "new_private_241":recovered,"outcomes":dict(counts),
            "remaining_SH_SZ_estimate":len(eligible)-recovered,
            "final_full_inventory_required":True}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","stage","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--action",choices=("plan","resume"),default="plan")
    p.add_argument("--download",action="store_true")
    p.add_argument("--allow-qmt-cache-mutation",action="store_true")
    p.add_argument("--max-batches",type=int,default=400)
    a=p.parse_args(argv)
    try:
        report=run(a.root,a.workspace,a.stage,a.bulk_work,action=a.action,
                   download=a.download,allow_cache_mutation=a.allow_qmt_cache_mutation,
                   max_batches=a.max_batches,emit=lambda message,**kw:print(message,flush=True))
        print("OCT_BULK_REPAIR_RESULT="+json.dumps(report,sort_keys=True),flush=True)
        return 0
    except Exception as e:
        print("OCT_BULK_REPAIR_STOP="+json.dumps({"reason":str(e),
              "formal_parquet_written":False,"market_task_changed":False,
              "prior_attempts_preserved":True},sort_keys=True),flush=True)
        return 3


if __name__=="__main__":
    raise SystemExit(main())
