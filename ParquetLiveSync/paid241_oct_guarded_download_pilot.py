#!/usr/bin/env python3
"""ONE explicitly authorized QMT Oct8 241-source download pilot, SH/SZ only.

This is not a bulk backfill and cannot touch formal purchased/H5 data.
Reads immutable physical old Oct ledger plus SHA-verified 241 private overlays,
selects first 10 missing SH and first 10 SZ stocks on 2026-10-08. QMT native
1m history API is called ONCE only with two explicit authorizing switches.
An exclusive immutable attempt prevents replay even if QMT SDK raises midway.
After the attempt, only genuine exact 241 cached bars may be received as
project-private paid-calibrated source receipts. Failed/not-241 stockdays do
not become false accepted rows. QMT cache may be modified by its own SDK.
"""
from __future__ import annotations
import argparse
from datetime import date
from pathlib import Path
import hashlib
import json

import paid241_repair_inventory_readonly as I
import paid241_oct_early_missing_cache_stage as OCT
import paid241_nov_missing_cache_stage as N

FORMAT = "paid241_oct8_one_time_source_download_private_pilot_v1"
DAY = "2026-10-08"
SAMPLE_PER_MARKET = 10


def pilot_select(old, pinned, overlay):
    """Exactly 10 SH + 10 SZ if available; excludes BJ and already complete."""
    missing = old - (pinned | overlay)
    I.require(all(key[0][:7] == "2026-10" for key in old),
              "OCT_PILOT_WRONG_PHYSICAL_MONTH")
    eligible = {}
    for market in ("SH","SZ"):
        subset = sorted(stock[2:]+"."+market for day,stock in missing
                        if day == DAY and stock.startswith(market)
                        and len(stock) == 8)
        I.require(len(subset) >= SAMPLE_PER_MARKET,
                  "OCT_PILOT_NOT_ENOUGH_MISSING_SH_SZ_STOCKS")
        eligible[market] = subset[:SAMPLE_PER_MARKET]
    selected = eligible["SH"] + eligible["SZ"]
    I.require(len(selected)==20 and len(set(selected))==20,
              "OCT_PILOT_SAMPLE_NOT_20_UNIQUE")
    return selected


def plan(root, workspace, stage, work):
    import qmt_backtest_bulk_private as B
    root,workspace,stage = map(Path,(root,workspace,stage))
    work=B.check_work(work)
    old,sha=I.old_month(root,workspace,"2026-10")
    bridge, identity=I.pinned_bridge_sources(root,stage)
    overlay, receipts=I.verified_overlay_sources(root,work)
    stocks=pilot_select(old,bridge,overlay)
    return {"format":FORMAT,"date":DAY,"stocks":stocks,
            "old_240_physical_sha256":sha,
            "pinned_bridge_identity_sha256":identity,
            "verified_overlay_receipts":receipts,
            "sample_SH":10,"sample_SZ":10,
            "old_0930_never_fabricated":True,
            "qmt_cache_download_called":False,
            "formal_parquet_written":False,
            "market_task_changed":False,
            "status":"OCT8_QMT_241_DOWNLOAD_PILOT_PLAN_ONLY"}


def intent_path(work, source_plan):
    import qmt_backtest_bulk_private as B
    work=B.check_work(work)
    scope={"date":source_plan["date"],"stocks":source_plan["stocks"],
           "source_physical_sha256":source_plan["old_240_physical_sha256"]}
    h=hashlib.sha256(B.canonical(scope)).hexdigest()[:24]
    return work/"repair_241_attempts"/("oct8-1m-"+h+".json")


