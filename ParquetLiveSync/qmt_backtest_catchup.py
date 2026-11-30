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
import re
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


def load_pinned_plan(work, start, end, expected_sha, *, minimum=4000):
    """Reuse immutable original sector snapshot rather than QMT's changing list.

    The persisted 2026-10/11 plan is the only permitted source for resume.
    This function is read-only; it rejects altered or noncanonical JSON.
    """
    B.require(isinstance(expected_sha, str)
              and re.fullmatch(r"[0-9a-f]{64}", expected_sha) is not None,
              "CATCHUP_PINNED_PLAN_SHA_REQUIRED")
    B.requested_window(start, end)
    root = B.check_work(work) / "coverage"
    B.require(not root.is_symlink(), "CATCHUP_COVERAGE_DIR_LINKED")
    file = root / f"catchup-{start:%Y%m%d}-{end:%Y%m%d}.json"
    B.require(file.is_file() and not file.is_symlink(),
              "CATCHUP_PINNED_PLAN_MISSING")
    body = file.read_bytes()
    B.require(hashlib.sha256(body).hexdigest() == expected_sha,
              "CATCHUP_PINNED_PLAN_FILE_SHA_CHANGED")
    plan = json.loads(body)
    B.require(body == B.canonical(plan)
              and plan.get("format") == FORMAT
              and plan.get("window") == [str(start), str(end)]
              and plan.get("sector_name") == SECTOR
              and plan.get("batch_size") == BATCH_SIZE
              and plan.get("bj_excluded_unproven_units") is True
              and plan.get("universe_is_current_snapshot_not_historical_full_membership") is True
              and plan.get("original_market_write_authorized") is False,
              "CATCHUP_PINNED_PLAN_IDENTITY_INVALID")
    codes = plan.get("stocks")
    B.require(isinstance(codes, list)
              and minimum <= len(codes) <= 8000
              and codes == sorted(set(codes))
              and all(B.normal_stock(code) == code and
                      code.endswith((".SH", ".SZ")) for code in codes),
              "CATCHUP_PINNED_STOCK_UNIVERSE_INVALID")
    batches = [codes[i:i + BATCH_SIZE]
               for i in range(0, len(codes), BATCH_SIZE)]
    B.require(plan.get("batches") == batches,
              "CATCHUP_PINNED_BATCH_SPLIT_CHANGED")
    return plan, expected_sha


def verify_recoverable_attempt(work, start, end, stocks):
    """Never create no-data receipts for a batch with no prior QMT download."""
    attempt_path = B.batch_attempt_path(work, start, end, stocks)
    B.require(attempt_path.is_file() and not attempt_path.is_symlink(),
              "CATCHUP_RECOVERY_REQUIRES_EXISTING_DOWNLOAD_ATTEMPT")
    attempt = O._load(attempt_path)
    B.require(attempt.get("format") == B.FORMAT
              and attempt.get("status") == "QMT_DOWNLOAD_ATTEMPT_NOT_SUCCESS_RECEIPT"
              and attempt.get("window") == [str(start), str(end)]
              and attempt.get("stocks") == stocks
              and attempt.get("periods") == ["1m", "1d"]
              and attempt.get("cache_mutation_authorized") is True
              and attempt.get("no_automatic_retry") is True
              and attempt.get("market_files_written") is False,
              "CATCHUP_RECOVERY_ATTEMPT_PROVENANCE_INVALID")
    return attempt_path


def verify_completed_batch(work, start, end, plan_sha, plan_file,
                           index, stocks, receipt_path):
    """Require real current SHA-backed stockday evidence before skipping batch."""
    receipt = O._load(receipt_path)
    B.require(receipt.get("format") == FORMAT
              and receipt.get("status") == "BATCH_PRIVATE_EVIDENCE_WRITTEN"
              and receipt.get("plan_sha256") == plan_sha
              and receipt.get("plan_file_sha256") == B.sha_file(plan_file)
              and receipt.get("index") == index
              and receipt.get("window") == [str(start), str(end)]
              and receipt.get("stocks") == stocks
              and receipt.get("market_files_written") is False,
              "CATCHUP_PREVIOUS_BATCH_RECEIPT_INVALID")
    coverage = V.audit(work, start, end, stocks)
    B.require(coverage["calendar_proven"], "CATCHUP_REUSED_BATCH_CALENDAR_MISSING")
    prior = receipt.get("stockday_coverage", {})
    fields = {
        "expected_if_continuously_listed":
            coverage["expected_stockdays_if_continuously_listed"],
        "native_1m_complete": coverage["native_1m_complete_stockdays"],
        "qmt_1d_observed": coverage["qmt_1d_observed_stockdays"],
        "calibrated_overlay_1min":
            coverage["calibrated_overlay_1min_stockdays"],
        "qmt_1d_gap_stockdays": coverage["qmt_1d_gap_stockdays"],
        "minute_gap_stockdays": coverage["native_1m_gap_stockdays"],
        "gap_examples": coverage["gap_examples"][:12],
    }
    B.require(all(prior.get(key) == val for key, val in fields.items()),
              "CATCHUP_REUSED_BATCH_COVERAGE_CHANGED")
    detail = receipt.get("calibrated_detail")
    B.require(isinstance(detail, list) and len(detail) == len(stocks)
              and {x.get("stock") for x in detail} == set(stocks)
              and sum(x.get("status") in
                  ("CALIBRATED_PRIVATE_SHARD", "REUSED_CALIBRATED")
                  for x in detail) == receipt.get("calibrated_1m_stocks"),
              "CATCHUP_REUSED_BATCH_DETAIL_CHANGED")
    return coverage


