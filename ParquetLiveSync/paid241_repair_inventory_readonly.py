#!/usr/bin/env python3
"""Read-only stock-day coverage inventory for 2026-10/11 physical 240 -> paid 241 repair.

This tool NEVER creates a repaired month and NEVER changes market or QMT files.
It joins the ACTUAL SHA-pinned physical legacy 240 stock-days against (a) the
previously sealed private 241 QMT month bridge and (b) 241 QMT private overlays.
All source coverage is candidate evidence, not official-day price certification.
A missing 09:30 can never be synthesized from the legacy 240 record.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timezone, timedelta
import json
from pathlib import Path

CN = timezone(timedelta(hours=8))
GRID = ([(9, m) for m in range(30, 60)]
        + [(10, m) for m in range(60)]
        + [(11, m) for m in range(31)]
        + [(13, m) for m in range(1, 60)]
        + [(14, m) for m in range(60)] + [(15, 0)])
MINUTES = {h * 60 + m: i for i, (h, m) in enumerate(GRID)}
FULL_241 = (1 << 241) - 1
FULL_240 = FULL_241 ^ 1
FORMAT = "paid241_legacy_240_vs_verified_private_source_inventory_readonly_v1"
MONTHS = ("2026-10", "2026-11")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def stockday_counts_from_rows(rows, month, *, old):
    """Pure 240/241 grid verifier using only stock, epoch-ms, and time keys."""
    from collections import defaultdict
    from local_layout import normal_symbol
    keys = defaultdict(int)
    symbol_cache = {}
    for ts, raw_symbol in rows:
        require(type(ts) is int and isinstance(raw_symbol, str),
                "REPAIR_INVALID_TIMESTAMP_OR_SYMBOL")
        symbol = symbol_cache.get(raw_symbol)
        if symbol is None:
            symbol = normal_symbol(raw_symbol)
            symbol_cache[raw_symbol] = symbol
        stamp = datetime.fromtimestamp(ts / 1000, CN)
        require(stamp.strftime("%Y-%m") == month and stamp.second == 0
                and stamp.microsecond == 0, "REPAIR_OUTSIDE_MONTH_OR_OFF_MINUTE")
        slot = MINUTES.get(stamp.hour * 60 + stamp.minute)
        require(slot is not None and (not old or slot != 0),
                "REPAIR_PHYSICAL_GRID_INVALID")
        key = (stamp.date().isoformat(), symbol)
        bit = 1 << slot
        require(not keys[key] & bit, "REPAIR_DUPLICATE_MINUTE_KEY")
        keys[key] |= bit
    full = FULL_240 if old else FULL_241
    require(keys and all(bits == full for bits in keys.values()),
            "REPAIR_PARTIAL_OR_MIXED_STOCKDAY")
    return set(keys)


def old_month(root, workspace, month):
    import pyarrow.parquet as pq
    import local_layout as L
    import market_month_storage as S
    require(month in MONTHS, "REPAIR_MONTH_NOT_IN_SCOPE")
    state = S.state_for(root, workspace=workspace)
    entry = state["periods"]["1min"].get(month)
    require(isinstance(entry, dict) and entry.get("minute_grid_contract")
            != S.PAID_241_CONTRACT and type(entry.get("sha256")) is str,
            "REPAIR_ORIGINAL_240_LEDGER_MISSING_OR_ALREADY_MIGRATED")
    path = S.target_path(root, month)
    require(path.is_file() and not path.is_symlink()
            and L.hash_file(path) == entry["sha256"],
            "REPAIR_LEGACY_PHYSICAL_SHA_DRIFT")
    reader = pq.ParquetFile(path)
    try:
        require(reader.schema_arrow == S.SCHEMA
                and reader.metadata.num_rows == entry["rows"],
                "REPAIR_LEGACY_PHYSICAL_FOOTER_DRIFT")
        def key_rows():
            for batch in reader.iter_batches(batch_size=131072,
                                            columns=["ts", "symbol"],
                                            use_threads=False):
                ts = batch.column(0).to_pylist()
                symbols = batch.column(1).to_pylist()
                yield from zip(ts, symbols)
        keys = stockday_counts_from_rows(key_rows(), month, old=True)
    finally:
        reader.close()
    actual_dates = sorted({day for day, _ in keys})
    require(actual_dates == sorted(entry["days"]),
            "REPAIR_LEGACY_PHYSICAL_DAY_LEDGER_MISMATCH")
    require(len(keys) * 240 == entry["rows"]
            and L.hash_file(path) == entry["sha256"],
            "REPAIR_LEGACY_SOURCE_CHANGED_DURING_READ")
    return keys, entry["sha256"]


def pinned_bridge_sources(root, stage):
    """Full signed QMT recovery receipts and private month hashes, no file writes."""
    import qmt_1m_private_month_bridge as B
    import local_layout as L
    stage = Path(stage)
    require(stage.is_dir() and not stage.is_symlink(),
            "REPAIR_PINNED_BRIDGE_STAGE_MISSING")
    plan = B.resolve(root, stage, progress=lambda _: None)
    # These two month SHAs were previously independently pinned by the
    # original QMT-to-paid bootstrap. A self-signed new receipt is not enough.
    paid_month_shas = {
        "2026-10": "ec6c8bb53f15ab885b122e0a15b43d39c41169ddfbf4cc4066561202c43753e0",
        "2026-11": "d942d8036841fe6053ec49fbdf66d2229bcd07303b5a2de7f08aa5a0c509abc0",
    }
    import pyarrow.parquet as pq
    for month in MONTHS:
        path = stage / B.TARGET / (month + ".parquet")
        receipt = B._json(path.with_suffix(".receipt.json"))
        require(path.is_file() and not path.is_symlink()
                and L.hash_file(path) == paid_month_shas[month]
                and receipt.get("sha256") == paid_month_shas[month]
                and receipt.get("format") == B.FORMAT
                and receipt.get("status") == "PRIVATE_MONTH_ONLY"
                and receipt.get("identity_sha256") == plan["identity_sha256"]
                and receipt.get("month") == month
                and receipt.get("month_coverage") == plan["months"][month]
                and receipt.get("market_modified") is False
                and receipt.get("production_merge_authorized") is False,
                "REPAIR_PINNED_BRIDGE_MONTH_SHA_OR_RECEIPT_DRIFT")
        pf = pq.ParquetFile(path)
        try:
            require(pf.schema_arrow == B.P.PRIVATE_SCHEMA
                    and pf.metadata.num_rows == receipt["rows"]
                    and pf.num_row_groups == len(receipt["groups"]),
                    "REPAIR_PINNED_BRIDGE_MONTH_FOOTER_DRIFT")
        finally:
            pf.close()
    keys = set()
    for entry in plan["entries"]:
        symbol = L.normal_symbol(entry["code"])
        for day in entry["days"]:
            require(day[:7] in MONTHS, "REPAIR_PINNED_SOURCE_DAY_OUT_OF_SCOPE")
            key = (day, symbol)
            require(key not in keys, "REPAIR_PINNED_SOURCE_DUPLICATE_STOCKDAY")
            keys.add(key)
    return keys, plan["identity_sha256"]


def verified_overlay_sources(root, bulk_work):
    """SHA + physical 241 clock validation for each calibrated QMT private shard."""
    import pyarrow.parquet as pq
    import qmt_backtest_bulk_private as B
    import qmt_backtest_calibrated_overlay as O
    import qmt_1m_pipeline as P
    import local_layout as L
    work = B.check_work(bulk_work)
    folder = work / "overlay" / "1min"
    require(not folder.is_symlink(), "REPAIR_OVERLAY_DIRECTORY_LINKED")
    if not folder.exists():
        return set(), 0
    receipts = sorted(folder.glob("*.receipt.json"))
    if not receipts:
        return set(), 0
    cal, cal_sha = O.load_cal(root, work)
    require(cal["status"] == "PAID_1MIN_THREE_CATEGORY_REAL_ANCHORS",
            "REPAIR_OVERLAY_CALIBRATION_MISSING")
    keys = set()
    bj_context = None
    for receipt_path in receipts:
        receipt = O._load(receipt_path)
        stock = B.normal_stock(receipt.get("stock"))
        expected_sha = cal_sha
        if stock.endswith(".BJ"):
            if bj_context is None:
                import paid241_bj_calibration as BJ
                bj_context = BJ.load(root, work)
            bj_cal, expected_sha = bj_context
            gate = bj_cal["categories"]["BJ"]["gate"]
            require(receipt.get("volume_factor") == gate["volume"]["factor"]
                    and receipt.get("amount_factor") == gate["amount"]["factor"],
                    "REPAIR_BJ_OVERLAY_FACTOR_MISMATCH")
        days = receipt.get("accepted_days")
        window = receipt.get("window")
        require(receipt.get("format") == O.FORMAT
                and receipt.get("status") == "CALIBRATED_ANCHOR_CATEGORY_ONLY"
                and receipt.get("period") == "1min"
                and receipt.get("calibration_sha256") == expected_sha
                and receipt.get("native_0930_preserved") is True
                and receipt.get("market_files_written") is False
                and type(days) is list and days == sorted(set(days))
                and type(window) is list and len(window) == 2
                and type(receipt.get("rows")) is int
                and receipt["rows"] == 241 * len(days),
                "REPAIR_OVERLAY_RECEIPT_CONTRACT_INVALID")
        a, b = (date.fromisoformat(x) for x in window)
        require(a <= b and all(a <= date.fromisoformat(d) <= b
                               for d in days),
                "REPAIR_OVERLAY_WINDOW_MISMATCH")
        source = receipt_path.with_name(
            receipt_path.name.replace(".receipt.json", ".parquet"))
        require(source.is_file() and not source.is_symlink()
                and B.sha_file(source) == receipt.get("sha256"),
                "REPAIR_OVERLAY_SOURCE_SHA_CHANGED")
        reader = pq.ParquetFile(source)
        try:
            require(reader.schema_arrow == P.PRIVATE_SCHEMA
                    and reader.metadata.num_rows == receipt["rows"],
                    "REPAIR_OVERLAY_SOURCE_FOOTER_INVALID")
            def iter_keys():
                for batch in reader.iter_batches(batch_size=65536,
                                                columns=["ts", "symbol"],
                                                use_threads=False):
                    yield from zip(batch.column(0).to_pylist(),
                                   batch.column(1).to_pylist())
            # A window may cross months. Use independent 241 occupancy across
            # all promised stock-days rather than assuming partition naming.
            seen = defaultdict(int)
            for ts, sym in iter_keys():
                require(type(ts) is int and L.normal_symbol(sym) ==
                        L.normal_symbol(stock), "REPAIR_OVERLAY_SYMBOL_MISMATCH")
                stamp = datetime.fromtimestamp(ts / 1000, CN)
                slot = MINUTES.get(stamp.hour * 60 + stamp.minute)
                require(slot is not None and stamp.second == 0
                        and stamp.microsecond == 0,
                        "REPAIR_OVERLAY_MINUTE_LABEL_INVALID")
                day = stamp.date().isoformat()
                require(day in days, "REPAIR_OVERLAY_UNRECEIPTED_DATE")
                bit = 1 << slot
                require(not seen[day] & bit, "REPAIR_OVERLAY_DUPLICATE_BAR")
                seen[day] |= bit
            require(set(seen) == set(days)
                    and all(value == FULL_241 for value in seen.values()),
                    "REPAIR_OVERLAY_PRIVATE_241_GRID_NOT_COMPLETE")
        finally:
            reader.close()
        require(B.sha_file(source) == receipt["sha256"],
                "REPAIR_OVERLAY_SOURCE_CHANGED_DURING_READ")
        for day in days:
            key = (day, L.normal_symbol(stock))
            require(key not in keys, "REPAIR_OVERLAY_OVERLAPPING_WINDOW_STOCKDAY")
            keys.add(key)
    return keys, len(receipts)


def summary(old, pinned, overlay, month, old_sha, source_identity,
            overlay_files):
    """Pure union math. No checked source is promoted to production by counts."""
    require(isinstance(old, set) and isinstance(pinned, set)
            and isinstance(overlay, set), "REPAIR_INVALID_COVERAGE_SETS")
    require(all(k[0].startswith(month) for k in old),
            "REPAIR_OLD_SET_WRONG_MONTH")
    expected = old
    pinned = pinned & expected
    overlay = overlay & expected
    union = pinned | overlay
    missing = expected - union
    shared = pinned & overlay
    # BJ is not covered by the three-category QMT paid 241 anchor calibration.
    # The missing stockdays must be broken down by market before safe recovery.
    def market(stock):
        prefix = stock[:2]
        require(prefix in ("SH", "SZ", "BJ") and len(stock) == 8,
                "REPAIR_INVALID_LEGACY_SYMBOL_CATEGORY")
        return prefix
    market_gaps = Counter(market(stock) for _, stock in missing)
    market_old = Counter(market(stock) for _, stock in expected)
    market_covered = Counter(market(stock) for _, stock in union)
    days = sorted({x[0] for x in expected})
    details = []
    for day in days:
        old_s = {s for d, s in expected if d == day}
        pinned_s = {s for d, s in pinned if d == day}
        overlay_s = {s for d, s in overlay if d == day}
        gap = sorted(old_s - pinned_s - overlay_s)
        details.append({
            "day": day, "legacy_240_stockdays": len(old_s),
            "verified_pinned_241_source_stockdays": len(pinned_s),
            "verified_bulk_overlay_241_source_stockdays": len(overlay_s),
            "union_private_241_stockdays": len(pinned_s | overlay_s),
            "missing_distinct_0930_stockdays": len(gap),
            "missing_by_market": dict(Counter(market(stock) for stock in gap)),
            "missing_stocks_first_12": gap[:12],
            "ambiguous_two_sources_not_compared": len(pinned_s & overlay_s),
        })
    return {
        "format": FORMAT, "month": month,
        "original_240_physical_sha256": old_sha,
        "pinned_private_qmt_identity_sha256": source_identity,
        "verified_overlay_receipt_files_scanned": overlay_files,
        "old_physical_stockdays": len(expected),
        "pinned_241_candidate_stockdays": len(pinned),
        "bulk_overlay_241_candidate_stockdays": len(overlay),
        "source_241_stockdays_union": len(union),
        "old_stockdays_by_market": dict(market_old),
        "covered_241_stockdays_by_market": dict(market_covered),
        "missing_241_stockdays_by_market": dict(market_gaps),
        "missing_real_241_stockdays": len(missing),
        "double_source_stockdays_require_value_comparison": len(shared),
        "unreviewed_2026_10_early_baseline_stockdays_not_counted": (
            sum(1 for d, _ in old if d < "2026-10-14") if month == "2026-10"
            else 0),
        "daily_coverage": details,
        "source_grid_and_sha_verified": True,
        "official_day_values_all_stockdays_verified": False,
        "original_241_opening_value_semantics_all_stockdays_verified": False,
        "cross_source_duplicate_values_reconciled": False,
        "historical_240_backups_created": False,
        "repair_241_candidate_month_written": False,
        "paid_parquet_written": False,
        "market_task_changed": False,
        "physical_month_replacement_authorized": False,
        "status": "REPAIR_INVENTORY_ONLY_NOT_PRODUCTION_PROMOTION",
    }


def run(root, workspace, stage, bulk_work):
    import local_layout as L
    root, workspace, stage, bulk_work = map(
        Path, (root, workspace, stage, bulk_work))
    old = {month: old_month(root, workspace, month) for month in MONTHS}
    pinned, identity = pinned_bridge_sources(root, stage)
    overlays, overlay_count = verified_overlay_sources(root, bulk_work)
    reports = [
        summary(old[month][0], pinned, overlays, month, old[month][1],
                identity, overlay_count)
        for month in MONTHS
    ]
    for month in MONTHS:
        require(L.hash_file(L.storage_root(root) / "1min" /
                            (month + ".parquet")) == old[month][1],
                "REPAIR_ORIGINAL_PHYSICAL_CHANGED_DURING_INVENTORY")
    return {"status": "PAID_241_READONLY_INVENTORY_COMPLETE",
            "months": reports, "physical_repair_performed": False,
            "can_resume_2005_task": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--bulk-work", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = run(args.root, args.workspace, args.stage, args.bulk_work)
        for month_report in result["months"]:
            for record in month_report["daily_coverage"]:
                print("PAID_241_REPAIR_DAY=" + json.dumps(record,
                      ensure_ascii=False, sort_keys=True), flush=True)
            short = {k: v for k, v in month_report.items()
                     if k != "daily_coverage"}
            print("PAID_241_REPAIR_MONTH=" + json.dumps(short,
                  ensure_ascii=False, sort_keys=True), flush=True)
        print("PAID_241_REPAIR_INVENTORY_COMPLETE physical_repair_performed=False can_resume_2005_task=False", flush=True)
        return 0
    except Exception as exc:
        print("PAID_241_REPAIR_BLOCKED=" + json.dumps({
            "status": "SOURCE_OR_LEDGER_REVIEW_REQUIRED",
            "reason": type(exc).__name__ + ": " + str(exc)[:240],
            "physical_repair_performed": False, "market_task_changed": False,
        }, ensure_ascii=False, sort_keys=True), flush=True)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
