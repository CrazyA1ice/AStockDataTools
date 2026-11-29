#!/usr/bin/env python3
"""Ledger-SHA pinned next 1..3 Nov13 169-suffix stock QMT API repair pilot.

A dry-run is the default. Download requires BOTH explicit flags. The only
mutable QMT client files are the terminal's own DAT cache; source preimages
and complete candidates are quarantined in an independent private workspace.

No production Parquet/H5, prior 240 receipts, or purchased 241 write paths.
No interpolation of 09:30, no original DAT restoration. This is a small
controlled PILOT, not an unbounded 5,206-stock history download.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path

import local_layout as L
import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N
import qmt_paid241_nov13_api_refetch_guarded as F
import reconcile_paid241_native_dat_legacy_stockdays_readonly as R


FORMAT = "qmt_paid241_nov13_ledger_approved_three_stock_api_pilot_v1"
DAY = "2026-11-13"
MONTH_SHA = "606a5773f5d2298b1928016d6d599953c4ed6ce9a191feb5586453bcc5bba83d"
MAX_CODES = 3
EXPECTED_PARTIAL_BARS = 169
EXPECTED_MISSING = 72
EXPECTED_FIRST = "10:42"


def require(condition, code):
    if not condition:
        raise ValueError(code)


def legacy_allowlist(root, workspace):
    """Source IDs and exact daily keys must match the frozen OLD month ledger."""
    old, ids, target = R._load_ledger(root, workspace)
    require(old["sha256"] == MONTH_SHA,
            "LEDGER_BATCH_ORIGINAL_MONTH_SHA_UNEXPECTED")
    stocks, rows = R._stock_keys(DAY, workspace, ids[DAY])
    require(len(stocks) == 5215 and rows == 5215 * 240,
            "LEDGER_BATCH_ORIGINAL_5215_SET_CHANGED")
    legacy_codes = tuple(sorted(s[2:] + "." + s[:2] for s in stocks))
    require(len(set(legacy_codes)) == 5215,
            "LEDGER_BATCH_ORIGINAL_STOCKS_NOT_UNIQUE")
    R.verify_legacy_snapshot_unchanged(root, workspace, MONTH_SHA)
    return legacy_codes


def _source_full_or_suffix(root, code, sdk):
    path = F.source_path(root, code)
    before = N.fingerprint(path)
    grid, rows = F._explicit_local_clock(root, code, sdk)
    require(N.fingerprint(path) == before,
            "LEDGER_BATCH_DAT_CHANGED_DURING_PREFLIGHT")
    exact = grid["grid_status"] == "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED"
    suffix = (grid["grid_status"] ==
              "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED"
              and grid["bars"] == EXPECTED_PARTIAL_BARS
              and grid["first_minute_label"] == EXPECTED_FIRST
              and grid["last_minute_label"] == "15:00"
              and grid["missing_official_grid_bars"] == EXPECTED_MISSING
              and grid["observed_grid_is_strict_suffix"]
              and grid["offgrid_bars"] == 0)
    require(exact or suffix, "LEDGER_BATCH_UNEXPECTED_NATIVE_GRID")
    return path, before, grid, exact


def _has_prior_preimage(work, code):
    folder = Path(work) / code.replace(".", "_")
    F._no_symlink_parents(folder)
    if not folder.exists():
        return False
    require(folder.is_dir(), "LEDGER_BATCH_PREIMAGE_FOLDER_INVALID")
    return any(folder.iterdir())


def plan(root, workspace, datadir, work, *, max_codes=3, sdk=None):
    """Select next deterministic verified 169 suffixes; no SDK download."""
    require(type(max_codes) is int and 1 <= max_codes <= MAX_CODES,
            "LEDGER_BATCH_LIMIT_INVALID")
    original = legacy_allowlist(root, workspace)
    F.validate(datadir, work, (A.ANCHORS[0],), False, False)
    if sdk is None:
        try:
            from xtquant import xtdata
            sdk = xtdata
        except Exception as exc:
            raise ValueError("LEDGER_BATCH_QMT_SDK_UNAVAILABLE") from exc
    allowed = tuple(sorted(set(original) | set(F.ALLOWED)))
    chosen = []
    already_complete = 0
    checked = 0
    # The 9 proven-recovered exceptional stocks are deliberately excluded.
    # Later invocations skip any successful previous pilot because its DAT
    # should already carry a complete physical 241 grid.
    for code in original:
        if code in F.ALLOWED:
            continue
        source, before, grid, exact = _source_full_or_suffix(datadir, code, sdk)
        checked += 1
        if exact:
            already_complete += 1
            continue
        require(not _has_prior_preimage(work, code),
                "LEDGER_BATCH_INCOMPLETE_STOCK_HAS_PRIOR_BACKUP")
        chosen.append({"stock": code, "source_sha256": before["sha256"],
                       "observed_169_suffix": True,
                       "missing_official_bars": EXPECTED_MISSING})
        if len(chosen) == max_codes:
            break
    require(len(chosen) == max_codes, "LEDGER_BATCH_ELIGIBLE_STOCKS_INSUFFICIENT")
    R.verify_legacy_snapshot_unchanged(root, workspace, MONTH_SHA)
    return {
        "format": FORMAT, "date": DAY, "status": "LEDGER_PINNED_SDK_PARTIAL_PLAN",
        "frozen_old_month_sha256": MONTH_SHA,
        "legacy_240_accepted_stockdays": len(original),
        "selected_stock_count": len(chosen), "selected": chosen,
        "ledger_codes_checked_until_batch": checked,
        "already_exact_241_skipped": already_complete,
        "allowlist": allowed, "sdk": sdk,
    }


def run(root, workspace, datadir, work, *, max_codes=3, download=False,
        allow_cache_mutation=False, sdk=None, emit=print):
    """Bounded source-only attempt. Called only after SHA and suffix preflight."""
    require(type(download) is bool and type(allow_cache_mutation) is bool,
            "LEDGER_BATCH_FLAG_INVALID")
    if download:
        require(allow_cache_mutation,
                "LEDGER_BATCH_QMT_CACHE_MUTATION_NOT_AUTHORIZED")
    details = plan(root, workspace, datadir, work,
                   max_codes=max_codes, sdk=sdk)
    codes = tuple(item["stock"] for item in details["selected"])
    report = {key: value for key, value in details.items()
              if key not in ("allowlist", "sdk")}
    report.update({
        "QMT_download_called": False, "qmt_cache_may_be_modified": False,
        "official_day_ohlcva_verified": False,
        "purchased_241_semantics_verified": False,
        "market_files_written": False, "legacy_month_replacement_authorized": False,
    })
    emit("QMT_NOV13_LEDGER_BATCH_PLAN=" + json.dumps(report, sort_keys=True))
    if not download:
        return report
    # Narrow to the SELECTED codes: no arbitrary symbol is accepted by
    # the refetch core, and no known completed special is downloaded again.
    selected_allowlist = tuple(sorted(set(codes) | set(F.ALLOWED)))
    require(set(codes).issubset(set(details["allowlist"])),
            "LEDGER_BATCH_SYMBOL_NOT_IN_ORIGINAL_LEDGER")
    completed = F.run(datadir, work, codes,
                      download=True, allow_cache_mutation=True,
                      allowlist=selected_allowlist,
                      expected_source_shas={
                          item["stock"]: item["source_sha256"]
                          for item in details["selected"]},
                      xtdata=details["sdk"], emit=emit)
    # Even a permitted QMT cache refresh must not affect any old month
    # ledger or original daily Parquet SHA.
    R.verify_legacy_snapshot_unchanged(root, workspace, MONTH_SHA)
    require(completed["codes_with_exact_241_post_refetch"] == len(codes),
            "LEDGER_BATCH_ALL_STOCKS_NOT_RECOVERED")
    result = {
        "format": FORMAT, "date": DAY,
        "status": "LEDGER_PINNED_THREE_STOCK_PRIVATE_RECOVERY_COMPLETE",
        "selected_stock_count": len(codes), "stocks": list(codes),
        "codes_with_exact_241_post_refetch":
            completed["codes_with_exact_241_post_refetch"],
        "frozen_old_month_sha256": MONTH_SHA,
        "QMT_download_called": True, "qmt_cache_may_be_modified": True,
        "original_dat_preimages_saved_in_private_workspace": True,
        "market_files_written": False,
        "independent_official_day_verified": False,
        "purchased_241_semantics_verified": False,
        "legacy_month_replacement_authorized": False,
    }
    emit("QMT_NOV13_LEDGER_BATCH_SUMMARY=" + json.dumps(result, sort_keys=True))
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=F.ROOT)
    ap.add_argument("--max-codes", type=int, default=3)
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--allow-qmt-cache-mutation", action="store_true")
    args = ap.parse_args(argv)
    try:
        run(args.root, args.workspace, args.data_dir, args.work,
            max_codes=args.max_codes, download=args.download,
            allow_cache_mutation=args.allow_qmt_cache_mutation)
        return 0
    except Exception as exc:
        known = {
            "LEDGER_BATCH_ORIGINAL_MONTH_SHA_UNEXPECTED",
            "LEDGER_BATCH_ORIGINAL_5215_SET_CHANGED",
            "LEDGER_BATCH_ORIGINAL_STOCKS_NOT_UNIQUE",
            "LEDGER_BATCH_DAT_CHANGED_DURING_PREFLIGHT",
            "LEDGER_BATCH_UNEXPECTED_NATIVE_GRID",
            "LEDGER_BATCH_PREIMAGE_FOLDER_INVALID",
            "LEDGER_BATCH_LIMIT_INVALID",
            "LEDGER_BATCH_QMT_SDK_UNAVAILABLE",
            "LEDGER_BATCH_INCOMPLETE_STOCK_HAS_PRIOR_BACKUP",
            "LEDGER_BATCH_ELIGIBLE_STOCKS_INSUFFICIENT",
            "LEDGER_BATCH_FLAG_INVALID",
            "LEDGER_BATCH_QMT_CACHE_MUTATION_NOT_AUTHORIZED",
            "LEDGER_BATCH_SYMBOL_NOT_IN_ORIGINAL_LEDGER",
            "LEDGER_BATCH_ALL_STOCKS_NOT_RECOVERED",
        }
        code = str(exc)
        print(json.dumps({
            "status": "QMT_NOV13_LEDGER_BATCH_REVIEW_REQUIRED",
            "failure_code": code if type(exc) is ValueError and code in known
                            else "LEDGER_BATCH_UNKNOWN_REVIEW_REQUIRED",
            "exception_type": type(exc).__name__,
            "QMT_cache_may_have_been_modified": args.download,
            "market_files_written": False, "legacy_month_replacement_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
