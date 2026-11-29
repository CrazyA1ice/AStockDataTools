#!/usr/bin/env python3
"""Read-only exact stock-day membership comparison: 2026-11 legacy 240 v local DAT.

Verify original physical month SHA, ledger DAILY source IDs and all nine
physical daily SHA receipts BEFORE QMT native DAT scanning. Stream Parquet
ts/symbol only, audit each 240-row stock's unique minute labels, then
compare with the separately SHA-checked native DAT clock census.

No 241 values are synthesized, calibrated, copied, saved, or committed.
No market writes, SDK history downloads, tick access or GUI task changes.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re

import pyarrow.parquet as pq

import census_paid241_nov_native_dat_readonly as C
import local_layout as L
import market_month_storage as S
import probe_paid241_nov_missing_native_cache_readonly as A


FORMAT = "astock_nov_legacy_240_vs_native_dat_241_stockday_membership_readonly_v1"
MONTH = "2026-11"
YEAR_MONTH = (2026, 11)
DAY_EPOCH = date(1970, 1, 1)
DAILY_ID = re.compile(r"DAILY:(2026-11-[0-9]{2}):([0-9a-f]{64})")
SYMBOL = re.compile(r"(SH|SZ)[0-9]{6}")
ROWS_PER_STOCK = 240
DAY_MS = 86_400_000
CN_MS = 28_800_000
MINUTE_MS = 60_000
NATIVE_EXACT = "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED"


def _ensure(condition, code):
    if not condition:
        raise ValueError(code)


def _load_ledger(root, workspace):
    root = Path(root)
    workspace = Path(workspace)
    _ensure(workspace.is_dir() and not workspace.is_symlink(),
            "RECONCILE_LEGACY_WORKSPACE_INVALID")
    _ensure(not (workspace / "daily").is_symlink(),
            "RECONCILE_DAILY_DIRECTORY_LINKED")
    state = S.state_for(root, workspace=workspace)
    old = state["periods"]["1min"].get(MONTH)
    _ensure(isinstance(old, dict) and type(old.get("days")) is list
            and type(old.get("sources")) is list
            and type(old.get("sha256")) is str,
            "RECONCILE_LEGACY_MONTH_LEDGER_INVALID")
    _ensure(old.get("minute_grid_contract") != S.PAID_241_CONTRACT,
            "RECONCILE_LEGACY_MONTH_NOT_240")
    expected = {d.isoformat() for d in A.DAYS}
    _ensure(expected.issubset(set(old["days"])),
            "RECONCILE_LEGACY_DATES_UNREGISTERED")
    target = S.target_path(root, MONTH)
    _ensure(target.is_file() and not target.is_symlink()
            and L.hash_file(target) == old["sha256"],
            "RECONCILE_LEGACY_MONTH_SHA_CHANGED")
    ids = {}
    for source in old["sources"]:
        if type(source) is not str:
            raise ValueError("RECONCILE_LEGACY_SOURCE_ID_INVALID")
        if not source.startswith("DAILY:"):
            continue
        m = DAILY_ID.fullmatch(source)
        if not m:
            raise ValueError("RECONCILE_LEGACY_SOURCE_ID_INVALID")
        d, sha = m.groups()
        if d in ids:
            raise ValueError("RECONCILE_DUPLICATE_LEGACY_SOURCE_ID")
        ids[d] = sha
    _ensure(expected.issubset(ids), "RECONCILE_MISSING_LEGACY_DAILY_SOURCE_ID")
    return old, ids, target


def _stock_keys(day, workspace, expected_sha):
    """Streaming ts/symbol-only; per-symbol 1440-bit clock occupancy."""
    root = Path(workspace) / "daily"
    _ensure(root.is_dir() and not root.is_symlink(),
            "RECONCILE_DAILY_DIRECTORY_INVALID")
    file = root / (day + ".parquet")
    receipt = root / (day + ".json")
    _ensure(file.is_file() and not file.is_symlink()
            and receipt.is_file() and not receipt.is_symlink(),
            "RECONCILE_LEGACY_DAILY_FILE_MISSING")
    doc = S._json(receipt)
    _ensure(doc.get("format") == "one_command_qmt_market_update_v1"
            and doc.get("date") == day
            and doc.get("minute_grid_contract") is None
            and doc.get("sha256") == expected_sha
            and type(doc.get("rows")) is int
            and type(doc.get("stock_days_accepted")) is int
            and doc["rows"] > 0 and doc["stock_days_accepted"] > 0
            and doc["rows"] == doc["stock_days_accepted"] * ROWS_PER_STOCK,
            "RECONCILE_LEGACY_DAILY_RECEIPT_INVALID")
    _ensure(L.hash_file(file) == expected_sha,
            "RECONCILE_LEGACY_DAILY_SHA_CHANGED")
    owner_day_id = (date.fromisoformat(day) - DAY_EPOCH).days
    counter = Counter()
    clock_bits = {}
    total = 0
    pf = pq.ParquetFile(file)
    try:
        _ensure(pf.schema_arrow == S.SCHEMA
                and pf.metadata.num_rows == doc["rows"],
                "RECONCILE_LEGACY_DAILY_FOOTER_INVALID")
        for batch in pf.iter_batches(batch_size=65536, columns=["ts", "symbol"],
                                     use_threads=False):
            stamps = batch.column(0)
            symbols = batch.column(1)
            _ensure(stamps.null_count == 0 and symbols.null_count == 0,
                    "RECONCILE_LEGACY_NULL_STOCKDAY_KEY")
            for stamp, raw_code in zip(stamps.to_pylist(),
                                       symbols.to_pylist()):
                _ensure(type(stamp) is int and type(raw_code) is str,
                        "RECONCILE_LEGACY_KEY_TYPE_INVALID")
                symbol = L.normal_symbol(raw_code)
                _ensure(bool(SYMBOL.fullmatch(symbol)),
                        "RECONCILE_LEGACY_STOCK_CODE_INVALID")
                local_ms = stamp + CN_MS
                _ensure(local_ms // DAY_MS == owner_day_id
                        and local_ms % MINUTE_MS == 0,
                        "RECONCILE_LEGACY_MINUTE_KEY_INVALID")
                minute = (local_ms % DAY_MS) // MINUTE_MS
                mask = 1 << minute
                prior = clock_bits.get(symbol, 0)
                _ensure(not prior & mask,
                        "RECONCILE_LEGACY_DUPLICATE_STOCK_MINUTE")
                clock_bits[symbol] = prior | mask
                counter[symbol] += 1
                total += 1
    finally:
        pf.close()
    _ensure(total == doc["rows"]
            and len(counter) == doc["stock_days_accepted"]
            and all(n == ROWS_PER_STOCK for n in counter.values()),
            "RECONCILE_LEGACY_240_ROW_COUNT_DRIFT")
    _ensure(L.hash_file(file) == expected_sha,
            "RECONCILE_LEGACY_DAILY_SHA_CHANGED")
    return set(counter), doc["rows"]


def load_legacy_days(root, workspace):
    old, ids, target = _load_ledger(root, workspace)
    stocks_by_day = {}
    rows = 0
    for day in A.DAYS:
        keyset, day_rows = _stock_keys(day.isoformat(), workspace,
                                       ids[day.isoformat()])
        stocks_by_day[day.isoformat()] = keyset
        rows += day_rows
    _ensure(L.hash_file(target) == old["sha256"],
            "RECONCILE_LEGACY_MONTH_SHA_CHANGED")
    return stocks_by_day, rows, old["sha256"]



def verify_legacy_snapshot_unchanged(root, workspace, expected_month_sha):
    """Before reporting, re-pin physical month + nine original daily SHA IDs."""
    old, ids, target = _load_ledger(root, workspace)
    _ensure(old["sha256"] == expected_month_sha,
            "RECONCILE_LEGACY_MONTH_SHA_CHANGED")
    for day in A.DAYS:
        key = day.isoformat()
        source = Path(workspace) / "daily" / (key + ".parquet")
        receipt = Path(workspace) / "daily" / (key + ".json")
        _ensure(source.is_file() and not source.is_symlink()
                and receipt.is_file() and not receipt.is_symlink(),
                "RECONCILE_LEGACY_DAILY_FILE_MISSING")
        meta = S._json(receipt)
        _ensure(meta.get("sha256") == ids[key]
                and meta.get("date") == key
                and L.hash_file(source) == ids[key],
                "RECONCILE_LEGACY_DAILY_SHA_CHANGED")
    _ensure(L.hash_file(target) == expected_month_sha,
            "RECONCILE_LEGACY_MONTH_SHA_CHANGED")
    return True


def run(root, workspace, data_dir, *, reader=None, max_stocks=0, progress=print):
    """Full DAT scope (max_stocks=0) required for exact 9-day stock coverage.

    A small sample is allowed for testing but never yields full stock-days
    coverage; sampled counts are a LOWER BOUND on native DAT accessibility.
    """
    legacy, old_rows, month_sha = load_legacy_days(root, workspace)
    observations = {}
    def record_stock(code, item):
        _ensure(code not in observations, "RECONCILE_DUPLICATE_NATIVE_STOCK")
        if item["days"]:
            observations[code] = {
                d["day"]: (d["grid_status"], d) for d in item["days"]}
        else:
            observations[code] = {d.isoformat(): (item["read_status"], None)
                                  for d in A.DAYS}
    census = C.run(data_dir, max_stocks=max_stocks, reader=reader,
                   detail_limit=0, on_stock=record_stock,
                   progress=lambda line: progress(line)
                   if line.startswith("QMT_PAID241_DAT_SAMPLE_PROGRESS=") else None)
    per_day = {}
    total_legacy = 0
    total_exact = 0
    total_missing_dat = 0
    for day, expected in sorted(legacy.items()):
        counters = Counter()
        suffix169 = 0
        unusual_1113 = []
        for symbol in expected:
            code = symbol[2:] + "." + symbol[:2]
            state = observations.get(code)
            if state is None:
                counters["NO_CHECKED_DAT_FOR_LEGACY_STOCKDAY"] += 1
                total_missing_dat += 1
            else:
                label, row = state[day]
                counters[label] += 1
                if day == "2026-11-13" and row is not None:
                    if (row["bars"] == 169
                            and row["observed_grid_is_strict_suffix"]
                            and row["missing_official_grid_bars"] == 72):
                        suffix169 += 1
                    elif (label == "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED"
                          and len(unusual_1113) < 12):
                        # Clock-only witness for the six non-suffix sources;
                        # never print their OHLCVA, and never infer a 09:30.
                        unusual_1113.append({
                            "stock": code, "bars": row.get("bars"),
                            "first_minute_label": row.get("first_minute_label"),
                            "last_minute_label": row.get("last_minute_label"),
                            "missing_official_grid_bars":
                                row.get("missing_official_grid_bars"),
                            "missing_official_grid_intervals":
                                row.get("missing_official_grid_intervals", []),
                            "offgrid_bars": row.get("offgrid_bars"),
                            "observed_grid_is_strict_suffix":
                                row.get("observed_grid_is_strict_suffix"),
                        })
        expected_count = len(expected)
        _ensure(sum(counters.values()) == expected_count,
                "RECONCILE_STOCKDAY_COUNT_DRIFT")
        exact = counters[NATIVE_EXACT]
        total_legacy += expected_count
        total_exact += exact
        per_day[day] = {
            "legacy_240_accepted_stockdays": expected_count,
            "native_dat_grid_status_of_legacy_stocks": dict(sorted(counters.items())),
            "legacy_stockdays_with_exact_241_native_clock_only": exact,
            "legacy_stockdays_with_169_strict_suffix": suffix169,
            "legacy_nov13_non_suffix_partial_count":
                (counters["NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED"]
                 - suffix169 if day == "2026-11-13" else 0),
            "legacy_nov13_non_suffix_partial_examples":
                sorted(unusual_1113, key=lambda item: item["stock"]),
            "legacy_stockdays_not_yet_exact_native_241": expected_count-exact,
            "stockday_ohlcva_or_daily_official_certified": False,
        }
    verify_legacy_snapshot_unchanged(root, workspace, month_sha)
    report = {
        "format": FORMAT,
        "status": "LEGACY_STOCKDAY_TO_NATIVE_DAT_CLOCK_ONLY_RECONCILIATION",
        "legacy_240_month_sha256": month_sha,
        "legacy_240_nine_daily_source_sha_verified": True,
        "legacy_ledger_and_daily_snapshots_stable_after_native_scan": True,
        "legacy_240_nine_day_rows": old_rows,
        "legacy_240_stock_days": total_legacy,
        "native_dat_files_checked": census["stock_count_checked"],
        "native_dat_stock_sampling": census["stock_sampling"],
        "all_native_dat_files_scanned": census["stock_sampling"] ==
                                        "FULL_LOCAL_DAT_UNIVERSE",
        "per_date": per_day,
        "legacy_stockdays_with_exact_native_241_grid_only": total_exact,
        "legacy_stockdays_without_checked_DAT": total_missing_dat,
        "legacy_stockdays_not_yet_native_241": total_legacy-total_exact,
        "full_month_source_values_certified": False,
        "official_day_ohlcva_verified": False,
        "purchased_241_semantics_verified": False,
        "market_files_written": False,
        "qmt_download_called": False,
        "legacy_month_replacement_authorized": False,
    }
    progress("QMT_PAID241_LEGACY_NATIVE_COVERAGE_READONLY_SUMMARY=" +
             json.dumps(report, ensure_ascii=False, sort_keys=True))
    return report


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--workspace", type=Path, required=True)
    cli.add_argument("--data-dir", type=Path, required=True)
    cli.add_argument("--max-stocks", type=int, default=0,
                     help="0=all local DAT; use a positive sample size only for testing")
    args = cli.parse_args(argv)
    try:
        run(args.root, args.workspace, args.data_dir,
            max_stocks=args.max_stocks)
        return 0
    except Exception as exc:
        known = frozenset({
            "RECONCILE_LEGACY_WORKSPACE_INVALID",
            "RECONCILE_DAILY_DIRECTORY_LINKED",
            "RECONCILE_LEGACY_MONTH_LEDGER_INVALID",
            "RECONCILE_LEGACY_MONTH_NOT_240",
            "RECONCILE_LEGACY_DATES_UNREGISTERED",
            "RECONCILE_LEGACY_MONTH_SHA_CHANGED",
            "RECONCILE_LEGACY_SOURCE_ID_INVALID",
            "RECONCILE_DUPLICATE_LEGACY_SOURCE_ID",
            "RECONCILE_MISSING_LEGACY_DAILY_SOURCE_ID",
            "RECONCILE_DAILY_DIRECTORY_INVALID",
            "RECONCILE_LEGACY_DAILY_FILE_MISSING",
            "RECONCILE_LEGACY_DAILY_RECEIPT_INVALID",
            "RECONCILE_LEGACY_DAILY_SHA_CHANGED",
            "RECONCILE_LEGACY_DAILY_FOOTER_INVALID",
            "RECONCILE_LEGACY_NULL_STOCKDAY_KEY",
            "RECONCILE_LEGACY_KEY_TYPE_INVALID",
            "RECONCILE_LEGACY_STOCK_CODE_INVALID",
            "RECONCILE_LEGACY_MINUTE_KEY_INVALID",
            "RECONCILE_LEGACY_DUPLICATE_STOCK_MINUTE",
            "RECONCILE_LEGACY_240_ROW_COUNT_DRIFT",
            "RECONCILE_DUPLICATE_NATIVE_STOCK",
            "RECONCILE_STOCKDAY_COUNT_DRIFT",
        })
        value = str(exc)
        print(json.dumps({
            "status": "QMT_PAID241_LEGACY_NATIVE_COVERAGE_REVIEW_REQUIRED",
            "failure_code": value if type(exc) is ValueError and value in known
                            else "RECONCILE_UNKNOWN_ERROR_REVIEW_REQUIRED",
            "exception_type": type(exc).__name__,
            "market_files_written": False,
            "legacy_month_replacement_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
