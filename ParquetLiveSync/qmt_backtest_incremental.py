#!/usr/bin/env python3
"""First post-2026-11-27 QMT day-incremental, paid-first private 1minute overlay.

Derives a new SHA-pinned batch plan from the actual first-pass 5225-symbol
snapshot. No automatic live-sector change and no overwrite of prior private
windows. The baseline stays fixed; newly listed symbols require a separate
explicit discovery track. Default plan does NOT call QMT or write any file.

Only explicit --action run --download --allow-qmt-cache-mutation triggers
QMT native 1m + independently sourced 1d cache writes. Catchup's immutable
per-batch receipts, SHA validated overlay and cache-only recovery are reused.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path

import qmt_backtest_bulk_private as B
import qmt_backtest_catchup as C
import qmt_backtest_calibrated_overlay as O

BASE_START = date(2026, 10, 14)
BASE_END = date(2026, 11, 27)
FIRST_INCREMENTAL = date(2026, 11, 28)
BASE_PLAN_SHA = "5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59"
FORMAT = "qmt_backtest_pinned_incremental_v1"


def require_closed_window(start, end, *, clock=None):
    B.require(isinstance(start, date) and isinstance(end, date)
              and start <= end and (end - start).days <= 62,
              "INCREMENTAL_WINDOW_INVALID_OR_TOO_LONG")
    B.require(start >= FIRST_INCREMENTAL,
              "INCREMENTAL_MUST_NOT_OVERLAP_FIRST_PASS")
    now = datetime.now(B.CN) if clock is None else clock
    last_closed_candidate = B.last_closed_day(now)
    B.require(end <= last_closed_candidate,
              "INCREMENTAL_END_NOT_YET_CLOSED")
    return last_closed_candidate


def derive(root_work, start, end, *, clock=None, minimum=4000):
    require_closed_window(start, end, clock=clock)
    original, actual_sha = C.load_pinned_plan(
        root_work, BASE_START, BASE_END, BASE_PLAN_SHA, minimum=minimum)
    B.require(actual_sha == BASE_PLAN_SHA
              and original["window"] == [str(BASE_START), str(BASE_END)],
              "INCREMENTAL_ORIGINAL_PLAN_INVALID")
    plan = {**original, "window": [str(start), str(end)],
            "derived_from_original_plan_sha256": BASE_PLAN_SHA,
            "incremental_overlay_only_not_paid_source": True}
    sha = hashlib.sha256(B.canonical(plan)).hexdigest()
    return plan, sha


def _plan_filename(work, start, end):
    return (B.check_work(work) / "coverage"
            / f"catchup-{start:%Y%m%d}-{end:%Y%m%d}.json")


def check_nonoverlapping_private_windows(work, start, end):
    folder = B.check_work(work) / "coverage"
    if not folder.exists():
        return
    B.require(not folder.is_symlink(), "INCREMENTAL_COVERAGE_DIR_LINKED")
    current = _plan_filename(work, start, end).name
    for file in folder.glob("catchup-*.json"):
        B.require(file.is_file() and not file.is_symlink(),
                  "INCREMENTAL_PLAN_FILE_LINKED")
        if file.name == current:
            continue
        document = O._load(file)
        window = document.get("window")
        B.require(document.get("format") == C.FORMAT
                  and isinstance(window, list) and len(window) == 2,
                  "INCREMENTAL_OLDER_PLAN_INVALID")
        existing_start, existing_end = (date.fromisoformat(x) for x in window)
        B.require(not (start <= existing_end and existing_start <= end),
                  "INCREMENTAL_OVERLAPPING_SOURCE_WINDOWS")


def _plan_result(start, end, plan, sha, *, materialized=False):
    return {"format": FORMAT, "status": "INCREMENTAL_PINNED_PLAN",
            "source_original_plan_sha256": BASE_PLAN_SHA,
            "window": [str(start), str(end)], "stock_count": len(plan["stocks"]),
            "batch_count": len(plan["batches"]), "batch_size": C.BATCH_SIZE,
            "incremental_plan_sha256": sha,
            "metadata_plan_saved": bool(materialized),
            "current_list_new_ipo_stocks_not_included": True,
            "calendar_sessions_must_be_checked_before_download": True,
            "qmt_history_download_called": False,
            "market_files_written": False}


def main_run(work, root, start, end, *, action="plan",
             start_batch=-1, max_batches=25, download=False,
             allow_cache_mutation=False, reader=None,
             clock=None, minimum=4000):
    B.require(action in ("plan", "prepare", "status", "run", "recover"),
              "INCREMENTAL_ACTION_INVALID")
    B.require(not download or (action == "run" and allow_cache_mutation),
              "INCREMENTAL_DOWNLOAD_EXPLICIT_DOUBLE_FLAG")
    B.require(not allow_cache_mutation or download,
              "INCREMENTAL_MUTATION_FLAG_UNPAIRED")
    B.require(action != "run" or (download and allow_cache_mutation),
              "INCREMENTAL_RUN_NOT_AUTHORIZED")
    B.require(type(start_batch) is int and start_batch >= -1
              and type(max_batches) is int and 1 <= max_batches <= 262,
              "INCREMENTAL_INVALID_BATCH_BOUND")
    plan, sha = derive(work, start, end, clock=clock, minimum=minimum)
    check_nonoverlapping_private_windows(work, start, end)
    if action == "plan":
        return _plan_result(start, end, plan, sha)
    if action == "prepare":
        C._save_plan(work, plan, sha)
        return _plan_result(start, end, plan, sha, materialized=True)
    # Status is genuinely read-only and needs no xtquant; expect prior plan.
    if action == "status":
        return C.run(root, work, start, end, action="status",
                     expected_plan_sha=sha, use_pinned_plan=True,
                     minimum=minimum, emit=lambda _: None)
    # Never silently create a plan at the same moment as the cache mutation.
    C.load_pinned_plan(work, start, end, sha, minimum=minimum)
    if reader is None:
        from xtquant import xtdata as reader
    if action == "run":
        B.require(hasattr(reader, "get_trading_dates"),
                  "INCREMENTAL_QMT_CALENDAR_API_MISSING")
        raw_calendar = reader.get_trading_dates(
            "SH", start_time=start.strftime("%Y%m%d"),
            end_time=end.strftime("%Y%m%d"), count=-1)
        B.require(raw_calendar is not None and len(raw_calendar) > 0,
                  "INCREMENTAL_WINDOW_HAS_NO_QMT_TRADING_SESSION")
        B.parse_calendar(raw_calendar, start, end)
    progress = C.run(root, work, start, end, action="status",
                     expected_plan_sha=sha, use_pinned_plan=True,
                     minimum=minimum, emit=lambda _: None)
    if progress["next_unfinished_batch_index"] is None:
        return {"status": "INCREMENTAL_ALL_BATCHES_ALREADY_COMPLETED",
                "plan_sha256": sha,
                "verified_completed_batches":
                    progress["completed_batches_verified"],
                "market_files_written": False,
                "qmt_history_download_called": False}
    index = (progress["next_unfinished_batch_index"]
             if start_batch == -1 else start_batch)
    # Recovery itself is restricted by catchup to a real original download
    # intent; unlike catchup.run it must never write zero-day receipts first.
    return C.run(root, work, start, end, action=action,
                 start_batch=index, max_batches=max_batches,
                 expected_plan_sha=sha, use_pinned_plan=True,
                 download=download, allow_cache_mutation=allow_cache_mutation,
                 reader=reader, minimum=minimum)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("D:/stock"))
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, required=True)
    p.add_argument("--action", choices=("plan", "prepare", "status", "run", "recover"),
                   default="plan")
    p.add_argument("--start-batch", type=int, default=-1)
    p.add_argument("--max-batches", type=int, default=25)
    p.add_argument("--download", action="store_true")
    p.add_argument("--allow-qmt-cache-mutation", action="store_true")
    args = p.parse_args(argv)
    try:
        response = main_run(args.work, args.root, args.start, args.end,
                            action=args.action, start_batch=args.start_batch,
                            max_batches=args.max_batches,
                            download=args.download,
                            allow_cache_mutation=args.allow_qmt_cache_mutation)
        print("QMT_BACKTEST_INCREMENTAL=" +
              json.dumps(response, ensure_ascii=False, sort_keys=True))
        return 0
    except Exception as exc:
        print("QMT_BACKTEST_INCREMENTAL_REVIEW_REQUIRED=" +
              json.dumps({"reason": type(exc).__name__ + ": " + str(exc)[:250],
                          "do_not_repeat_failed_download": True,
                          "purchased_files_written": False},
                         ensure_ascii=False, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
