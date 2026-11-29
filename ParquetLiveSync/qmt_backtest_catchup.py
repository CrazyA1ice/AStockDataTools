#!/usr/bin/env python3
"""Deterministic QMT SH/SZ A-share bulk backtest catch-up (private only).

Plan is read-only, uses QMT's currently cached 沪深A股 constituent snapshot.
An explicit run downloads bounded 1m/1d batches to QMT-owned cache and
private receipts, then builds calibrated 1m overlay shards. No purchased
Parquet/H5 writes. Recover reads cache only; no auto-redownload on errors.

The sector snapshot is NOT historical delisted/IPO-complete coverage.
"""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path

import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O
import qmt_backtest_stockday_coverage as V

FORMAT = "qmt_backtest_current_universe_catchup_v1"
SECTOR = "沪深A股"
BATCH_SIZE = 20


def current_universe(reader, *, minimum=4000):
    B.require(hasattr(reader, "get_stock_list_in_sector"),
              "CATCHUP_QMT_SECTOR_API_MISSING")
    raw = reader.get_stock_list_in_sector(SECTOR)
    B.require(isinstance(raw, (list, tuple, set)) and len(raw) >= minimum,
              "CATCHUP_QMT_SECTOR_EMPTY_OR_STALE")
    collected = []
    for value in raw:
        try:
            code = B.normal_stock(value)
        except ValueError:
            continue
        if code.endswith((".SH", ".SZ")):
            collected.append(code)
    result = sorted(set(collected))
    B.require(len(result) >= minimum and len(result) <= 8000,
              "CATCHUP_QMT_SECTOR_COVERAGE_NOT_PROVEN")
    return result


def make_plan(start, end, reader, *, minimum=4000):
    B.requested_window(start, end)
    codes = current_universe(reader, minimum=minimum)
    batches = [codes[i:i + BATCH_SIZE]
               for i in range(0, len(codes), BATCH_SIZE)]
    identity = {"format": FORMAT, "window": [str(start), str(end)],
                "sector_name": SECTOR,
                "universe_is_current_snapshot_not_historical_full_membership": True,
                "bj_excluded_unproven_units": True,
                "batch_size": BATCH_SIZE, "stocks": codes,
                "batches": batches,
                "original_market_write_authorized": False}
    return identity, hashlib.sha256(B.canonical(identity)).hexdigest()


def _summary(plan, sha, action):
    return {"format": FORMAT, "status": "READONLY_CURRENT_SECTOR_BATCH_PLAN",
            "action": action, "window": plan["window"],
            "stocks": len(plan["stocks"]), "batches": len(plan["batches"]),
            "plan_sha256": sha, "first_batch": plan["batches"][0],
            "last_batch": plan["batches"][-1],
            "sector_snapshot_not_historical_full_universe": True,
            "qmt_history_download_called": False,
            "market_files_written": False}


def _folder(work):
    root = B.check_work(work) / "coverage"
    B.require(not root.is_symlink(), "CATCHUP_COVERAGE_DIR_LINKED")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _save_plan(work, plan, sha):
    root = _folder(work)
    first, last = (x.replace("-", "") for x in plan["window"])
    path = root / f"catchup-{first}-{last}.json"
    body = B.canonical(plan)
    if path.exists():
        B.require(path.is_file() and not path.is_symlink()
                  and path.read_bytes() == body,
                  "CATCHUP_PINNED_UNIVERSE_CHANGED_NO_OVERWRITE")
    else:
        B._write_once(path, body)
    B.require(B.sha_file(path) == sha, "CATCHUP_PLAN_SHA_CHANGED")
    return path


