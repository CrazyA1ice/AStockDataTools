#!/usr/bin/env python3
"""Recover only actual missing Nov-2026 paid-241 stockdays from existing QMT cache.

The immutable original physical 240 month and ledger are read only. Missing
stockdays are recomputed from (1) the SHA-pinned QMT private month bridge and
(2) the already calibrated QMT 241 overlay. Only missing SH/SZ stockdays
are selected. Do not download history: xtdata.get_market_data_ex only.
A complete native 241 stockday is saved in the EXISTING project-private QMT
bulk shards and calibrated overlay, not a second production Parquet database.
An incomplete/missing QMT stockday gets NO false zero-row receipt, so it can
be refetched later under a separately authorized, SHA-guarded process.

No formal paid physical month, ledger, DAY or H5 is changed. BJ not supported.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date
import json
from pathlib import Path

import paid241_repair_inventory_readonly as I

FORMAT = "paid241_nov_targeted_cache_only_recovery_v1"
MONTH = "2026-11"
BATCH = 20


def jobs_for_missing(old, pinned, overlays, *, limit=BATCH, month=MONTH):
    """Pure deterministic daily batch plan for genuinely uncovered SH/SZ keys."""
    I.require(type(limit) is int and 1 <= limit <= BATCH,
              "NOV_CACHE_BATCH_LIMIT_INVALID")
    I.require(month in ("2026-10", "2026-11") and
              all(key[0].startswith(month) for key in old),
              "NOV_CACHE_OLD_KEYS_OUTSIDE_MONTH")
    missing = sorted(old - (pinned | overlays))
    unsupported = [key for key in missing
                   if key[1][:2] not in ("SH", "SZ") or len(key[1]) != 8]
    I.require(not unsupported, "NOV_CACHE_UNCALIBRATED_OR_UNSUPPORTED_MARKET")
    grouped = defaultdict(list)
    for day, symbol in missing:
        grouped[day].append(symbol[2:] + "." + symbol[:2])
    jobs = []
    for day, codes in sorted(grouped.items()):
        codes.sort()
        for offset in range(0, len(codes), limit):
            jobs.append({"day": day, "stocks": codes[offset:offset+limit]})
    I.require(sum(len(x["stocks"]) for x in jobs) == len(missing),
              "NOV_CACHE_PLAN_KEY_CONSERVATION_FAILED")
    return jobs, len(missing)


def make_plan(root, workspace, stage, work):
    import qmt_backtest_bulk_private as B
    root, workspace, stage = map(Path, (root, workspace, stage))
    work = B.check_work(work)
    old, sha = I.old_month(root, workspace, MONTH)
    pinned, pinned_identity = I.pinned_bridge_sources(root, stage)
    overlay, overlay_receipts = I.verified_overlay_sources(root, work)
    jobs, missing = jobs_for_missing(old, pinned, overlay)
    return {
        "format": FORMAT, "month": MONTH, "physical_month_sha256": sha,
        "pinned_source_identity_sha256": pinned_identity,
        "private_overlay_receipts_verified": overlay_receipts,
        "old_physical_stockdays": len(old),
        "already_covered_stockdays": len(old) - missing,
        "missing_stockdays": missing,
        "targeted_daily_batches": len(jobs),
        "jobs": jobs,
        "no_QMT_history_download": True,
        "no_production_market_write": True,
        "no_scheduler_changes": True,
        "status": "NOV_CACHE_RECOVERY_PLAN_ONLY",
    }


def cache_one(root, work, day, codes, *, reader, calibration,
              historical_gap_repair=False, emit=print):
    """Single <=20-code local QMT query, save ONLY actually complete 241 days."""
    import qmt_backtest_bulk_private as B
    import qmt_backtest_calibrated_overlay as O
    from qmt_1m_probe import normalize_frame
    actual = date.fromisoformat(day)
    B.requested_window(actual, actual,
                       historical_gap_repair=historical_gap_repair)
    codes = B.stock_list(codes)
    calendar = B.read_calendar_before_download(reader, actual, actual)
    I.require(calendar == [actual], "NOV_CACHE_QMT_CALENDAR_DISAGREES_LEDGER")
    frames = B.read_qmt(reader, codes, "1m", actual, actual)
    results = []
    for code in codes:
        outcome = {"day": day, "stock": code, "status": "INCOMPLETE_QMT_CACHE_NOT_WRITTEN"}
        try:
            frame = frames.get(code)
            rows = ([] if frame is None else
                    normalize_frame(frame, code, actual, actual))
            accepted, rejected = B.eligible_minute_days(rows, calendar)
            if actual not in accepted:
                outcome["reason"] = rejected.get(day, "NO_241_DATA")
            else:
                # Only accepted true native 241 bars. No empty/rejected
                # private receipt is created, avoiding stale immutable plans.
                coverage = {"calendar_days": [day],
                            "accepted_days": [day], "rejected": {}}
                stage = B.save_private(work, "1m", code, actual, actual,
                                       B.minute_records(accepted, code), coverage)
                I.require(stage["status"] in
                          ("PRIVATE_NATIVE_STAGE_VERIFIED", "REUSED_SHA_VERIFIED"),
                          "NOV_CACHE_NATIVE_STAGE_UNEXPECTED")
                overlay = O.build(root, work, actual, actual, [code],
                                  calibrated_context=calibration,
                                  historical_gap_repair=historical_gap_repair)
                valid = [x for x in overlay["results"]
                         if x["stock"] == code and x["status"] in
                         ("CALIBRATED_PRIVATE_SHARD", "REUSED_CALIBRATED")]
                I.require(len(valid) == 1 and valid[0]["accepted_days"] == 1
                          and valid[0]["rows"] == 241,
                          "NOV_CACHE_PAID_CALIBRATION_NOT_ACCEPTED")
                outcome = {"day": day, "stock": code,
                           "status": "PRIVATE_241_RECOVERED_AND_CALIBRATED",
                           "source_SHA": stage["sha256"],
                           "paid_overlay_SHA": valid[0]["sha256"]}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            outcome["status"] = "PRIVATE_CACHE_STOCK_REVIEW_REQUIRED"
            outcome["reason"] = type(exc).__name__ + ":" + str(exc)[:140]
        results.append(outcome)
        emit("NOV_CACHE_RECOVERY_STOCK=" +
             json.dumps(outcome, ensure_ascii=False, sort_keys=True))
    return results


def run(root, workspace, stage, work, *, action="plan",
        start_batch=0, max_batches=3, reader=None, emit=print):
    import qmt_backtest_calibrated_overlay as O
    import local_layout as L
    import market_month_storage as S
    I.require(action in ("plan", "cache-stage"),
              "NOV_CACHE_ONLY_ACTION_INVALID")
    I.require(type(start_batch) is int and start_batch == 0
              and type(max_batches) is int and 1 <= max_batches <= 200,
              "NOV_CACHE_BATCH_BOUNDS_INVALID")
    # Each successful private 241 stage changes the missing-set plan.
    # A persisted old start_batch index would silently skip later gaps.
    # Always replan from 0; one call can process all current batches.
    plan = make_plan(root, workspace, stage, work)
    if action == "plan":
        return {k: v for k, v in plan.items() if k != "jobs"}
    if reader is None:
        from xtquant import xtdata as reader
    calibration = O.load_cal(root, work)
    selected = plan["jobs"][start_batch:start_batch+max_batches]
    I.require(selected, "NOV_CACHE_NO_TARGET_BATCH")
    completed = []
    recovered = 0
    incomplete = 0
    review = 0
    for index, task in enumerate(selected, start=start_batch):
        # If any prior private stage completed, a rerun recalculates gap plan.
        # Avoid replay with old indices when source additions changed the plan.
        # The source+target physical ledger remain SHA-pinned throughout.
        I.require(L.hash_file(S.target_path(root, MONTH)) ==
                  plan["physical_month_sha256"],
                  "NOV_CACHE_LEGACY_PHYSICAL_SHA_CHANGED")
        result = cache_one(root, work, task["day"], task["stocks"],
                           reader=reader, calibration=calibration, emit=emit)
        recovered += sum(x["status"] ==
                         "PRIVATE_241_RECOVERED_AND_CALIBRATED" for x in result)
        incomplete += sum(x["status"] ==
                          "INCOMPLETE_QMT_CACHE_NOT_WRITTEN" for x in result)
        review += sum(x["status"] ==
                      "PRIVATE_CACHE_STOCK_REVIEW_REQUIRED" for x in result)
        completed.append(index)
    I.require(L.hash_file(S.target_path(root, MONTH)) ==
              plan["physical_month_sha256"],
              "NOV_CACHE_LEGACY_PHYSICAL_SHA_CHANGED_DURING_RUN")
    # Do not claim that a per-stock SHA valid private stage has independently
    # certified daily volume against TDX or purchased 09:30 semantics.
    return {
        "format": FORMAT, "status": "NOV_CACHE_PRIVATE_241_STAGE_PARTIAL",
        "month": MONTH, "start_batch": start_batch,
        "completed_batch_indices": completed,
        "new_private_241_stockdays": recovered,
        "incomplete_or_empty_QMT_cache_stockdays": incomplete,
        "isolated_private_source_stockdays": review,
        "missing_stockdays_at_plan_time": plan["missing_stockdays"],
        "physical_month_sha256": plan["physical_month_sha256"],
        "qmt_history_download_called": False,
        "qmt_cache_modified_by_this_process": False,
        "market_files_written": False,
        "market_task_changed": False,
        "remaining_missing_requires_new_readonly_inventory": True,
        "physical_month_replacement_authorized": False,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--stage", type=Path, required=True)
    ap.add_argument("--bulk-work", type=Path, required=True)
    ap.add_argument("--action", choices=("plan", "cache-stage"), default="plan")
    ap.add_argument("--start-batch", type=int, choices=(0,), default=0,
                    help="Always 0; target batches are recomputed after each stage")
    ap.add_argument("--max-batches", type=int, default=3)
    args = ap.parse_args(argv)
    try:
        result = run(args.root, args.workspace, args.stage, args.bulk_work,
                     action=args.action, start_batch=args.start_batch,
                     max_batches=args.max_batches)
        emit = ("NOV_CACHE_RECOVERY_RESULT=" if args.action == "cache-stage"
                else "NOV_CACHE_RECOVERY_PLAN=")
        print(emit+json.dumps(result, ensure_ascii=False, sort_keys=True),
              flush=True)
        return 0
    except Exception as exc:
        print("NOV_CACHE_RECOVERY_STOP_REVIEW_REQUIRED=" + json.dumps({
            "reason": type(exc).__name__ + ": " + str(exc)[:180],
            "qmt_history_download_called": False,
            "market_files_written": False,
            "market_task_changed": False,
        }, ensure_ascii=False, sort_keys=True), flush=True)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