def explain_isolation(work, start, end, stock, old_reason):
    """Classify an isolated stock using authenticated raw local evidence.

    Historically an absent empty minute Parquet was reported as
    OVERLAY_RAW_SHA_INVALID. This can mean 0 accepted minutes, NOT corrupt
    physical bytes. Never rewrite historic receipts or fabricate market data.
    """
    raw = V._source(work, stock, start, end, "1m")
    day = V._source(work, stock, start, end, "1d")
    minute_days = len(raw["accepted"]) if raw is not None else 0
    day_days = len(day["accepted"]) if day is not None else 0
    if old_reason == "OVERLAY_RAW_SHA_INVALID" and raw is None:
        classification = "MISSING_NATIVE_1MIN_RECEIPT_REVIEW_REQUIRED"
    elif old_reason == "OVERLAY_RAW_SHA_INVALID" and minute_days == 0:
        classification = "NO_QUALIFIED_NATIVE_1MIN_STOCKDAYS"
    elif old_reason == "OVERLAY_RAW_SHA_INVALID" and minute_days > 0:
        classification = "RAW_REFERENCE_MISMATCH_REVIEW_REQUIRED"
    else:
        classification = "OTHER_ISOLATION_REASON_REVIEW_REQUIRED"
    return {"category": classification,
            "native_1m_accepted_days": minute_days,
            "qmt_independent_1d_observed_days": day_days,
            "native_1m_rejection_examples":
                dict(list(raw["rejected"].items())[:6]) if raw else {},
            "official_listing_or_suspension_not_proven": True}


