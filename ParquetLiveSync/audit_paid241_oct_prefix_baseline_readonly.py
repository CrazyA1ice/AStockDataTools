#!/usr/bin/env python3
"""Read-only original 2026-10-08..13 ASOF baseline provenance and 241 bar census.

Unlike QMT bulk overlays (which begin 10-14), this reads ONLY the pre-cutoff
source fragments in the original ASOF_20261013 baseline manifest and the old
SHA-pinned 2026-10 physical 240 ledger. Never fills 09:30 artificially.
An older baseline fragment can be stat-only, so matching the 241 clock does
not itself authorize a physical canonical replacement.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path

import paid241_repair_inventory_readonly as I

CN = timezone(timedelta(hours=8))
DAYS = ("2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13")
EXPECTED_DAYS = set(DAYS)
FORMAT = "paid241_oct_early_original_asof_source_census_readonly_v1"


def category(symbol):
    for market in ("SH", "SZ", "BJ"):
        if symbol.startswith(market) and len(symbol) == 8:
            return market
    raise ValueError("OCT_BASELINE_UNKNOWN_MARKET")


def census(source_rows, expected):
    """Pure streaming (ts, symbol) ASOF source row census over 4 old 240 days."""
    from local_layout import normal_symbol
    I.require(type(expected) is set
              and all(type(k) is tuple and len(k) == 2 and
                      k[0] in EXPECTED_DAYS for k in expected),
              "OCT_BASELINE_EXPECTED_KEYS_INVALID")
    grid = defaultdict(int)
    duplicates = 0
    extra = set()
    seen = False
    for ts, raw_symbol in source_rows:
        I.require(type(ts) is int and type(raw_symbol) is str,
                  "OCT_BASELINE_BAD_SOURCE_KEY")
        sym = normal_symbol(raw_symbol)
        stamp = datetime.fromtimestamp(ts / 1000, CN)
        day = stamp.date().isoformat()
        if day not in EXPECTED_DAYS:
            continue
        seen = True
        I.require(stamp.second == 0 and stamp.microsecond == 0,
                  "OCT_BASELINE_OFF_MINUTE_SOURCE")
        index = I.MINUTES.get(stamp.hour * 60 + stamp.minute)
        I.require(index is not None, "OCT_BASELINE_OFF_GRID_SOURCE")
        key = (day, sym)
        if key not in expected:
            extra.add(key)
            continue
        bit = 1 << index
        if grid[key] & bit:
            duplicates += 1
        grid[key] |= bit
    result = []
    all_241 = 0
    all_240 = 0
    no_source = 0
    partial = 0
    categories = defaultdict(Counter)
    for day in DAYS:
        eligible = sorted(sym for source_day, sym in expected if source_day == day)
        exact_241 = exact_240 = missing = incomplete = 0
        samples = []
        for sym in eligible:
            key = (day, sym)
            occupancy = grid.get(key, 0)
            if occupancy == I.FULL_241:
                exact_241 += 1
                categories[category(sym)]["full_241"] += 1
            elif occupancy == I.FULL_240:
                exact_240 += 1
                categories[category(sym)]["full_240"] += 1
            elif occupancy == 0:
                missing += 1
                categories[category(sym)]["no_source"] += 1
            else:
                incomplete += 1
                categories[category(sym)]["other_incomplete"] += 1
                if len(samples) < 8:
                    samples.append({"stock": sym,
                                    "source_unique_bars": occupancy.bit_count(),
                                    "has_0930": bool(occupancy & 1)})
        all_241 += exact_241
        all_240 += exact_240
        no_source += missing
        partial += incomplete
        result.append({"day": day, "old_physical_240_stockdays": len(eligible),
                       "original_baseline_full_241_stockdays": exact_241,
                       "original_baseline_full_240_stockdays": exact_240,
                       "original_baseline_other_incomplete_stockdays": incomplete,
                       "original_baseline_no_rows_stockdays": missing,
                       "incomplete_examples_first_8": samples})
    I.require(all_241 + all_240 + no_source + partial == len(expected),
              "OCT_BASELINE_STOCKDAY_CONSERVATION_FAILED")
    return {
        "format": FORMAT,
        "old_oct_early_240_stockdays": len(expected),
        "asof_source_full_241_stockdays": all_241,
        "asof_source_full_240_stockdays": all_240,
        "asof_source_incomplete_stockdays": partial,
        "asof_source_no_rows_stockdays": no_source,
        "duplicate_existing_source_minute_keys": duplicates,
        "extra_asof_stockdays_not_in_old_month": len(extra),
        "source_rows_present_in_window": seen,
        "by_market": {market: dict(info) for market, info in sorted(categories.items())},
        "daily": result,
        "source_content_sha_all_classes_proven": False,
        "independent_purchased_241_auction_values_verified": False,
        "can_synthesize_missing_opening_from_old_240": False,
        "can_replace_original_month": False,
        "qmt_download_called": False,
        "market_files_written": False,
        "task_changed": False,
        "status": "EARLY_OCTOBER_ORIGINAL_ASOF_SOURCE_CLOCK_INVENTORY_ONLY",
    }


def run(root, workspace):
    import local_layout as L
    import market_month_storage as S
    root, workspace = Path(root), Path(workspace)
    old, old_sha = I.old_month(root, workspace, "2026-10")
    expected = {key for key in old if key[0] in EXPECTED_DAYS}
    I.require(expected and len({day for day, _ in expected}) == 4,
              "OCT_BASELINE_4_TRADING_DAYS_NOT_IN_LEGACY")
    def source():
        for table in S.legacy_october_batches(root):
            for batch in table.to_batches(max_chunksize=65536):
                yield from zip(batch.column(0).to_pylist(),
                               batch.column(1).to_pylist())
    result = census(source(), expected)
    I.require(L.hash_file(S.target_path(root, "2026-10")) == old_sha,
              "OCT_BASELINE_OLD_PHYSICAL_SHA_CHANGED_DURING_CENSUS")
    result["old_oct_physical_sha256"] = old_sha
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--workspace", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        report = run(args.root, args.workspace)
        print("PAID_241_OCT_PREFIX_SOURCE_AUDIT=" +
              json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
        return 0
    except Exception as exc:
        print("PAID_241_OCT_PREFIX_SOURCE_REVIEW_REQUIRED=" +
              json.dumps({"reason": type(exc).__name__+": "+str(exc)[:200],
                          "market_files_written": False, "task_changed": False},
                         ensure_ascii=False, sort_keys=True), flush=True)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
