#!/usr/bin/env python3
"""Read-only paid-241 source-overlap value audit; no promotion or source writes.

Compare SHA-authenticated original QMT private calibrated month (2026-10-14
through 11-12) against separately SHA-authenticated bulk calibrated QMT overlay.
Only overlapping exact 241 grid stock-days are compared. Price/volume/amount
are NEVER printed, and even all equal does NOT certify official DAY semantics.
Use --max-stockdays for a bounded pilot; 0 expressly audits every overlap.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path

import paid241_repair_inventory_readonly as I

CN = timezone(timedelta(hours=8))
FIELDS = ("open", "high", "low", "close", "volume", "amount")
TOL = {
    "open": (1e-8, 1e-5), "high": (1e-8, 1e-5),
    "low": (1e-8, 1e-5), "close": (1e-8, 1e-5),
    "volume": (1e-8, 1e-4), "amount": (1e-8, 1e-2),
}
FORMAT = "paid241_dual_calibrated_source_overlap_value_readonly_v1"


def compare(stock, day, left, right):
    """Pure strict-grid/field comparison; reports mismatches, never values."""
    I.require(len(left) == len(right) == 241,
              "OVERLAP_INCOMPLETE_241_SOURCE")
    defects = Counter()
    for i, ((hour, minute), a, b) in enumerate(zip(I.GRID, left, right)):
        expected = int(datetime.fromisoformat(day).replace(
            hour=hour, minute=minute, tzinfo=CN).timestamp() * 1000)
        for row in (a, b):
            I.require(row.get("ts") == expected
                      and row.get("symbol") == stock,
                      "OVERLAP_TIMESTAMP_SYMBOL_GRID_MISMATCH")
            I.require(all(
                type(row.get(name)) in (int, float)
                and math.isfinite(float(row[name])) for name in FIELDS),
                "OVERLAP_NONFINITE_FIELD")
        for name in FIELDS:
            rel, absolute = TOL[name]
            if not math.isclose(float(a[name]), float(b[name]),
                                rel_tol=rel, abs_tol=absolute):
                defects[name] += 1
    return {name: defects[name] for name in FIELDS}


def _days(table, symbol, month):
    """Bounded one stock-source chunk; verify one complete 241 grid per day."""
    import local_layout as L
    result = defaultdict(list)
    for row in table.to_pylist():
        key = L.normal_symbol(row["symbol"])
        I.require(key == symbol, "OVERLAP_SOURCE_STOCK_WRONG")
        day = L.market_ts_day(row["ts"]).isoformat()
        I.require(day.startswith(month), "OVERLAP_SOURCE_MONTH_WRONG")
        result[day].append({**row, "symbol": key})
    for day, part in result.items():
        I.require(len(part) == 241, "OVERLAP_SOURCE_241_GRID_INCOMPLETE")
        part.sort(key=lambda r: r["ts"])
        # Use identical rows with the pure core comparison to validate both
        # time keys and every scalar without trusting receipt row counts.
        compare(symbol, day, part, part)
    return result


def _bridge(root, stage, symbol, month, *, plan=None):
    import local_layout as L
    import qmt_1m_private_month_bridge as B
    import pyarrow.parquet as pq
    # I.pinned_bridge_sources independently pins BOTH source month SHA files,
    # authenticates plans and immutable receipt identity.
    plan = plan if plan is not None else B.resolve(root, stage, progress=lambda _: None)
    file = Path(stage) / B.TARGET / (month + ".parquet")
    receipt = B._json(file.with_suffix(".receipt.json"))
    I.require(receipt.get("identity_sha256") == plan["identity_sha256"],
              "OVERLAP_PINNED_BRIDGE_IDENTITY_CHANGED")
    expected_sha = {
        "2026-10": "ec6c8bb53f15ab885b122e0a15b43d39c41169ddfbf4cc4066561202c43753e0",
        "2026-11": "d942d8036841fe6053ec49fbdf66d2229bcd07303b5a2de7f08aa5a0c509abc0"
    }
    # Full digest and expected shape before reading selected group.
    I.require(file.is_file() and not file.is_symlink()
              and L.hash_file(file) == expected_sha[month]
              and receipt.get("sha256") == expected_sha[month],
              "OVERLAP_PINNED_MONTH_SHA_CHANGED")
    from qmt_1m_private_month_bridge import _arrow_digest
    output = {}
    reader = pq.ParquetFile(file)
    try:
        I.require(reader.schema_arrow == B.P.PRIVATE_SCHEMA
                  and reader.num_row_groups == len(receipt["groups"]),
                  "OVERLAP_PINNED_ROWGROUP_INVENTORY_CHANGED")
        for index, group in enumerate(receipt["groups"]):
            if group.get("symbol") != symbol:
                continue
            table = reader.read_row_group(index)
            I.require(table.num_rows == group["rows"]
                      and _arrow_digest(table) == group["arrow_sha256"],
                      "OVERLAP_PINNED_ROWGROUP_CONTENT_CHANGED")
            for day, part in _days(table, symbol, month).items():
                I.require(day not in output,
                          "OVERLAP_PINNED_STOCKDAY_SOURCE_CONFLICT")
                output[day] = part
    finally:
        reader.close()
    I.require(L.hash_file(file) == expected_sha[month],
              "OVERLAP_PINNED_MONTH_CHANGED_DURING_READ")
    return output


def _overlay(root, work, symbol, month, *, calibration=None):
    import local_layout as L
    import qmt_backtest_bulk_private as B
    import qmt_backtest_calibrated_overlay as O
    from qmt_1m_pipeline import PRIVATE_SCHEMA
    import pyarrow.parquet as pq
    work = B.check_work(work)
    cal, cal_sha = (calibration if calibration is not None
                    else O.load_cal(root, work))
    folder = work / "overlay" / "1min"
    I.require(folder.is_dir() and not folder.is_symlink(),
              "OVERLAP_BULK_OVERLAY_DIRECTORY_MISSING")
    code = symbol[2:] + "." + symbol[:2]
    shards = sorted(folder.glob("*-" + code.replace(".", "_") + ".receipt.json"))
    output = {}
    for receipt_path in shards:
        receipt = O._load(receipt_path)
        days = receipt.get("accepted_days")
        if not days or not any(day.startswith(month) for day in days):
            continue
        I.require(receipt.get("format") == O.FORMAT
                  and receipt.get("status") == "CALIBRATED_ANCHOR_CATEGORY_ONLY"
                  and receipt.get("stock") == code
                  and receipt.get("period") == "1min"
                  and receipt.get("calibration_sha256") == cal_sha
                  and receipt.get("native_0930_preserved") is True
                  and receipt.get("market_files_written") is False
                  and type(days) is list and days == sorted(set(days))
                  and receipt.get("rows") == len(days) * 241,
                  "OVERLAP_BULK_RECEIPT_IDENTITY_INVALID")
        path = receipt_path.with_name(
            receipt_path.name.replace(".receipt.json", ".parquet"))
        I.require(path.is_file() and not path.is_symlink()
                  and B.sha_file(path) == receipt.get("sha256"),
                  "OVERLAP_BULK_SOURCE_SHA_CHANGED")
        table = pq.read_table(path)
        I.require(table.schema == PRIVATE_SCHEMA
                  and table.num_rows == receipt["rows"],
                  "OVERLAP_BULK_SOURCE_SCHEMA_CHANGED")
        # Cross-month shards are rare but still require every date verified.
        by_month = defaultdict(list)
        for row in table.to_pylist():
            by_month[L.market_ts_day(row["ts"]).strftime("%Y-%m")].append(row)
        observed = []
        for mon, rows in by_month.items():
            part = _days(table=__table(rows, PRIVATE_SCHEMA), symbol=symbol,
                         month=mon)
            observed.extend(part)
            if mon == month:
                for day, data in part.items():
                    I.require(day not in output,
                              "OVERLAP_BULK_DUPLICATE_STOCKDAY_SOURCE")
                    output[day] = data
        I.require(sorted(observed) == days,
                  "OVERLAP_BULK_SOURCE_DAYS_DIFFER_FROM_RECEIPT")
        I.require(B.sha_file(path) == receipt["sha256"],
                  "OVERLAP_BULK_SOURCE_CHANGED_DURING_READ")
    return output


def __table(rows, schema):
    import pyarrow as pa
    return pa.Table.from_pylist(rows, schema=schema)


def select_overlap_dates(original, candidate, per_stock_limit):
    """Prevent pilot bias toward the first anchor: cap EACH stock per month."""
    I.require(type(per_stock_limit) is int and per_stock_limit >= 0,
              "OVERLAP_INVALID_LIMIT")
    shared = sorted(set(original) & set(candidate))
    return shared if per_stock_limit == 0 else shared[:per_stock_limit]


def run(root, stage, bulk_work, symbols, max_stockdays=12):
    import local_layout as L
    import qmt_backtest_bulk_private as B
    I.require(type(max_stockdays) is int and max_stockdays >= 0,
              "OVERLAP_INVALID_LIMIT")
    codes = [B.normal_stock(item) for item in symbols]
    I.require(codes and len(codes) == len(set(codes)),
              "OVERLAP_STOCK_SELECTION_INVALID")
    import qmt_1m_private_month_bridge as Q
    import qmt_backtest_calibrated_overlay as O
    plan = Q.resolve(root, stage, progress=lambda _: None)
    calibration = O.load_cal(root, bulk_work)
    planned = 0
    compared = 0
    mismatch_stockdays = 0
    defects = Counter()
    by_month = {}
    for month in I.MONTHS:
        results = []
        for code in codes:
            symbol = L.normal_symbol(code)
            original = _bridge(root, stage, symbol, month, plan=plan)
            candidate = _overlay(root, bulk_work, symbol, month,
                                 calibration=calibration)
            shared = sorted(set(original) & set(candidate))
            for day in select_overlap_dates(original, candidate, max_stockdays):
                report = compare(symbol, day, original[day], candidate[day])
                compared += 1
                if any(report.values()):
                    mismatch_stockdays += 1
                defects.update(report)
                results.append({"day": day, "stock": symbol,
                                "mismatched_minute_bars": report,
                                "all_six_fields_match_within_strict_tolerance":
                                    not any(report.values())})
            planned += len(shared)
        by_month[month] = {"stockdays_compared": len(results),
                           "stockdays_with_any_mismatch": sum(
                               any(x["mismatched_minute_bars"].values())
                               for x in results),
                           "sampled_details": results[:12]}
    I.require(compared > 0, "OVERLAP_NO_SHARED_241_STOCKDAYS")
    return {"format": FORMAT,
            "status": "OVERLAP_VALUES_DIAGNOSTIC_ONLY",
            "scope": "SELECTED_STOCKS_AND_PER_STOCK_PER_MONTH_BOUNDED_DAYS",
            "selected_stocks": codes,
            "max_stockdays_per_stock_per_month": max_stockdays,
            "stockdays_compared": compared,
            "selected_shared_stockdays_seen": planned,
            "stockdays_with_any_mismatch": mismatch_stockdays,
            "mismatched_minute_bars_per_field": dict(defects),
            "monthly_samples": by_month,
            "evidence_only_not_independent_official_day": True,
            "physical_month_replacement_authorized": False,
            "market_files_written": False, "qmt_history_download_called": False,
            "market_task_changed": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("D:/stock"))
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--bulk-work", type=Path, required=True)
    parser.add_argument("--stocks", default="600000.SH,000001.SZ,688001.SH")
    parser.add_argument("--max-stockdays", type=int, default=12,
                        help="Maximum overlap stockdays PER STOCK PER MONTH; 0 means all selected")
    args = parser.parse_args(argv)
    try:
        doc = run(args.root, args.stage, args.bulk_work,
                  args.stocks.split(","), max_stockdays=args.max_stockdays)
        print("PAID_241_OVERLAP_AUDIT=" +
              json.dumps(doc, ensure_ascii=False, sort_keys=True), flush=True)
        return 0
    except Exception as exc:
        print("PAID_241_OVERLAP_AUDIT_REVIEW_REQUIRED=" + json.dumps({
            "reason": type(exc).__name__ + ": " + str(exc)[:220],
            "market_files_written": False, "market_task_changed": False,
        }, ensure_ascii=False, sort_keys=True), flush=True)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
