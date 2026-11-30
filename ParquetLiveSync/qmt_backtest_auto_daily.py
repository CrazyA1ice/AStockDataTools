#!/usr/bin/env python3
"""Safe next-closed-session QMT incrementals for the pinned 5225-stock snapshot.

Default 'plan': entirely read-only; no QMT API access and no market writes.
Explicit 'run' needs BOTH download flags and never retries an attempted
history download. Existing partial windows resume first. Missing holidays are
covered in the NEXT window once QMT independently confirms a trading session.
This does not discover new IPOs, BJ or historical delisted symbols.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re

import qmt_backtest_bulk_private as B
import qmt_backtest_catchup as C
import qmt_backtest_incremental as I

FORMAT = "qmt_pinned_daily_unattended_plan_v1"
PLAN_NAME = re.compile(r"^catchup-(\d{8})-(\d{8})\.json$")


def choose(work, *, clock=None, minimum=4000):
    """Read/check immutable plan+completed evidence; choose earliest unfinished."""
    now = datetime.now(B.CN) if clock is None else clock
    last_closed = B.last_closed_day(now)
    original, original_sha = C.load_pinned_plan(
        work, I.BASE_START, I.BASE_END, I.BASE_PLAN_SHA, minimum=minimum)
    B.require(original_sha == I.BASE_PLAN_SHA,
              "AUTO_DAILY_ORIGINAL_PLAN_CHANGED")
    folder = B.check_work(work) / "coverage"
    B.require(not folder.is_symlink(), "AUTO_DAILY_COVERAGE_SYMLINK")
    candidates = []
    for file in folder.glob("catchup-*.json"):
        B.require(file.is_file() and not file.is_symlink(),
                  "AUTO_DAILY_PLAN_UNSAFE")
        m = PLAN_NAME.fullmatch(file.name)
        B.require(m is not None, "AUTO_DAILY_UNRECOGNIZED_PLAN")
        start, end = (date.fromisoformat(
            token[:4] + "-" + token[4:6] + "-" + token[6:])
            for token in m.groups())
        if [start, end] == [I.BASE_START, I.BASE_END]:
            continue
        B.require(start >= I.FIRST_INCREMENTAL and start <= end,
                  "AUTO_DAILY_PLAN_OUT_OF_BOUNDS")
        expected, sha = I.derive(work, start, end, clock=now,
                                 minimum=minimum)
        loaded, actual = C.load_pinned_plan(
            work, start, end, sha, minimum=minimum)
        B.require(actual == sha and loaded == expected,
                  "AUTO_DAILY_PLAN_IDENTITY_DRIFT")
        candidates.append((start, end, sha))
    candidates.sort()
    previous_end = I.BASE_END
    for start, end, sha in candidates:
        B.require(start == previous_end + timedelta(days=1),
                  "AUTO_DAILY_NONCONTIGUOUS_WINDOW_MUST_NOT_SKIP_DATES")
        progress = C.run(None, work, start, end, action="status",
                         expected_plan_sha=sha, use_pinned_plan=True,
                         minimum=minimum, emit=lambda _: None)
        if progress["next_unfinished_batch_index"] is not None:
            B.require((start, end, sha) == candidates[-1],
                      "AUTO_DAILY_LATER_PLAN_BEFORE_EARLIER_COMPLETE")
            return {"format": FORMAT, "status": "RESUME_PREVIOUS_WINDOW",
                    "window": [str(start), str(end)],
                    "plan_sha256": sha,
                    "completed_batches": progress["completed_batches_verified"],
                    "remaining_batches": progress["remaining_batches"],
                    "next_unfinished_batch": progress["next_unfinished_batch_index"],
                    "next_batch_safe_mode":
                        progress["next_unfinished_safe_resume_mode"],
                    "all_prior_windows_verified": True,
                    "qmt_history_download_called": False,
                    "market_files_written": False}
        previous_end = end
    next_start = previous_end + timedelta(days=1)
    if next_start > last_closed:
        return {"format": FORMAT, "status": "NO_NEW_CLOSED_SESSION",
                "last_completed_window_end": str(previous_end),
                "last_closed_weekday": str(last_closed),
                "all_prior_windows_verified": True,
                "qmt_history_download_called": False,
                "market_files_written": False}
    next_end = min(next_start + timedelta(days=62), last_closed)
    return {"format": FORMAT, "status": "NEW_CLOSED_WINDOW_CANDIDATE",
            "window": [str(next_start), str(next_end)],
            "source_original_plan_sha256": original_sha,
            "calendar_not_yet_checked": True,
            "all_prior_windows_verified": True,
            "qmt_history_download_called": False,
            "market_files_written": False}


def run(work, root, *, action="plan", max_batches=262,
        download=False, allow_cache_mutation=False,
        reader=None, clock=None, minimum=4000, emit=print):
    B.require(action in ("plan", "run"), "AUTO_DAILY_ACTION_INVALID")
    B.require(not download or (action == "run" and allow_cache_mutation),
              "AUTO_DAILY_DOUBLE_DOWNLOAD_AUTH_REQUIRED")
    B.require(not allow_cache_mutation or download,
              "AUTO_DAILY_UNPAIRED_CACHE_MUTATION")
    B.require(action != "run" or (download and allow_cache_mutation),
              "AUTO_DAILY_RUN_NOT_AUTHORIZED")
    B.require(type(max_batches) is int and 1 <= max_batches <= 262,
              "AUTO_DAILY_MAX_BATCHES_INVALID")
    selected = choose(work, clock=clock, minimum=minimum)
    if action == "plan" or selected["status"] == "NO_NEW_CLOSED_SESSION":
        return selected
    start, end = (date.fromisoformat(x) for x in selected["window"])
    if reader is None:
        from xtquant import xtdata as reader
    if selected["status"] == "NEW_CLOSED_WINDOW_CANDIDATE":
        # Read-only trading-session preflight BEFORE persisting a new date plan.
        # A holiday does not create a misleading empty-shard plan.
        try:
            sessions = B.read_calendar_before_download(reader, start, end)
        except ValueError as exc:
            if str(exc) == "BULK_QMT_CALENDAR_EMPTY":
                return {"format": FORMAT,
                        "status": "NO_QMT_TRADING_SESSION_NO_WRITE",
                        "window": [str(start), str(end)],
                        "qmt_history_download_called": False,
                        "market_files_written": False}
            raise
        B.require(bool(sessions), "AUTO_DAILY_UNPROVEN_CALENDAR")
        I.main_run(work, root, start, end, action="prepare",
                   clock=clock, minimum=minimum)
    result = I.main_run(work, root, start, end, action="resume",
                        max_batches=max_batches,
                        download=True, allow_cache_mutation=True,
                        clock=clock, reader=reader, minimum=minimum)
    B.require(result.get("market_files_written") is False,
              "AUTO_DAILY_MARKET_WRITE_UNEXPECTED")
    # Verify the checkpoint after bounded work. May be deliberately partial.
    status = I.main_run(work, root, start, end, action="status",
                        clock=clock, minimum=minimum)
    return {"format": FORMAT,
            "status": ("DAILY_PRIVATE_COMPLETE" if
                       status["next_unfinished_batch_index"] is None
                       else "DAILY_PRIVATE_PARTIAL_SAFE_CHECKPOINT"),
            "window": [str(start), str(end)],
            "new_history_download_batches":
                result.get("cache_download_batches", 0),
            "cache_only_recovered_batches":
                result.get("cache_only_recovery_batches", 0),
            "completed_batches_verified":
                status["completed_batches_verified"],
            "total_batches": status["total_batches"],
            "next_unfinished_batch_index":
                status["next_unfinished_batch_index"],
            "calibrated_stock_shards": status["calibrated_stock_shards"],
            "isolated_stock_shards": status["isolated_stock_shards"],
            "verified_calibrated_1min_stockdays":
                status["verified_calibrated_1min_stockdays"],
            "verified_independent_qmt_1d_stockdays":
                status["verified_independent_qmt_1d_stockdays"],
            "qmt_1d_gap_stockdays":
                status["qmt_1d_gap_stockdays_in_completed_batches"],
            "qmt_history_download_called":
                result.get("qmt_history_download_called", False),
            "market_files_written": False}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path("D:/stock"))
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--action", choices=("plan", "run"), default="plan")
    p.add_argument("--max-batches", type=int, default=262)
    p.add_argument("--download", action="store_true")
    p.add_argument("--allow-qmt-cache-mutation", action="store_true")
    args = p.parse_args(argv)
    try:
        result = run(args.work, args.root, action=args.action,
                     max_batches=args.max_batches,
                     download=args.download,
                     allow_cache_mutation=args.allow_qmt_cache_mutation)
        print("QMT_AUTO_DAILY=" + json.dumps(result, ensure_ascii=False,
                                             sort_keys=True))
        return 0
    except Exception as exc:
        print("QMT_AUTO_DAILY_REVIEW_REQUIRED=" +
              json.dumps({"reason": type(exc).__name__ + ": " +
                          str(exc)[:250],
                          "never_repeat_history_download_automatically": True,
                          "market_files_written": False},
                         ensure_ascii=False, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