def status_pinned(work, start, end, plan, sha):
    """Read-only SHA-checkpoint roll-up; no QMT connection or history download."""
    folder = B.check_work(work) / "coverage"
    B.require(not folder.is_symlink(), "CATCHUP_COVERAGE_DIR_LINKED")
    plan_file = folder / f"catchup-{start:%Y%m%d}-{end:%Y%m%d}.json"
    completed = 0
    complete_1m = 0
    independent_1d = 0
    calibrated_1m = 0
    day_holes = 0
    minute_holes = 0
    expected_stockdays_if_continuously_listed = 0
    calibrated_stock_shards = 0
    verified_stock_shards = 0
    isolated_stocks = []
    first_missing = None
    for i, stocks in enumerate(plan["batches"]):
        receipt_path = folder / f"batch-{sha[:16]}-{i:04d}.json"
        B.require(not receipt_path.is_symlink(), "CATCHUP_BATCH_RECEIPT_SYMLINK")
        if not receipt_path.exists():
            if first_missing is None:
                first_missing = i
            continue
        coverage = verify_completed_batch(
            work, start, end, sha, plan_file, i, stocks, receipt_path)
        completed += 1
        verified_stock_shards += len(stocks)
        complete_1m += coverage["native_1m_complete_stockdays"]
        independent_1d += coverage["qmt_1d_observed_stockdays"]
        calibrated_1m += coverage["calibrated_overlay_1min_stockdays"]
        day_holes += coverage["qmt_1d_gap_stockdays"]
        minute_holes += coverage["native_1m_gap_stockdays"]
        expected_stockdays_if_continuously_listed += (
            coverage["expected_stockdays_if_continuously_listed"])
        receipt = O._load(receipt_path)
        for detail in receipt["calibrated_detail"]:
            if detail["status"] in ("CALIBRATED_PRIVATE_SHARD",
                                    "REUSED_CALIBRATED"):
                calibrated_stock_shards += 1
            elif detail["status"] == "ISOLATED":
                original_reason = str(detail.get("reason", "NO_REASON"))[:180]
                isolated_stocks.append({
                    "batch_index": i, "stock": detail["stock"],
                    "reason": original_reason,
                    **explain_isolation(work, start, end, detail["stock"],
                                        original_reason),
                })
            else:
                B.require(False, "CATCHUP_PROGRESS_UNKNOWN_CALIBRATION_STATUS")
    B.require(calibrated_stock_shards + len(isolated_stocks)
              == verified_stock_shards,
              "CATCHUP_PROGRESS_STOCK_SHARD_COUNT_MISMATCH")
    next_has_attempt = False
    if first_missing is not None:
        next_stocks = plan["batches"][first_missing]
        attempt_path = B.batch_attempt_path(work, start, end, next_stocks)
        B.require(not attempt_path.is_symlink(),
                  "CATCHUP_NEXT_DOWNLOAD_ATTEMPT_LINKED")
        if attempt_path.exists():
            verify_recoverable_attempt(work, start, end, next_stocks)
            next_has_attempt = True
    return {
        "status": "CATCHUP_VERIFIED_PRIVATE_PROGRESS_READONLY",
        "plan_sha256": sha,
        "universe_stocks": len(plan["stocks"]),
        "total_batches": len(plan["batches"]),
        "completed_batches_verified": completed,
        "remaining_batches": len(plan["batches"]) - completed,
        "next_unfinished_batch_index": first_missing,
        "next_unfinished_batch_download_attempt_exists": next_has_attempt,
        "next_unfinished_safe_resume_mode": (
            None if first_missing is None else
            "CACHE_ONLY_RECOVERY" if next_has_attempt else
            "FIRST_HISTORY_DOWNLOAD_NOT_PREVIOUSLY_ATTEMPTED"),
        "verified_native_1m_stockdays": complete_1m,
        "verified_independent_qmt_1d_stockdays": independent_1d,
        "verified_calibrated_1min_stockdays": calibrated_1m,
        "expected_stockdays_if_continuously_listed":
            expected_stockdays_if_continuously_listed,
        "verified_stock_shards": verified_stock_shards,
        "calibrated_stock_shards": calibrated_stock_shards,
        "isolated_stock_shards": len(isolated_stocks),
        "isolated_stocks": isolated_stocks,
        "isolated_no_qualified_minute_stocks": sum(
            x["category"] == "NO_QUALIFIED_NATIVE_1MIN_STOCKDAYS"
            for x in isolated_stocks),
        "isolated_raw_reference_review_stocks": sum(
            x["category"] == "RAW_REFERENCE_MISMATCH_REVIEW_REQUIRED"
            for x in isolated_stocks),
        "calibrated_1min_gap_stockdays_in_completed_batches":
            expected_stockdays_if_continuously_listed - calibrated_1m,
        "qmt_1d_gap_stockdays_in_completed_batches": day_holes,
        "native_1m_gap_stockdays_in_completed_batches": minute_holes,
        "sector_snapshot_not_historical_complete": True,
        "qmt_history_download_called": False,
        "market_files_written": False,
    }


