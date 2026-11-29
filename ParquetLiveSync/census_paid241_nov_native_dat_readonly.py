#!/usr/bin/env python3
"""Bounded, read-only multi-stock QMT DAT clock census for Nov 13–25, 2026.

A DAT file's presence, SHA or exact 241 labels alone is NOT a purchased
source admission, official DAY match, independent vendor authentication,
all-stock replacement approval or permission to edit old 240 months.

Only existing SH/SZ/60 *.DAT under an explicit QMT datadir are examined.
No historical downloads, no get_market_data_ex, no disk outputs or tick reads.
The vendor xtdata.get_local_data implementation may write its own logs.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import re

import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N


FORMAT = "astock_paid241_nov_9day_multistock_native_dat_readonly_v1"
MARKETS = ("SH", "SZ")
FILENAME = re.compile(r"(?i)^([0-9]{6})(?:\.(SH|SZ))?\.dat$")
MAX_STOCKS = 6000
MAX_DETAILS = 40
PROGRESS_EVERY = 100
CLASSIFIED = (
    "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED",
    "NATIVE_LOCAL_240_NO_SEPARATE_0930",
    "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED",
    "NATIVE_LOCAL_NO_ROWS_FOR_DATE",
)


def _source_inventory(root):
    """Flat listing only. Never scan price/volume bytes or descend into 0."""
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("BATCH_DAT_ROOT_INVALID")
    paths = {}
    counts = {}
    for market in MARKETS:
        folder = root / market / "60"
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError("BATCH_DAT_ONE_MIN_FOLDER_INVALID")
        n = 0
        for path in folder.iterdir():
            if path.suffix.casefold() != ".dat":
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError("BATCH_DAT_LINKED_OR_NONFILE_SOURCE")
            match = FILENAME.fullmatch(path.name)
            if match is None or (match.group(2) is not None
                                 and match.group(2).upper() != market):
                raise ValueError("BATCH_DAT_UNRECOGNIZED_FILENAME")
            code = match.group(1) + "." + market
            if code in paths:
                raise ValueError("BATCH_DAT_DUPLICATE_STOCK_VARIANTS")
            paths[code] = path
            n += 1
        counts[market] = n
    if not paths or len(paths) > MAX_STOCKS:
        raise ValueError("BATCH_DAT_UNIVERSE_INVALID")
    return paths, counts


def select_codes(inventory, limit):
    """Include QMT calibration anchors, then sample both markets across IDs."""
    if type(limit) is not int or limit < 0 or limit > MAX_STOCKS:
        raise ValueError("BATCH_DAT_LIMIT_INVALID")
    codes = sorted(inventory)
    if limit == 0 or limit >= len(codes):
        return codes
    present_anchors = [code for code in A.ANCHORS if code in inventory]
    if len(present_anchors) >= limit:
        return sorted(present_anchors[:limit])
    selected = set(present_anchors)
    pool = [code for code in codes if code not in selected]
    remaining = limit - len(selected)
    # Evenly spread through the sorted market+security number index.
    for i in range(remaining):
        selected.add(pool[(i * len(pool) + len(pool)//2) // remaining])
    return sorted(selected)


def _clock_sample(bars):
    """Only nine dates, no raw OHLCVA returned or logged."""
    for row in bars:
        day = datetime.fromtimestamp(row["ts"] / 1000, N.CN).date()
        if day < A.DAYS[0] or day > A.DAYS[-1]:
            raise ValueError("BATCH_DAT_SDK_WINDOW_DRIFT")
        if (row["volume"] > 0) != (row["amount"] > 0):
            raise ValueError("BATCH_DAT_VOLUME_AMOUNT_UNPAIRED")
    return [A.classify(bars, day) for day in A.DAYS]


def inspect_stock(root, code, path, reader):
    """Never skip the after-hash after a successful initial fingerprint."""
    try:
        before = N.fingerprint(path)
    except (ValueError, OSError):
        # A single empty/oversized/otherwise unreadable local DAT is
        # not proof of absence of market rows. Report as uncovered and
        # continue other stocks; SHA drift AFTER a valid read still aborts.
        return {
            "stock": code,
            "read_status": "NATIVE_DAT_INITIAL_SHA_UNVERIFIABLE",
            "days": [],
            "source_sha_verified_before_after": False,
            "source_sha256": None,
            "market_modified": False,
            "all_stock_241_month_source_certified": False,
        }
    source_status = "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED"
    days = []
    try:
        try:
            try:
                loaded = reader(field_list=list(N.FIELDS) + ["time"],
                                stock_list=[code], period="1m",
                                start_time="20261113000000",
                                end_time="20261125235959",
                                count=-1, dividend_type="none", fill_data=False,
                                data_dir=str(root))
                rows, mode = N.normalize(loaded, code)
            except Exception:
                # Ordinary/bare Exceptions are used by some vendor bindings.
                # An SDK failure is distinct from a proven no-rows date.
                rows, mode = None, "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED"
            if mode in ("XT_FIELD_BY_STOCK_TIMES", "XT_STOCK_FRAME"):
                # Strict date/window, minute clock and turnover validations
                # are OUR checks, not vendor errors. They must fail closed.
                days = _clock_sample(rows)
                source_status = "LOCAL_CLOCK_CENSUS_FINISHED_NOT_ADMITTED"
            elif mode == "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED":
                source_status = mode
            else:
                source_status = "NATIVE_LOCAL_UNSUPPORTED_SDK_SHAPE"
        except Exception:
            raise
    finally:
        after = N.fingerprint(path)
        if before != after:
            raise ValueError("BATCH_DAT_MUTATED_DURING_INSPECTION")
    return {
        "stock": code,
        "read_status": source_status,
        "days": days,
        "source_sha_verified_before_after": True,
        "source_sha256": before["sha256"],
        "market_modified": False,
        "all_stock_241_month_source_certified": False,
    }


def run(root, *, max_stocks=30, reader=None, progress=print, detail_limit=12,
        on_stock=None):
    root = Path(root)
    if type(detail_limit) is not int or not 0 <= detail_limit <= MAX_DETAILS:
        raise ValueError("BATCH_DAT_DETAIL_LIMIT_INVALID")
    inventory, n_by_market = _source_inventory(root)
    chosen = select_codes(inventory, max_stocks)
    if reader is None:
        try:
            from xtquant import xtdata
            reader = xtdata.get_local_data
        except Exception as exc:
            raise ValueError("BATCH_DAT_VENDOR_SDK_IMPORT_UNAVAILABLE") from exc
    by_date = {day.isoformat(): Counter() for day in A.DAYS}
    by_stock = Counter()
    sample_details = []
    anchored_first = ([code for code in A.ANCHORS if code in chosen] +
                      [code for code in chosen if code not in A.ANCHORS])
    for i, code in enumerate(anchored_first, 1):
        result = inspect_stock(root, code, inventory[code], reader)
        by_stock[result["read_status"]] += 1
        if on_stock is not None:
            # Consumer can compare genuine date-wise cached grid results
            # against authenticated local ledger stock IDs in memory only.
            on_stock(code, result)
        if result["days"]:
            for item in result["days"]:
                by_date[item["day"]][item["grid_status"]] += 1
        else:
            for day in A.DAYS:
                by_date[day.isoformat()][result["read_status"]] += 1
        if len(sample_details) < detail_limit and (
                code in A.ANCHORS
                or result["read_status"] != "LOCAL_CLOCK_CENSUS_FINISHED_NOT_ADMITTED"
                or any(x["grid_status"] != CLASSIFIED[0] for x in result["days"])):
            sample_details.append({
                "stock": code, "read_status": result["read_status"],
                "source_sha256": result["source_sha256"],
                "dates": [{
                    "day": x["day"], "bars": x["bars"],
                    "grid_status": x["grid_status"],
                    "missing_official_grid_bars": x["missing_official_grid_bars"],
                    "first_minute_label": x["first_minute_label"],
                    "observed_grid_is_strict_suffix":
                        x["observed_grid_is_strict_suffix"],
                } for x in result["days"]],
            })
        if i % PROGRESS_EVERY == 0:
            progress("QMT_PAID241_DAT_SAMPLE_PROGRESS=" +
                     json.dumps({"stocks_checked": i,
                                 "stocks_selected": len(chosen)},
                                sort_keys=True))
    report = {
        "format": FORMAT,
        "status": "MULTISTOCK_NATIVE_DAT_CLOCK_GRID_INVENTORY_ONLY",
        "native_dat_files_found": len(inventory),
        "native_dat_by_market": n_by_market,
        "stock_count_checked": len(chosen),
        "stock_sampling": ("FULL_LOCAL_DAT_UNIVERSE" if max_stocks == 0
                           or max_stocks >= len(inventory)
                           else "DETERMINISTIC_SPREAD_PLUS_ANCHORS"),
        "stocks_by_read_status": dict(sorted(by_stock.items())),
        "per_date_clock_status": {
            day: dict(sorted(by_date[day].items())) for day in sorted(by_date)
        },
        "sample_details": sample_details,
        "source_DAT_files_modified": False,
        "QMT_download_called": False,
        "tick_data_read": False,
        "market_files_written": False,
        "all_existing_legacy_240_stock_days_covered": False,
        "all_stock_241_month_source_certified": False,
        "production_month_replacement_authorized": False,
    }
    progress("QMT_PAID241_NATIVE_BATCH_READONLY_SUMMARY=" +
             json.dumps(report, ensure_ascii=False, sort_keys=True))
    return report


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data-dir", type=Path, required=True)
    cli.add_argument("--max-stocks", type=int, default=30,
                     help="30 sampled by default; use 0 only for explicit full DAT inventory")
    cli.add_argument("--detail-limit", type=int, default=12)
    args = cli.parse_args(argv)
    try:
        run(args.data_dir, max_stocks=args.max_stocks,
            detail_limit=args.detail_limit)
        return 0
    except Exception as exc:
        # Printed result is fixed-category, never a vendor error message.
        safe = {
            "BATCH_DAT_ROOT_INVALID", "BATCH_DAT_ONE_MIN_FOLDER_INVALID",
            "BATCH_DAT_LINKED_OR_NONFILE_SOURCE",
            "BATCH_DAT_UNRECOGNIZED_FILENAME",
            "BATCH_DAT_DUPLICATE_STOCK_VARIANTS",
            "BATCH_DAT_UNIVERSE_INVALID", "BATCH_DAT_LIMIT_INVALID",
            "BATCH_DAT_DETAIL_LIMIT_INVALID",
            "BATCH_DAT_VENDOR_SDK_IMPORT_UNAVAILABLE",
            "BATCH_DAT_SDK_WINDOW_DRIFT",
            "BATCH_DAT_VOLUME_AMOUNT_UNPAIRED",
            "BATCH_DAT_MUTATED_DURING_INSPECTION",
        }
        value = str(exc)
        print(json.dumps({
            "status": "QMT_PAID241_DAT_BATCH_REVIEW_REQUIRED",
            "failure_code": value if type(exc) is ValueError and value in safe
                            else "BATCH_DAT_UNKNOWN_REVIEW_REQUIRED",
            "exception_type": type(exc).__name__,
            "market_files_written": False,
            "production_month_replacement_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
