#!/usr/bin/env python3
"""Targeted pre-10/14 source recovery from EXISTING QMT native 241 cache.

The old ASOF 2026-10-08/09/12/13 source is confirmed 240 only.
Use original SHA-pinned physical Oct-2026 monthly 240 stockday membership and
existing private 241 receipts to select ONLY genuinely missing stockdays.
SHA-pin original legacy month, read QMT cache without history download,
accept real EXACT 241 stockdays, preserve 09:30 and write only SHA-receipted
project-private repair shards and already-calibrated paid 241 QMT overlays.

North Beijing market is excluded (no independently measured BJ paid anchor).
Do NOT invent 09:30, download history, alter 240 original, alter H5,
create a second production database, or change the 20:05 Windows task.
"""
from __future__ import annotations
import argparse
from collections import Counter
import json
from pathlib import Path

import paid241_repair_inventory_readonly as I
import paid241_nov_missing_cache_stage as N

MONTH = "2026-10"
DAYS = frozenset(("2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13"))
FORMAT = "paid241_oct_early_targeted_cache_only_recovery_v1"


def early_gap_jobs(old, pinned, overlay):
    """Pure plan: SH/SZ can use sealed 3-category gate; BJ stays isolated."""
    I.require(all(key[0].startswith(MONTH) for key in old),
              "OCT_CACHE_OLD_KEYS_OUTSIDE_OCT")
    missing = old - (pinned | overlay)
    I.require(all(day in DAYS for day, _ in missing),
              "OCT_CACHE_MISSING_OUTSIDE_FOUR_EARLY_DAYS")
    by_market = Counter(stock[:2] for _, stock in missing)
    I.require(set(by_market) <= {"BJ", "SH", "SZ"},
              "OCT_CACHE_UNKNOWN_STOCK_EXCHANGE")
    eligible = {key for key in missing if key[1][:2] in ("SH", "SZ")}
    jobs, count = N.jobs_for_missing(eligible, set(), set(), month=MONTH)
    I.require(count + by_market.get("BJ", 0) == len(missing),
              "OCT_CACHE_GAP_CONSERVATION_FAILED")
    return jobs, {"missing_total": len(missing),
                  "qmt_cache_eligible_SH_SZ_stockdays": count,
                  "bj_paid_calibration_missing_stockdays": by_market.get("BJ", 0),
                  "by_market": dict(by_market),
                  "targeted_daily_batches": len(jobs),
                  "baseline_early_dates": sorted(DAYS),
                  "bj_market_never_promoted_without_purchased_anchor": True}


def plan(root, workspace, stage, work):
    import qmt_backtest_bulk_private as B
    root, workspace, stage = map(Path, (root, workspace, stage))
    work = B.check_work(work)
    old, sha = I.old_month(root, workspace, MONTH)
    pinned, identity = I.pinned_bridge_sources(root, stage)
    overlay, receipts = I.verified_overlay_sources(root, work)
    jobs, details = early_gap_jobs(old, pinned, overlay)
    return {"format": FORMAT, "month": MONTH,
            "original_240_physical_sha256": sha,
            "private_pinned_source_identity_sha256": identity,
            "verified_overlay_receipt_files": receipts,
            "old_240_stockdays": len(old),
            **details, "jobs": jobs, "no_QMT_history_download": True,
            "no_physical_market_write": True,
            "status": "OCT_EARLY_GAP_CACHE_ONLY_PLAN"}


def run(root, workspace, stage, work, *, action="plan",
        max_batches=3, reader=None, emit=print):
    import market_month_storage as S
    import qmt_backtest_calibrated_overlay as O
    import local_layout as L
    I.require(action in ("plan", "cache-stage"),
              "OCT_CACHE_ACTION_INVALID")
    I.require(type(max_batches) is int and 1 <= max_batches <= 200,
              "OCT_CACHE_MAX_BATCHES_INVALID")
    result = plan(root, workspace, stage, work)
    if action == "plan":
        return {k:v for k,v in result.items() if k != "jobs"}
    if not result["jobs"]:
        return {"status": "OCT_EARLY_NO_ELIGIBLE_SH_SZ_GAPS",
                "missing_total": result["missing_total"],
                "bj_paid_calibration_missing_stockdays":
                    result["bj_paid_calibration_missing_stockdays"],
                "market_files_written": False,
                "market_task_changed": False}
    if reader is None:
        from xtquant import xtdata as reader
    cal = O.load_cal(root, work)
    records = []
    for task in result["jobs"][:max_batches]:
        I.require(L.hash_file(S.target_path(root, MONTH)) ==
                  result["original_240_physical_sha256"],
                  "OCT_CACHE_ORIGINAL_240_MONTH_SHA_CHANGED")
        records.extend(N.cache_one(root, work, task["day"], task["stocks"],
                                   reader=reader, calibration=cal,
                                   historical_gap_repair=True, emit=emit))
    I.require(L.hash_file(S.target_path(root, MONTH)) ==
              result["original_240_physical_sha256"],
              "OCT_CACHE_ORIGINAL_240_MONTH_SHA_CHANGED_DURING_REPAIR")
    return {
        "status": "OCT_EARLY_PRIVATE_CACHE_241_PARTIAL_STAGE",
        "original_240_physical_sha256": result["original_240_physical_sha256"],
        "targeted_batches_executed": min(max_batches, len(result["jobs"])),
        "new_private_241_stockdays": sum(r["status"] ==
            "PRIVATE_241_RECOVERED_AND_CALIBRATED" for r in records),
        "QMT_cache_missing_or_incomplete_stockdays": sum(r["status"] ==
            "INCOMPLETE_QMT_CACHE_NOT_WRITTEN" for r in records),
        "isolated_private_recovery_stockdays": sum(r["status"] ==
            "PRIVATE_CACHE_STOCK_REVIEW_REQUIRED" for r in records),
        "bj_paid_calibration_missing_stockdays":
            result["bj_paid_calibration_missing_stockdays"],
        "remaining_gaps_require_new_source_inventory": True,
        "qmt_history_download_called": False,
        "market_files_written": False,
        "market_task_changed": False,
        "physical_month_replacement_authorized": False,
    }


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--stage", type=Path, required=True)
    ap.add_argument("--bulk-work", type=Path, required=True)
    ap.add_argument("--action", choices=("plan","cache-stage"), default="plan")
    ap.add_argument("--max-batches", type=int, default=3)
    args=ap.parse_args(argv)
    try:
        report=run(args.root,args.workspace,args.stage,args.bulk_work,
                   action=args.action,max_batches=args.max_batches)
        print("OCT_EARLY_241_CACHE_RECOVERY="+json.dumps(
            report, ensure_ascii=False, sort_keys=True), flush=True)
        return 0
    except Exception as exc:
        print("OCT_EARLY_241_CACHE_RECOVERY_STOP="+json.dumps({
            "reason":type(exc).__name__+":"+str(exc)[:200],
            "qmt_history_download_called":False,
            "market_files_written":False,"market_task_changed":False,
        },ensure_ascii=False,sort_keys=True),flush=True)
        return 3


if __name__=="__main__":
    raise SystemExit(main())
