#!/usr/bin/env python3
"""Plan (never apply) migration from a SHA-pinned 240 month to paid 241.

Only existing commit ledgers, physical file hashes and previously accepted
private QMT 241 source receipts are read. The plan does not stage, rewrite,
append or fetch any 1minute market data, nor change the Windows scheduler.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re

import pyarrow.parquet as pq

import local_layout as L
import market_month_storage as S
import qmt_1m_private_month_bridge as B

FORMAT = "astock_paid_241_legacy_month_migration_readonly_plan_v1"
DIAGNOSTIC_FORMAT = "astock_paid_241_migration_readonly_failure_diagnostic_v1"
# Only our own stable identifiers may leave this private-data inspection.
# Never echo original exception strings: upstream code embeds local paths,
# symbols or market values in some exceptions.
SAFE_FAILURE_CODES = frozenset({
    "MIGRATION_ONLY_NOVEMBER_PILOT_SUPPORTED",
    "MIGRATION_CANONICAL_LEDGER_WORKSPACE_REQUIRED",
    "MIGRATION_PRIOR_PHYSICAL_LEDGER_MISSING",
    "MIGRATION_SOURCE_ALREADY_PAID_241",
    "MIGRATION_PRIOR_PHYSICAL_240_SHA_CHANGED",
    "MIGRATION_QMT_NATIVE_241_SOURCE_SHA_CHANGED",
    "MIGRATION_QMT_241_ORIGINAL_ROW_COUNT_DRIFT",
    "MIGRATION_QMT_SOURCE_RECEIPT_COVERAGE_DRIFT",
    "MIGRATION_OLD_MONTH_DAY_SET_INVALID",
    "MIGRATION_QMT_241_SOURCE_ENTRIES_INVALID",
    "MIGRATION_LEGACY_DAILY_LEDGER_ID_INVALID",
    "MIGRATION_LEGACY_DAILY_STAGE_LINKED",
    "MIGRATION_LEGACY_DAILY_STAGE_RECEIPT_SHA_MISMATCH",
    "MIGRATION_LEGACY_DAILY_STAGE_ROW_COUNT_INVALID",
    "MIGRATION_LEGACY_DAILY_STAGE_FOOTER_INVALID",
})
STAGES = frozenset({
    "INPUT", "CANONICAL_LEDGER", "PRIOR_MONTH_SHA",
    "PINNED_QMT_MONTH_SHA", "QMT_SEALED_RECEIPTS", "SOURCE_COVERAGE",
    "LEGACY_DAILY_STAGES",
})


def _mark_stage(trace, stage):
    if trace is not None:
        if stage not in STAGES:
            raise ValueError("MIGRATION_INTERNAL_STAGE_INVALID")
        trace["stage"] = stage


def _safe_failure_code(exc, stage):
    code = str(exc)
    if type(exc) is ValueError and code in SAFE_FAILURE_CODES:
        return code
    if stage not in STAGES:
        stage = "INPUT"
    return "MIGRATION_" + stage + "_READONLY_VALIDATION_FAILED"
# Historical SHA-pinned private QMT full 241 source. It covers 11/02..11/12
# only, NOT every later production trading day in a mutable Nov 240 file.
PINNED_QMT_NOV_PRIVATE_SHA = (
    "d942d8036841fe6053ec49fbdf66d2229bcd07303b5a2de7f08aa5a0c509abc0"
)


def summarize(old_days, source_entries, month):
    """Pure set-level comparison; stock quantities are never invented."""
    original = set(old_days)
    if not original or any(not isinstance(x, str) or
                           not x.startswith(month) for x in original):
        raise ValueError("MIGRATION_OLD_MONTH_DAY_SET_INVALID")
    accepted = Counter()
    for entry in source_entries:
        if (not isinstance(entry, dict) or
                not isinstance(entry.get("code"), str) or
                not isinstance(entry.get("days"), list)):
            raise ValueError("MIGRATION_QMT_241_SOURCE_ENTRIES_INVALID")
        for day in entry["days"]:
            if day.startswith(month):
                accepted[day] += 1
    covered = original & set(accepted)
    missing = original - set(accepted)
    outside = set(accepted) - original
    date_inventory = [{
        "day": day,
        "pinned_qmt_241_source_stock_days": accepted.get(day, 0),
        "source_status": (
            "PINNED_QMT_241_DATE_PRESENT_STOCK_UNIVERSE_NOT_CERTIFIED"
            if accepted.get(day, 0)
            else "NO_PINNED_QMT_241_FOR_DATE"),
    } for day in sorted(original)]
    return {
        "old_physical_month_trading_days": len(original),
        "source_241_verified_trading_days": len(accepted),
        "source_241_verified_stock_days": sum(accepted.values()),
        "old_days_with_any_pinned_qmt_241_source": len(covered),
        "old_days_without_pinned_qmt_241_source": len(missing),
        "old_days_without_pinned_qmt_241_source_dates": sorted(missing),
        "old_day_pinned_241_source_inventory": date_inventory,
        "source_days_outside_current_old_ledger": len(outside),
        # Having some QMT rows on a date is NOT all-stock coverage.
        "source_complete_for_all_old_stock_days_certified": False,
        "old_month_full_241_replacement_authorized": False,
    }


LEGACY_DAILY_FORMAT = "one_command_qmt_market_update_v1"
DAILY_ID = re.compile(r"DAILY:(20[0-9]{2}-[0-9]{2}-[0-9]{2}):([0-9a-f]{64})")


def inspect_existing_daily_stages(workspace, month, missing_days, sources):
    """Inspect only old ledger-declared daily files, never QMT native data.

    A SHA-valid legacy daily 240 file DOES NOT prove separate 09:30.
    No recursive discovery, no downloads, no candidate creation, no repair.
    """
    workspace = Path(workspace)
    daily_root = workspace / "daily"
    if daily_root.is_symlink():
        raise ValueError("MIGRATION_LEGACY_DAILY_STAGE_LINKED")
    approved = {}
    if not isinstance(sources, list):
        raise ValueError("MIGRATION_LEGACY_DAILY_LEDGER_ID_INVALID")
    for item in sources:
        if not isinstance(item, str):
            raise ValueError("MIGRATION_LEGACY_DAILY_LEDGER_ID_INVALID")
        if not item.startswith("DAILY:"):
            continue
        m = DAILY_ID.fullmatch(item)
        if m is None or m.group(1)[:7] != month:
            raise ValueError("MIGRATION_LEGACY_DAILY_LEDGER_ID_INVALID")
        try:
            date.fromisoformat(m.group(1))
        except ValueError as exc:
            raise ValueError("MIGRATION_LEGACY_DAILY_LEDGER_ID_INVALID") from exc
        if m.group(1) in approved:
            raise ValueError("MIGRATION_LEGACY_DAILY_LEDGER_ID_INVALID")
        approved[m.group(1)] = m.group(2)
    report = []
    for day in sorted(missing_days):
        claim = approved.get(day)
        if claim is None:
            report.append({"day": day,
                           "status": "NO_LEDGER_DAILY_SOURCE_241_NOT_CERTIFIED"})
            continue
        receipt = daily_root / (day + ".json")
        physical = daily_root / (day + ".parquet")
        if receipt.is_symlink() or physical.is_symlink():
            raise ValueError("MIGRATION_LEGACY_DAILY_STAGE_LINKED")
        if not receipt.is_file() or not physical.is_file():
            report.append({"day": day,
                           "status": "LEGACY_LEDGER_PRESENT_DAILY_STAGE_MISSING"})
            continue
        meta = S._json(receipt)
        if (meta.get("date") != day or meta.get("format") != LEGACY_DAILY_FORMAT
                or meta.get("sha256") != claim
                or L.hash_file(physical) != claim):
            raise ValueError("MIGRATION_LEGACY_DAILY_STAGE_RECEIPT_SHA_MISMATCH")
        n = meta.get("stock_days_accepted")
        rows = meta.get("rows")
        if type(n) is not int or type(rows) is not int or n <= 0 or rows <= 0:
            raise ValueError("MIGRATION_LEGACY_DAILY_STAGE_ROW_COUNT_INVALID")
        contract = meta.get("minute_grid_contract")
        if contract == S.PAID_241_CONTRACT and rows == n * 241:
            status = "NEW_241_DAILY_STAGE_SHA_VERIFIED_GRID_NOT_CERTIFIED"
        elif contract is None and rows == n * 240:
            status = "LEGACY_240_DAILY_STAGE_SHA_VERIFIED_NO_0930_PROOF"
        else:
            raise ValueError("MIGRATION_LEGACY_DAILY_STAGE_ROW_COUNT_INVALID")
        reader = pq.ParquetFile(physical)
        try:
            if reader.schema_arrow != S.SCHEMA or reader.metadata.num_rows != rows:
                raise ValueError("MIGRATION_LEGACY_DAILY_STAGE_FOOTER_INVALID")
        finally:
            reader.close()
        report.append({"day": day, "status": status,
                       "receipt_stock_days_accepted": n,
                       "physical_rows": rows,
                       "separate_0930_certified": False})
    return {
        "daily_stage_audit_scope": "ONLY_LEDGER_DECLARED_MISSING_241_DATES",
        "daily_stage_audit_performed": True,
        "daily_stage_dates": report,
        "daily_stage_241_certified_stock_days": 0,
        "daily_stage_market_modified": False,
        "daily_stage_qmt_download_called": False,
        "full_241_migration_authorized": False,
    }


def inspect(root, stage, month, *, workspace=None, trace=None,
            audit_legacy_daily=False):
    _mark_stage(trace, "INPUT")
    if month != "2026-11":
        raise ValueError("MIGRATION_ONLY_NOVEMBER_PILOT_SUPPORTED")
    if workspace is None or not Path(workspace).is_dir():
        raise ValueError("MIGRATION_CANONICAL_LEDGER_WORKSPACE_REQUIRED")
    _mark_stage(trace, "CANONICAL_LEDGER")
    old_state = S.state_for(root, workspace=workspace)
    old = old_state["periods"]["1min"].get(month)
    if (not isinstance(old, dict) or
            not isinstance(old.get("sha256"), str) or
            not isinstance(old.get("days"), list)):
        raise ValueError("MIGRATION_PRIOR_PHYSICAL_LEDGER_MISSING")
    if old.get("minute_grid_contract") == S.PAID_241_CONTRACT:
        raise ValueError("MIGRATION_SOURCE_ALREADY_PAID_241")
    _mark_stage(trace, "PRIOR_MONTH_SHA")
    target = S.target_path(root, month)
    if not target.is_file() or target.is_symlink() or L.hash_file(target) != old["sha256"]:
        raise ValueError("MIGRATION_PRIOR_PHYSICAL_240_SHA_CHANGED")
    _mark_stage(trace, "PINNED_QMT_MONTH_SHA")
    candidate = Path(stage) / B.TARGET / (month + ".parquet")
    if (not candidate.is_file() or candidate.is_symlink()
            or L.hash_file(candidate) != PINNED_QMT_NOV_PRIVATE_SHA):
        raise ValueError("MIGRATION_QMT_NATIVE_241_SOURCE_SHA_CHANGED")
    _mark_stage(trace, "QMT_SEALED_RECEIPTS")
    plan = B.resolve(root, stage, progress=lambda _: None)
    accepted_meta = plan["months"][month]
    if (accepted_meta["stock_days_accepted"] * 241 !=
            accepted_meta["minute_rows_expected_from_accepted"]):
        raise ValueError("MIGRATION_QMT_241_ORIGINAL_ROW_COUNT_DRIFT")
    _mark_stage(trace, "SOURCE_COVERAGE")
    summary = summarize(old["days"], plan["entries"], month)
    if summary["source_241_verified_stock_days"] != accepted_meta["stock_days_accepted"]:
        raise ValueError("MIGRATION_QMT_SOURCE_RECEIPT_COVERAGE_DRIFT")
    daily_audit = {"daily_stage_audit_performed": False}
    if audit_legacy_daily:
        _mark_stage(trace, "LEGACY_DAILY_STAGES")
        daily_audit = inspect_existing_daily_stages(
            workspace, month,
            summary["old_days_without_pinned_qmt_241_source_dates"],
            old.get("sources"))
    return {
        "format": FORMAT,
        "month": month,
        "legacy_240_month_receipt_sha256": old["sha256"],
        "verified_native_241_private_source_sha256": PINNED_QMT_NOV_PRIVATE_SHA,
        "source_identity_sha256": plan["identity_sha256"],
        **summary,
        **daily_audit,
        "raw_241_source_has_distinct_0930": True,
        "existing_purchased_parquet_modified": False,
        "existing_240_incremental_month_modified": False,
        "private_qmt_source_modified": False,
        "market_files_written": False,
        "qmt_download_called": False,
        "stock_level_source_comparison_done": False,
        "production_month_replacement_performed": False,
        "status": "MIGRATION_PLAN_ONLY_241_SOURCE_INCOMPLETE_OR_UNPROVEN",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--month", choices=("2026-11",), default="2026-11")
    parser.add_argument("--audit-legacy-daily-stages", action="store_true",
                        help="SHA+footer check only ledger-declared daily 240/241 candidates; never certify auction")
    args = parser.parse_args(argv)
    trace = {"stage": "INPUT"}
    try:
        print(json.dumps(inspect(args.root, args.stage, args.month,
                                 workspace=args.workspace, trace=trace,
                                 audit_legacy_daily=args.audit_legacy_daily_stages),
                         ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        # Public classification only. Never print str(exc), a traceback,
        # private paths, symbols, market prices, or receipt payloads.
        print(json.dumps({
            "format": DIAGNOSTIC_FORMAT,
            "status": "PAID_241_LEGACY_MIGRATION_PLAN_READONLY_REVIEW_REQUIRED",
            "failed_stage": trace["stage"],
            "failure_code": _safe_failure_code(exc, trace["stage"]),
            "production_240_month_modified": False,
            "purchased_original_modified": False,
            "qmt_private_source_modified": False,
            "market_files_written": False,
            "migration_apply_performed": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