def run(root, work, start, end, *, action="plan", start_batch=0,
        max_batches=1, download=False, allow_cache_mutation=False,
        reader=None, minimum=4000, expected_plan_sha=None, emit=print):
    B.require(action in ("plan", "run", "recover"), "CATCHUP_ACTION_UNKNOWN")
    B.require(not download or (action == "run" and allow_cache_mutation),
              "CATCHUP_DOWNLOAD_EXPLICIT_TWO_FLAGS")
    B.require(not allow_cache_mutation or download,
              "CATCHUP_MUTATION_FLAG_UNPAIRED")
    B.require(action != "run" or (download and allow_cache_mutation),
              "CATCHUP_RUN_DOWNLOAD_NOT_AUTHORIZED")
    B.require(type(start_batch) is int and start_batch >= 0
              and type(max_batches) is int and 1 <= max_batches <= 500,
              "CATCHUP_BATCH_RANGE_INVALID")
    if reader is None:
        from xtquant import xtdata as reader
    plan, sha = make_plan(start, end, reader, minimum=minimum)
    B.require(expected_plan_sha is None or expected_plan_sha == sha,
              "CATCHUP_PINNED_SECTOR_PLAN_SHA_CHANGED")
    overview = _summary(plan, sha, action)
    emit("QMT_BACKTEST_CATCHUP_PLAN=" + json.dumps(overview, sort_keys=True,
                                                  ensure_ascii=False))
    if action == "plan":
        return overview
    B.require(start_batch < len(plan["batches"]), "CATCHUP_BATCH_INDEX_TOO_LARGE")
    plan_file = _save_plan(work, plan, sha)
    verified_calibration = O.load_cal(root, work)
    completed, already, isolated = [], 0, 0
    folder = _folder(work)
    for index in range(start_batch,
                       min(start_batch + max_batches, len(plan["batches"]))):
        stocks = plan["batches"][index]
        output = folder / f"batch-{sha[:16]}-{index:04d}.json"
        if output.exists():
            receipt = O._load(output)
            B.require(receipt.get("format") == FORMAT
                      and receipt.get("plan_sha256") == sha
                      and receipt.get("index") == index
                      and receipt.get("stocks") == stocks
                      and receipt.get("market_files_written") is False,
                      "CATCHUP_PREVIOUS_BATCH_RECEIPT_INVALID")
            already += 1
            emit("QMT_BACKTEST_CATCHUP_BATCH_REUSED=" + str(index))
            continue
        emit("QMT_BACKTEST_CATCHUP_BATCH_START=" + json.dumps({
            "index": index, "batch_size": len(stocks),
            "action": action, "cache_download_allowed": bool(download),
        }, sort_keys=True))
        try:
            staged = B.run(root, work, start, end, stocks,
                           action="stage" if action == "run" else "stage-cache",
                           download=download, allow_cache_mutation=allow_cache_mutation,
                           xtdata=reader, emit=emit)
            overlay = O.build(root, work, start, end, stocks,
                              calibrated_context=verified_calibration)
            count = sum(x["status"] in
                        ("CALIBRATED_PRIVATE_SHARD", "REUSED_CALIBRATED")
                        for x in overlay["results"])
            bad = sum(x["status"] == "ISOLATED"
                      for x in overlay["results"])
            # A broken 1m endpoint must not silently churn through
            # hundreds of remaining batches just because 1d worked.
            B.require(count > 0, "CATCHUP_ZERO_CALIBRATED_1MIN_STOP_NO_RETRY")
            coverage = V.audit(work, start, end, stocks)
            B.require(coverage["calendar_proven"],
                      "CATCHUP_EXCHANGE_CALENDAR_UNPROVEN")
            batch_report = {
                "format": FORMAT, "status": "BATCH_PRIVATE_EVIDENCE_WRITTEN",
                "index": index, "stocks": stocks, "plan_sha256": sha,
                "plan_file_sha256": B.sha_file(plan_file),
                "window": [str(start), str(end)],
                "cache_history_download_called": bool(download),
                "native_shards_accepted": staged["accepted_shards"],
                "native_shards_empty": staged["empty_shards"],
                "native_shards_review": staged["review_shards"],
                "calibrated_1m_stocks": count,
                "calibrated_1m_isolated": bad,
                "calibrated_detail": overlay["results"],
                "stockday_coverage": {
                    "expected_if_continuously_listed":
                        coverage["expected_stockdays_if_continuously_listed"],
                    "native_1m_complete":
                        coverage["native_1m_complete_stockdays"],
                    "qmt_1d_observed":
                        coverage["qmt_1d_observed_stockdays"],
                    "calibrated_overlay_1min":
                        coverage["calibrated_overlay_1min_stockdays"],
                    "qmt_1d_gap_stockdays": coverage["qmt_1d_gap_stockdays"],
                    "minute_gap_stockdays": coverage["native_1m_gap_stockdays"],
                    "gap_examples": coverage["gap_examples"][:12],
                },
                "market_files_written": False,
            }
            B._write_once(output, B.canonical(batch_report))
            completed.append(index)
            isolated += bad
            emit("QMT_BACKTEST_CATCHUP_BATCH_COMPLETE=" + json.dumps({
                "index": index, "calibrated_1m_stocks": count,
                "isolated": bad,
                "native_1m_complete_stockdays":
                    coverage["native_1m_complete_stockdays"],
                "qmt_1d_observed_stockdays":
                    coverage["qmt_1d_observed_stockdays"],
                "qmt_1d_gap_stockdays": coverage["qmt_1d_gap_stockdays"],
                "report_file": str(output),
                "market_files_written": False,
            }, sort_keys=True))
        except Exception as exc:
            emit("QMT_BACKTEST_CATCHUP_STOP_REVIEW_REQUIRED=" + json.dumps({
                "index": index, "reason": type(exc).__name__ + ": " + str(exc)[:180],
                "qmt_cache_may_have_been_modified": action == "run",
                "do_not_auto_redownload": True,
                "recovery_action": "recover",
                "market_files_written": False,
            }, sort_keys=True))
            raise
    return {"status": "PRIVATE_CATCHUP_BATCHES_PROCESSED",
            "plan_sha256": sha, "completed_batch_indices": completed,
            "already_committed_batches_skipped": already,
            "isolated_calibrated_stocks": isolated,
            "qmt_history_download_called": bool(download),
            "market_files_written": False,
            "sector_is_current_snapshot_not_historical_universe": True}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path("D:/stock"))
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--start", type=date.fromisoformat,
                    default=date(2026, 10, 14))
    ap.add_argument("--end", type=date.fromisoformat,
                    default=date(2026, 11, 27))
    ap.add_argument("--action", choices=("plan", "run", "recover"), default="plan")
    ap.add_argument("--start-batch", type=int, default=0)
    ap.add_argument("--max-batches", type=int, default=1)
    ap.add_argument("--expected-plan-sha256")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--allow-qmt-cache-mutation", action="store_true")
    args = ap.parse_args(argv)
    try:
        result = run(args.root, args.work, args.start, args.end,
                     action=args.action, start_batch=args.start_batch,
                     max_batches=args.max_batches,
                     expected_plan_sha=args.expected_plan_sha256,
                     download=args.download,
                     allow_cache_mutation=args.allow_qmt_cache_mutation)
        print("QMT_BACKTEST_CATCHUP_COMPLETE=" +
              json.dumps(result, sort_keys=True, ensure_ascii=False))
        return 0
    except Exception as exc:
        print("QMT_BACKTEST_CATCHUP_REVIEW_REQUIRED=" + json.dumps({
            "reason": type(exc).__name__ + ": " + str(exc)[:180],
            "qmt_cache_may_have_been_modified": bool(args.download),
            "do_not_auto_redownload": True,
            "market_files_written": False,
        }, ensure_ascii=False, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