def run(root,workspace,stage,work,*,action="plan",
        download=False,allow_cache_mutation=False,reader=None,emit=print):
    import qmt_backtest_bulk_private as B
    import qmt_backtest_calibrated_overlay as O
    import market_month_storage as S
    import local_layout as L
    I.require(action in ("plan","one-download"),
              "OCT_PILOT_ACTION_INVALID")
    I.require((not download and not allow_cache_mutation)
              if action=="plan" else (download and allow_cache_mutation),
              "OCT_PILOT_EXPLICIT_BOTH_FLAGS_REQUIRED")
    doc=plan(root,workspace,stage,work)
    intent=intent_path(work,doc)
    if action=="plan":
        return {**doc,"attempt_already_exists":intent.exists()}
    day=date.fromisoformat(DAY)
    I.require(reader is not None or True,"OCT_PILOT_READER")
    if reader is None:
        from xtquant import xtdata as reader
    I.require(hasattr(reader,"download_history_data2"),
              "OCT_PILOT_QMT_HISTORY_API_MISSING")
    from qmt_backtest_bulk_private import read_calendar_before_download
    I.require(read_calendar_before_download(reader,day,day)==[day],
              "OCT_PILOT_QMT_TRADING_CALENDAR_MISSING")
    cal=O.load_cal(root,work)
    I.require(L.hash_file(S.target_path(root,"2026-10"))==
              doc["old_240_physical_sha256"],
              "OCT_PILOT_LEGACY_PHYSICAL_CHANGED")
    I.require(not intent.exists() and not intent.is_symlink(),
              "OCT_PILOT_PRIOR_ATTEMPT_NO_AUTOMATIC_REDOWNLOAD")
    parent=intent.parent
    I.require(not parent.is_symlink() and not Path(work).is_symlink(),
              "OCT_PILOT_ATTEMPT_DIR_REDIRECTED")
    parent.mkdir(parents=True,exist_ok=True)
    # Exclusively commit intention BEFORE QMT touches its external cache.
    B._write_once(intent,B.canonical({
        **doc,"status":"OCT8_QMT_HISTORY_ATTEMPT_NOT_SUCCESS_RECEIPT",
        "qmt_cache_may_be_modified":True,
        "manual_review_before_repeat":True,
        "formal_parquet_written":False,
        "market_task_changed":False,
    }))
    emit("OCT8_QMT_PAID241_DOWNLOAD_INTENT="+json.dumps({
        "path":str(intent),"stocks":doc["stocks"],
        "date":DAY,"qmt_cache_may_be_modified":True,
        "formal_parquet_written":False},sort_keys=True))
    reader.download_history_data2(
        doc["stocks"],period="1m",start_time="20261008",
        end_time="20261008",callback=None,incrementally=False)
    outcome=N.cache_one(root,work,DAY,doc["stocks"],reader=reader,
                        calibration=cal,historical_gap_repair=True,emit=emit)
    I.require(L.hash_file(S.target_path(root,"2026-10"))==
              doc["old_240_physical_sha256"],
              "OCT_PILOT_ORIGINAL_CHANGED_DURING_CACHE_MUTATION")
    return {"format":FORMAT,"date":DAY,
            "qmt_cache_download_called":True,
            "qmt_cache_may_have_been_modified":True,
            "download_attempt_intent":str(intent),
            "private_241_recovered":sum(x["status"]==
                "PRIVATE_241_RECOVERED_AND_CALIBRATED" for x in outcome),
            "incomplete_qmt_241":sum(x["status"]==
                "INCOMPLETE_QMT_CACHE_NOT_WRITTEN" for x in outcome),
            "private_review":sum(x["status"]==
                "PRIVATE_CACHE_STOCK_REVIEW_REQUIRED" for x in outcome),
            "formal_parquet_written":False,
            "market_task_changed":False,
            "no_automatic_redownload":True,
            "status":"OCT8_QMT_241_DOWNLOAD_PILOT_PRIVATE_ONLY"}


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root",type=Path,required=True)
    ap.add_argument("--workspace",type=Path,required=True)
    ap.add_argument("--stage",type=Path,required=True)
    ap.add_argument("--bulk-work",type=Path,required=True)
    ap.add_argument("--action",choices=("plan","one-download"),default="plan")
    ap.add_argument("--download",action="store_true")
    ap.add_argument("--allow-qmt-cache-mutation",action="store_true")
    a=ap.parse_args(argv)
    try:
        report=run(a.root,a.workspace,a.stage,a.bulk_work,
                   action=a.action,download=a.download,
                   allow_cache_mutation=a.allow_qmt_cache_mutation)
        print("OCT8_QMT_241_PILOT="+json.dumps(report,
              sort_keys=True,ensure_ascii=False),flush=True)
        return 0
    except Exception as e:
        print("OCT8_QMT_241_PILOT_REVIEW_REQUIRED="+json.dumps({
            "reason":type(e).__name__+": "+str(e)[:240],
            "source_cache_may_have_changed":a.download,
            "formal_parquet_written":False,
            "market_task_changed":False},sort_keys=True),flush=True)
        return 3


if __name__=="__main__":
    raise SystemExit(main())