def run(root, work, start, end, *, action="plan", start_batch=0,
        max_batches=1, download=False, allow_cache_mutation=False,
        reader=None, minimum=4000, expected_plan_sha=None,
        use_pinned_plan=False, emit=print):
    B.require(action in ("plan", "status", "run", "recover", "resume"),
              "CATCHUP_ACTION_UNKNOWN")
    B.require(not download or (action in ("run", "resume")
                               and allow_cache_mutation),
              "CATCHUP_DOWNLOAD_EXPLICIT_TWO_FLAGS")
    B.require(not allow_cache_mutation or download,
              "CATCHUP_MUTATION_FLAG_UNPAIRED")
    B.require(action not in ("run", "resume") or
              (download and allow_cache_mutation),
              "CATCHUP_RUN_DOWNLOAD_NOT_AUTHORIZED")
    B.require(type(start_batch) is int and start_batch >= 0
              and type(max_batches) is int and 1 <= max_batches <= 500,
              "CATCHUP_BATCH_RANGE_INVALID")
    if use_pinned_plan:
        plan, sha = load_pinned_plan(work, start, end,
                                    expected_plan_sha, minimum=minimum)
    else:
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
    if action == "status":
        B.require(use_pinned_plan, "CATCHUP_STATUS_REQUIRES_PINNED_PLAN")
        return status_pinned(work, start, end, plan, sha)
    B.require(start_batch < len(plan["batches"]), "CATCHUP_BATCH_INDEX_TOO_LARGE")
    if reader is None:
        from xtquant import xtdata as reader
    plan_file = (_save_plan(work, plan, sha) if not use_pinned_plan
                 else B.check_work(work) / "coverage"
                 / f"catchup-{start:%Y%m%d}-{end:%Y%m%d}.json")
    verified_calibration = O.load_cal(root, work)
    completed, already, isolated = [], 0, 0
    cache_download_batches, cache_recovery_batches = 0, 0
    folder = _folder(work)
    for index in range(start_batch,
                       min(start_batch + max_batches, len(plan["batches"]))):
        stocks = plan["batches"][index]
        output = folder / f"batch-{sha[:16]}-{index:04d}.json"
        B.require(not output.is_symlink(), "CATCHUP_BATCH_RECEIPT_SYMLINK")
        if output.exists():
            coverage = verify_completed_batch(
                work, start, end, sha, plan_file, index, stocks, output)
            already += 1
            emit("QMT_BACKTEST_CATCHUP_BATCH_REUSED=" + json.dumps({
                "index": index, "verified_native_1m_stockdays":
                    coverage["native_1m_complete_stockdays"],
                "verified_calibrated_1m_stockdays":
                    coverage["calibrated_overlay_1min_stockdays"],
                "verified_qmt_1d_stockdays":
                    coverage["qmt_1d_observed_stockdays"],
                "no_redownload": True,
            }, sort_keys=True))
            continue
        # 'resume' is the safe operator workflow after an SDK interruption:
        # if a prior exclusive attempt exists, CACHE-ONLY recovery is used;
        # if none exists, it is safe to initiate the first QMT download.
        # 'run' remains fail-closed on any prior uncommitted attempt.
        attempt_file = B.batch_attempt_path(work, start, end, stocks)
        B.require(not attempt_file.is_symlink(),
                  "CATCHUP_DOWNLOAD_ATTEMPT_SYMLINK")
        attempted = attempt_file.exists()
        if attempted:
            B.require(attempt_file.is_file(),
                      "CATCHUP_DOWNLOAD_ATTEMPT_UNSAFE")
            if action == "run":
                B.require(False, "CATCHUP_PREVIOUS_DOWNLOAD_ATTEMPT_USE_RESUME")
            verify_recoverable_attempt(work, start, end, stocks)
        elif action == "recover":
            B.require(False, "CATCHUP_RECOVERY_REQUIRES_EXISTING_DOWNLOAD_ATTEMPT")
        download_this_batch = action != "recover" and not attempted
        stage_action = "stage" if download_this_batch else "stage-cache"
        emit("QMT_BACKTEST_CATCHUP_BATCH_START=" + json.dumps({
            "index": index, "batch_size": len(stocks),
            "action": action, "stage_action": stage_action,
            "prior_download_attempt": attempted,
            "cache_download_allowed": download_this_batch,
        }, sort_keys=True))
        try:
            staged = B.run(root, work, start, end, stocks,
                           action=stage_action,
                           download=download_this_batch,
                           allow_cache_mutation=download_this_batch,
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
                "cache_history_download_called": download_this_batch,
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
            cache_download_batches += int(download_this_batch)
            cache_recovery_batches += int(not download_this_batch)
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
                "qmt_cache_may_have_been_modified":
                    attempt_file.is_file(),
                "download_attempt_exists_after_failure":
                    attempt_file.is_file(),
                "do_not_auto_redownload": True,
                "safe_recovery_action": "resume",
                "market_files_written": False,
            }, sort_keys=True))
            raise
    return {"status": "PRIVATE_CATCHUP_BATCHES_PROCESSED",
            "plan_sha256": sha, "completed_batch_indices": completed,
            "already_committed_batches_skipped": already,
            "isolated_calibrated_stocks": isolated,
            "cache_download_batches": cache_download_batches,
            "cache_only_recovery_batches": cache_recovery_batches,
            "qmt_history_download_called": cache_download_batches > 0,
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
    ap.add_argument("--action", choices=("plan", "status", "run", "recover", "resume"), default="plan")
    ap.add_argument("--start-batch", type=int, default=0)
    ap.add_argument("--max-batches", type=int, default=1)
    ap.add_argument("--expected-plan-sha256")
    ap.add_argument("--use-pinned-plan", action="store_true")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--allow-qmt-cache-mutation", action="store_true")
    args = ap.parse_args(argv)
    try:
        result = run(args.root, args.work, args.start, args.end,
                     action=args.action, start_batch=args.start_batch,
                     max_batches=args.max_batches,
                     expected_plan_sha=args.expected_plan_sha256,
                     use_pinned_plan=args.use_pinned_plan,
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
