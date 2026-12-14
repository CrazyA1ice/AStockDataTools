#!/usr/bin/env python3
"""Streamed month append and crash-safe ledger for local canonical Parquet.

No global 2011+ history scan. Only the month being changed is read.
Canonical schema is ts:int64, symbol:string, OHLCVA:float64.
"""
from __future__ import annotations
from collections import Counter
from datetime import date, timedelta, datetime
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

import local_layout as L
from live_sync import WORK
import qmt_1m_private_month_bridge as B

FORMAT = "one_command_market_parquet_incremental_v1"
STATE_DIR = WORK / "market_update"
STATE_FILE = STATE_DIR / "commits.json"
CN_MS = 28800000
DAY_MS = 86400000
BATCH = 65536
SCHEMA = B.P.PRIVATE_SCHEMA
FIELDS = ("open", "high", "low", "close", "volume", "amount")
PAID_241_CONTRACT = "purchased_241_opening_plus_240_end_v2"

# Historical October is immutable apart from the separately journaled repair.
# The five physically preserved 240 stock-days do NOT satisfy strict v2.
PAID_241_OCT_EXCEPTION_CONTRACT = "purchased_241_oct2026_five_legacy_240_exceptions_v1"
OCT_LEGACY_EXCEPTIONS = (
    ("2026-10-08", "BJ920088"),
    ("2026-10-08", "SZ301139"),
    ("2026-10-09", "SZ301139"),
    ("2026-10-12", "SZ301139"),
    ("2026-10-13", "SZ301139"),
)
OCT_REPAIR_SOURCE_SHA = "f774b5f9c20086a949cf4271c5417229dc02a03ca3eaab91a147c0023bd98837"
OCT_PRE_REPAIR_SHA = "ca56f61861136577c18de7ad8ad2caa0c32d8f2bf171c08fe7d049bd980e3b48"


# One owner-verified append to the sealed October mixed-grid month.
# This is not a general exception to the strict 241-row ingestion contract.
OCT_EXACT_APPEND_BASE_SHA = "f277514b55f307963d4fb4c4d45d73f9447f3cfcb9d31274a7558ed5459b5c5d"
OCT_EXACT_APPEND_NEW_SHA = "f6c2a900ac9938645dc4669f663f1f0427b2bcb55822023678e689f35b117348"
OCT_EXACT_APPEND_PATCH_SHA = "cbce0de1994d94bc7d99d2c5b7ed3db65eee617d55e02611e19c999ba0da8bc5"
OCT_EXACT_APPEND_STOCKDAYS = 4163

# Second owner-verified historical append; not an open-ended exception.
OCT_NARROW_NEW_SHA="c3dfae43bef18052a496ef121cd5bdc8c4b1917266f86e63f1d81b691b61cb94"
OCT_NARROW_PATCH_SHA="38e5183c9bae028a20677195d4db328c22e1d4b33e4b1f51f9cc1570c211fa36"

OCT_STRICT_RESIDUAL_NEW_SHA="6fe924bac6365c1578d851f0c860ab9a90e5e626b1caaa8438dd1a0a50dfae9d"
OCT_STRICT_RESIDUAL_PATCH_SHA="f11171be8c9442ebacf16043b7ccb90f953060ad7dfe2e633bef112c52ce56df"

def accepted_historical_contract(month, entry):
    """Admit only the original October seal or its three exact pinned appends."""
    if not isinstance(entry, dict):
        return False
    if entry.get("minute_grid_contract") == PAID_241_CONTRACT:
        return True
    if not (month == "2026-10"
            and entry.get("minute_grid_contract") == PAID_241_OCT_EXCEPTION_CONTRACT
            and entry.get("legacy_240_exceptions") == [list(k) for k in OCT_LEGACY_EXCEPTIONS]
            and entry.get("previous_sha256") == OCT_PRE_REPAIR_SHA
            and "PAID241_REPAIR:"+OCT_REPAIR_SOURCE_SHA in entry.get("sources", [])):
        return False
    if "october_exact_append" not in entry:
        return ("october_narrow_open_append" not in entry
                and "october_strict_residual_append" not in entry
                and entry.get("native_241_stockdays") == 89975
                and entry.get("rows") == 21685175)
    proof=entry["october_exact_append"]
    first_ok = (isinstance(proof,dict)
            and proof.get("format")=="october_exact_append_v1"
            and proof.get("base_sha256")==OCT_EXACT_APPEND_BASE_SHA
            and proof.get("new_sha256")==OCT_EXACT_APPEND_NEW_SHA
            and proof.get("patch_receipt_sha256")==OCT_EXACT_APPEND_PATCH_SHA
            and proof.get("stockdays")==OCT_EXACT_APPEND_STOCKDAYS
            and isinstance(proof.get("backup"),str) and bool(proof["backup"])
            and "EXACT_GAP_APPEND:"+OCT_EXACT_APPEND_PATCH_SHA in entry.get("sources",[])
            )


    if not first_ok:
        return False
    if "october_narrow_open_append" not in entry:
        return ("october_strict_residual_append" not in entry
                and entry.get("sha256")==OCT_EXACT_APPEND_NEW_SHA
                and entry.get("native_241_stockdays")==94138
                and entry.get("rows")==22688458)
    second=entry["october_narrow_open_append"]
    second_ok = (isinstance(second,dict)
            and second.get("format")=="october_narrow_open_append_v1"
            and second.get("base_sha256")==OCT_EXACT_APPEND_NEW_SHA
            and second.get("new_sha256")==OCT_NARROW_NEW_SHA
            and second.get("patch_receipt_sha256")==OCT_NARROW_PATCH_SHA
            and second.get("stockdays")==135
            and isinstance(second.get("backup"),str) and bool(second["backup"])
            and "EXACT_GAP_APPEND:"+OCT_NARROW_PATCH_SHA in entry.get("sources",[]))
    if not second_ok:
        return False
    if "october_strict_residual_append" not in entry:
        return (entry.get("sha256")==OCT_NARROW_NEW_SHA
                and entry.get("native_241_stockdays")==94273
                and entry.get("rows")==22720993)
    third=entry["october_strict_residual_append"]
    return (isinstance(third,dict)
            and third.get("format")=="october_strict_residual_append_v1"
            and third.get("base_sha256")==OCT_NARROW_NEW_SHA
            and third.get("new_sha256")==entry.get("sha256")==OCT_STRICT_RESIDUAL_NEW_SHA
            and third.get("patch_receipt_sha256")==OCT_STRICT_RESIDUAL_PATCH_SHA
            and third.get("stockdays")==35
            and isinstance(third.get("backup"),str) and bool(third["backup"])
            and "EXACT_GAP_APPEND:"+OCT_STRICT_RESIDUAL_PATCH_SHA in entry.get("sources",[])
            and entry.get("native_241_stockdays")==94308
            and entry.get("rows")==22729428)


def _json(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing/redirected updater receipt " + str(path))
    return json.loads(path.read_bytes())


def _save(path, payload):
    path = Path(path)
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Linked updater state or journal")
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(path.suffix + ".part")
    if scratch.is_symlink():
        raise ValueError("Linked updater temp state")
    if scratch.exists():
        scratch.unlink()
    with scratch.open("xb") as out:
        out.write(B.P.canonical(payload))
        out.flush()
        os.fsync(out.fileno())
    os.replace(scratch, path)


def state_for(root, *, workspace=STATE_DIR):
    state = Path(workspace) / "commits.json"
    if not state.exists():
        return {"format": FORMAT,
                "canonical_storage_root": str(L.storage_root(root).resolve()),
                "periods": {"1min": {}},
                "status": "INCREMENTAL_WRITER_ONLY"}
    doc = _json(state)
    if (doc.get("format") != FORMAT
            or doc.get("canonical_storage_root") != str(L.storage_root(root).resolve())
            or not isinstance(doc.get("periods", {}).get("1min"), dict)):
        raise ValueError("Market updater ledger identity changed")
    return doc


def target_path(root, month):
    import re
    if re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", month) is None:
        raise ValueError("Invalid month target: " + str(month))
    year = int(month[:4])
    active_year = datetime.now(L.UTC8).year
    if year not in (active_year, active_year - 1):
        raise ValueError("Automated minute updates support only current/prior calendar year")
    market = L.storage_root(root) / "1min"
    if market.is_symlink():
        raise ValueError("Linked market minute folder")
    annual = market / (str(year) + ".parquet")
    if annual.exists() or annual.is_symlink():
        raise ValueError("Annual 1min Parquet exists; cannot also update monthly file")
    output = market / (month + ".parquet")
    if output.is_symlink():
        raise ValueError("Linked target 1min month")
    return output


def _original_symbol_style(root, month):
    """Detect vendor code spelling from a tiny prior physical-minute sample."""
    directory = L.storage_root(root) / "1min"
    prior = sorted(p for p in directory.glob("20??-??.parquet")
                   if p.name[:7] < month and not p.is_symlink())
    if not prior:
        return "prefix"
    reader = pq.ParquetFile(prior[-1])
    try:
        L.validate_schema(reader.schema_arrow)
        chunks = reader.iter_batches(batch_size=4096,
                                     columns=["symbol"], use_threads=False)
        sample = next(chunks, None)
    finally:
        reader.close()
    if sample is None:
        raise ValueError("Cannot detect previous purchased 1minute code convention")
    return L.symbol_style(pa.Table.from_batches([sample]))


def _daily_group_rows(table):
    ts = table["ts"].to_numpy(zero_copy_only=False)
    days = np.unique((ts + CN_MS) // DAY_MS)
    epoch = date(1970, 1, 1)
    return [str(epoch + timedelta(days=int(n))) for n in days]


def _canonical(source):
    """Convert source's vendor symbols to existing canonical prefixed style."""
    L.validate_schema(source.schema)
    if source.num_rows == 0:
        return pa.Table.from_batches([], schema=SCHEMA)
    names = [L.normal_symbol(sym) for sym in source["symbol"].to_pylist()]
    columns = [source["ts"].cast(pa.int64()), pa.array(names, type=pa.string())]
    columns.extend(source[field].cast(pa.float64()) for field in FIELDS)
    result = pa.Table.from_arrays(columns, schema=SCHEMA)
    if any(pc.any(pc.is_null(c)).as_py() for c in result.columns):
        raise ValueError("Null market source column")
    return result


def _fold_241_day(day_rows, offset_ms, month):
    """Fold genuine 09:30 auction trade into the first regular 09:31 bar.

    Native QMT and purchased 1m both retain 241 original labels. This
    240 END-interval fold is ONLY a legacy TDX/higher-period calculation
    view, never the new physical 1minute store. Unlike the earlier
    assumption that 09:30 always has zero volume/amount, use its evidence:
    positive volume AND amount are merged, zero/zero is placeholder,
    mismatched zero-ness is quarantined. All source rows remain preserved
    in their immutable private Parquet/receipts.
    """
    if len(day_rows) != 241:
        raise ValueError("QMT native day does not have exactly 241 bars")
    day = L.market_ts_day(int(day_rows[0]["ts"])-int(offset_ms))
    if day.strftime("%Y-%m") != month:
        raise ValueError("QMT private source day outside requested month")
    minute_grid = [h*60 + m for h, m in sorted(B.P.GRID)]
    actual = [((int(row["ts"]) + CN_MS - int(offset_ms)) // 60000) % 1440
              for row in day_rows]
    if actual != minute_grid:
        raise ValueError("QMT native original 241-minute grid differs on " +
                         day.isoformat() + " " + str(day_rows[0]["symbol"]))
    if any(L.market_ts_day(int(row["ts"])-int(offset_ms)) != day
           for row in day_rows):
        raise ValueError("QMT native minute crosses stock/day boundary")
    if any(not math.isfinite(float(row[field])) or float(row[field]) < 0
           for row in day_rows for field in ("volume", "amount")):
        raise ValueError("Non-finite or negative QMT minute volume/amount")
    for index, row in enumerate(day_rows):
        v_check, a_check = float(row["volume"]), float(row["amount"])
        if (v_check > 0) != (a_check > 0):
            label = f"{actual[index] // 60:02}:{actual[index] % 60:02}"
            raise ValueError("QMT original 1min has unpaired volume/amount: " +
                             str(day) + " " + str(row["symbol"]) +
                             " native_label=" + label +
                             " volume=" + str(v_check) +
                             " amount=" + str(a_check))
    auction, first_regular = day_rows[:2]
    v = float(auction["volume"])
    a = float(auction["amount"])
    if (v > 0) != (a > 0):
        raise ValueError("QMT 09:30 has unpaired volume/amount on " +
                         day.isoformat() + " " + str(auction["symbol"]) +
                         " volume=" + str(v) + " amount=" + str(a))
    adjusted = [r.copy() for r in day_rows[1:]]
    kind = "ZERO_PLACEHOLDER"
    if v > 0:
        kind = "REAL_AUCTION_FOLDED_TO_0931"
        regular = adjusted[0]
        # Keep exact auction opening price, the combined OHLC range and the
        # end of the 09:31 interval; preserve all traded quantity/value.
        regular["open"] = float(auction["open"])
        regular["high"] = max(float(auction["high"]), float(regular["high"]))
        regular["low"] = min(float(auction["low"]), float(regular["low"]))
        regular["volume"] = v + float(regular["volume"])
        regular["amount"] = a + float(regular["amount"])
        if (not all(math.isfinite(float(regular[k])) for k in B.P.PRIVATE_SCHEMA.names[2:])
                or regular["high"] < max(regular["open"], regular["close"])
                or regular["low"] > min(regular["open"], regular["close"])):
            raise ValueError("QMT 09:30 auction fold produced invalid OHLCVA")
        # All original QMT daily totals must be conserved in the 240 bars.
        for field in ("volume", "amount"):
            original = sum(float(row[field]) for row in day_rows)
            merged = sum(float(row[field]) for row in adjusted)
            if not math.isclose(original, merged, rel_tol=1e-12, abs_tol=1e-6):
                raise ValueError("QMT auction fold changed daily " + field)
        original_ohlc = (float(day_rows[0]["open"]),
                         max(float(r["high"]) for r in day_rows),
                         min(float(r["low"]) for r in day_rows),
                         float(day_rows[-1]["close"]))
        folded_ohlc = (float(adjusted[0]["open"]),
                       max(float(r["high"]) for r in adjusted),
                       min(float(r["low"]) for r in adjusted),
                       float(adjusted[-1]["close"]))
        if original_ohlc != folded_ohlc:
            raise ValueError("QMT auction fold changed verified daily OHLC")
    return adjusted, kind


def adapt_native_241_private(source, category_offset_ms, month, *, stats=None):
    """Keep all 241 native labels including a separate 09:30 purchased bar.

    This is the production 1m source adapter. The legacy 241-to-240 fold
    below remains only for explicit TDX/continuous-interval comparisons.
    A nonzero historical offset is NOT proof that the 09:30 purchased
    timestamp will match; fail closed rather than shift away that key.
    """
    if type(category_offset_ms) is not int or category_offset_ms != 0:
        raise ValueError("PAID_241_NATIVE_TIMESTAMP_OFFSET_NOT_PROVEN")
    raw = _canonical(source)
    if raw.num_rows == 0 or raw.num_rows % 241:
        raise ValueError("PAID_241_NATIVE_STOCKDAY_ROW_COUNT")
    clock = [h * 60 + m for h, m in sorted(B.P.GRID)]
    results = Counter()
    original = raw.to_pylist()
    for index in range(0, len(original), 241):
        part = original[index:index + 241]
        first = part[0]
        symbol = first["symbol"]
        day = L.market_ts_day(first["ts"])
        if day.strftime("%Y-%m") != month:
            raise ValueError("PAID_241_NATIVE_DAY_OUTSIDE_MONTH")
        actual = [((int(row["ts"]) + CN_MS) // 60000) % 1440 for row in part]
        if actual != clock:
            raise ValueError("PAID_241_NATIVE_EXACT_0930_TO_1500_GRID_REQUIRED")
        if any(row["symbol"] != symbol
               or L.market_ts_day(row["ts"]) != day for row in part):
            raise ValueError("PAID_241_NATIVE_MIXED_SYMBOL_DAY")
        for row in part:
            if (any(not math.isfinite(float(row[k])) or float(row[k]) <= 0
                    for k in ("open", "high", "low", "close"))
                    or float(row["high"]) < max(float(row["open"]), float(row["close"]))
                    or float(row["low"]) > min(float(row["open"]), float(row["close"]))):
                raise ValueError("PAID_241_NATIVE_INVALID_OHLC")
            volume, amount = float(row["volume"]), float(row["amount"])
            if (not math.isfinite(volume) or not math.isfinite(amount)
                    or volume < 0 or amount < 0 or (volume > 0) != (amount > 0)):
                raise ValueError("PAID_241_NATIVE_UNPAIRED_VOLUME_AMOUNT")
        results["TRADED_0930_PRESERVED" if first["volume"] > 0
                else "ZERO_0930_PRESERVED"] += 1
    # Original rows, prices, 09:30 turnover and 09:31 turnover remain
    # individually visible. Never manufacture a 09:30 from a 240 file.
    L.checked_records(raw, target_year=int(month[:4]), target_month=int(month[5:]))
    if stats is not None:
        stats.update(results)
    return raw, raw.num_rows // 241


def adapt_241_private(source, category_offset_ms, month, *, stats=None):
    """Return legacy TDX-compatible 240 interval view IN MEMORY ONLY.

    The 241st 09:30 bar is either zero/zero and discarded, or a genuine
    positive/positive auction folded into 09:31 with value conservation.
    """
    raw = _canonical(source)
    if raw.num_rows == 0 or raw.num_rows % 241 != 0:
        raise ValueError("QMT private Parquet must be full 241-row stock-days")
    if type(category_offset_ms) is not int or category_offset_ms % 60000:
        raise ValueError("Uncertified QMT minute timestamp offset")
    counts = Counter()
    converted = []
    original = raw.to_pylist()
    for pos in range(0, len(original), 241):
        folded, kind = _fold_241_day(original[pos:pos+241], category_offset_ms, month)
        counts[kind] += 1
        converted.extend(folded)
    output = pa.Table.from_pylist(converted, schema=SCHEMA)
    L.checked_records(output, target_year=int(month[:4]),
                      target_month=int(month[5:]))
    if output.num_rows != 240*(raw.num_rows//241):
        raise ValueError("Native QMT 241→240 day-row conservation mismatch")
    if stats is not None:
        stats.update(counts)
    return output, int(sum(counts.values()))


def legacy_october_batches(root, *, baseline_loader=None):
    """Accepted pre-cutoff Oct 1..13 minute fragments from immutable dataset.

    Full source manifest is verified once; no 2011..2025 rows are imported.
    """
    from live_sync import baseline, BASE_MODULE, checked_path
    doc = (baseline_loader or baseline)()
    if doc.get("asof_inclusive") != "2026-10-13":
        raise ValueError("Legacy 1minute baseline cutoff changed; do not merge unknown source")
    lo = int(datetime(2026, 10, 1, tzinfo=L.UTC8).timestamp() * 1000)
    hi = int(datetime(2026, 10, 14, tzinfo=L.UTC8).timestamp() * 1000)
    refs = doc["period_physical_files"]["1min"]
    for item in refs:
        category = item.get("source_class")
        # Only the source fragments that could contain Oct1..13:
        # all private H5 minute references and the purchased 2026 shard.
        if category == "purchased_original":
            if not Path(item["relative_file"]).name.startswith("2026"):
                continue
            path = checked_path(root, item["relative_file"])
            # Purchased-source stats are intentionally not rewritten.
            stat = item.get("source_stat", {})
            if stat and (path.stat().st_size != stat.get("size_bytes")
                         or path.stat().st_mtime_ns != stat.get("mtime_ns")):
                raise ValueError("Old purchased 1minute Parquet source changed")
        elif category == "h5_only_verified_complete_stockday":
            path = checked_path(BASE_MODULE, item["relative_file"])
            if L.hash_file(path) != item.get("content_sha256"):
                raise ValueError("Old H5-only Oct 1minute source SHA changed")
        else:
            continue
        reader = pq.ParquetFile(path)
        try:
            L.validate_schema(reader.schema_arrow)
            for rowid in range(reader.num_row_groups):
                rg = reader.metadata.row_group(rowid)
                index = reader.schema_arrow.get_field_index("ts")
                stat = rg.column(index).statistics
                if stat and stat.has_min_max:
                    if stat.max < lo or stat.min >= hi:
                        continue
                for batch in reader.iter_batches(
                        batch_size=BATCH, row_groups=[rowid],
                        columns=list(L.COLS), use_threads=False):
                    original = pa.Table.from_batches([batch])
                    t = original["ts"]
                    keep = pc.and_(pc.greater_equal(t, pa.scalar(lo, pa.int64())),
                                   pc.less(t, pa.scalar(hi, pa.int64())))
                    selected = original.filter(keep)
                    if selected.num_rows:
                        yield _canonical(selected)
        finally:
            reader.close()


def private_oct_nov_batches(month, *, stage=B.P.BASE / "20261014_20261112",
                            plan=None):
    """Stream immutable already-calibrated QMT private month by stock group."""
    if plan is None:
        raise ValueError("Source proof plan must be supplied")
    private = Path(stage) / B.TARGET / (month + ".parquet")
    receipt = _json(private.with_suffix(".receipt.json"))
    if (receipt.get("month") != month or receipt.get("identity_sha256") !=
            plan["identity_sha256"]
            or receipt.get("month_coverage") != plan["months"][month]
            or receipt.get("sha256") != L.hash_file(private)):
        raise ValueError("Previously accepted QMT private month SHA changed")
    reader = pq.ParquetFile(private)
    try:
        if reader.num_row_groups != len(receipt["groups"]):
            raise ValueError("QMT private month row group inventory changed")
        auction_stats = Counter()
        for i, group in enumerate(receipt["groups"]):
            raw = reader.read_row_group(i)
            if B._arrow_digest(raw) != group["arrow_sha256"]:
                raise ValueError("QMT private month content SHA changed")
            code = group["symbol"]
            gate = B._calibration(plan["calib"], code[2:] + "." + code[:2])
            try:
                out, stockdays = adapt_native_241_private(
                    raw, gate["offset_ms"], month, stats=auction_stats)
            except ValueError as exc:
                raise ValueError("QMT bootstrap source conversion failed " +
                                 month + " stock=" + code +
                                 " source_kind=" + str(group.get("source_kind")) +
                                 " row_group=" + str(i) + ": " + str(exc)) from exc
            if out.num_rows != group["rows"] or stockdays * 241 != group["rows"]:
                raise ValueError("QMT private paid-241 row count mismatch")
            yield out
        print("MARKET_QMT_PAID_241_PRESERVATION_SUMMARY=" + json.dumps(
            {"month": month,
             "zero_0930_preserved": auction_stats["ZERO_0930_PRESERVED"],
             "traded_0930_preserved": auction_stats["TRADED_0930_PRESERVED"],
             "stock_days": sum(auction_stats.values()), "traded_0930_volume_dropped": 0,
             "traded_0930_amount_dropped": 0}, sort_keys=True), flush=True)
    finally:
        reader.close()


def _verify_writer(temp, expected_rows):
    reader = pq.ParquetFile(temp)
    try:
        if reader.schema_arrow != SCHEMA or reader.metadata.num_rows != expected_rows:
            raise ValueError("Canonical physical month staged footer mismatch")
    finally:
        reader.close()
    if not expected_rows:
        raise ValueError("Refusing to install empty 1minute physical month")
    return L.hash_file(temp)


def _verify_paid_241_physical_month(path, month):
    """Validate exact 241 timestamp keys for every stock-day before commit.

    Only two key columns are read in bounded batches. A 240 day, duplicate
    key, uncalibrated minute offset, or mixed-version physical month fails.
    The old physical file and its ledger are not touched by this check.
    """
    grid = {h * 60 + m: index for index, (h, m) in
            enumerate(sorted(B.P.GRID))}
    if len(grid) != 241:
        raise ValueError("PAID_241_INTERNAL_CLOCK_GRID_CHANGED")
    seen = {}
    reader = pq.ParquetFile(path)
    try:
        if reader.metadata.num_rows > 241 * 15000 * 31:
            raise ValueError("PAID_241_MONTH_SCAN_BUDGET")
        for batch in reader.iter_batches(batch_size=BATCH,
                                         columns=["ts", "symbol"],
                                         use_threads=False):
            ts_column, sym_column = (batch.column(0).to_pylist(),
                                    batch.column(1).to_pylist())
            for ts, symbol in zip(ts_column, sym_column):
                if type(ts) is not int or type(symbol) is not str or not symbol:
                    raise ValueError("PAID_241_PHYSICAL_INVALID_MINUTE_KEY")
                day = L.market_ts_day(ts)
                if day.strftime("%Y-%m") != month:
                    raise ValueError("PAID_241_PHYSICAL_CROSS_MONTH_KEY")
                minute = ((ts + CN_MS) // 60000) % 1440
                index = grid.get(minute) if (ts + CN_MS) % 60000 == 0 else None
                if index is None:
                    raise ValueError("PAID_241_PHYSICAL_OFF_GRID_LABEL")
                key = (symbol, day)
                bit = 1 << index
                before = seen.get(key, 0)
                if before & bit:
                    raise ValueError("PAID_241_PHYSICAL_DUPLICATE_STOCK_MINUTE_KEY")
                seen[key] = before | bit
        if not seen or any(bits != (1 << 241) - 1 for bits in seen.values()):
            raise ValueError("PAID_241_PHYSICAL_INCOMPLETE_OR_MIXED_STOCK_DAY")
        if len(seen) * 241 != reader.metadata.num_rows:
            raise ValueError("PAID_241_PHYSICAL_COUNT_INCONSISTENT")
        return len(seen)
    finally:
        reader.close()


def install_month(root, month, chunks, *, source_id, days, state=None,
                  workspace=STATE_DIR, progress=print, minute_contract=None):
    """Transaction: idempotent append into existing original monthly file.

    Existing months can only be changed by THIS ledger; entirely new month
    files can be created without copying any full historical source.
    """
    target = target_path(root, month)
    work = Path(workspace)
    if work.is_symlink():
        raise ValueError("Linked updater workspace")
    work.mkdir(parents=True, exist_ok=True)
    ledger = state if state is not None else state_for(root, workspace=work)
    current = ledger["periods"]["1min"].get(month)
    if minute_contract is not None and minute_contract != PAID_241_CONTRACT:
        raise ValueError("UNKNOWN_PAID_MINUTE_CONTRACT")
    if minute_contract == PAID_241_CONTRACT and current is not None and (
            current.get("minute_grid_contract") != PAID_241_CONTRACT):
        raise ValueError("EXISTING_240_MONTH_REQUIRES_EXPLICIT_241_MIGRATION")
    if target.exists() and current is None:
        raise ValueError("Existing physical month has no updater ledger; refuse takeover")
    if current is not None:
        if (not target.is_file() or target.is_symlink()
                or L.hash_file(target) != current["sha256"]):
            raise ValueError("Physical month changed since previous updater commit")
        if source_id in current["sources"]:
            progress("MARKET_UPDATE_SKIP_SOURCE=" + month + " " + source_id[:16])
            return {"month": month, "status": "ALREADY_INSTALLED", "rows": current["rows"],
                    "added": 0, "sha256": current["sha256"]}
        present = set(current["days"])
        if present & set(days):
            raise ValueError("Overlapping trading date needs explicit repair, not blind append")
    else:
        if target.exists() or target.is_symlink():
            raise ValueError("Existing target not under updater control")
        present = set()
    expected_days = set(days)
    if not expected_days or any(d[:7] != month for d in expected_days):
        raise ValueError("Only nonempty same-month incoming day sets")
    scratch = work / (month + ".parquet.tmp")
    if scratch.is_symlink() or scratch.exists():
        raise ValueError("Unresolved previous updater temporary file: " + str(scratch))
    original_sha = current["sha256"] if current else None
    target_style = current.get("symbol_style") if current else _original_symbol_style(root, month)
    if target_style not in ("prefix", "suffix", "suffix_exchange"):
        raise ValueError("Unrecognized original vendor stock symbol style")
    new_rows = 0
    old_rows = current["rows"] if current else 0
    accepted_days = set()
    try:
        writer = pq.ParquetWriter(scratch, SCHEMA, compression="zstd")
        try:
            if current:
                reader = pq.ParquetFile(target)
                try:
                    if reader.schema_arrow != SCHEMA or reader.metadata.num_rows != old_rows:
                        raise ValueError("Prior physical month schema/footer changed")
                    for batch in reader.iter_batches(batch_size=BATCH, use_threads=False):
                        writer.write_table(pa.Table.from_batches([batch]), row_group_size=BATCH)
                finally:
                    reader.close()
            for chunk in chunks:
                if chunk.schema != SCHEMA:
                    raise ValueError("Noncanonical incoming minute Arrow schema")
                if not chunk.num_rows:
                    continue
                # Local unique-key check is bounded to each incoming chunk.
                # Cross-source ownership is proven by disjoint stock-day
                # provenance and new-vs-old trading-date separation.
                if len(L.checked_records(chunk, target_year=int(month[:4]),
                                         target_month=int(month[5:]))) != chunk.num_rows:
                    raise ValueError("Incoming minute chunk has duplicate keys")
                for day in _daily_group_rows(chunk):
                    if day not in expected_days:
                        raise ValueError("Incoming market rows outside expected date inventory")
                    accepted_days.add(day)
                written = L.in_original_schema(chunk, SCHEMA, target_style)
                writer.write_table(written, row_group_size=BATCH)
                new_rows += chunk.num_rows
        finally:
            writer.close()
        if accepted_days != expected_days:
            raise ValueError("Market increment missing promised date(s)")
        digest = _verify_writer(scratch, old_rows + new_rows)
        if minute_contract == PAID_241_CONTRACT:
            _verify_paid_241_physical_month(scratch, month)
        if current and L.hash_file(target) != original_sha:
            raise ValueError("Physical month changed during staging")
        if current:
            backup = work / "backups" / (month + "-" + original_sha[:16] + ".parquet")
            backup.parent.mkdir(parents=True, exist_ok=True)
            if backup.is_symlink():
                raise ValueError("Redirected physical backup")
            if not backup.exists():
                # On the same NTFS drive, hardlink is an O(1) immutable
                # old-file snapshot, avoiding duplicate GB-scale copies.
                try:
                    os.link(target, backup)
                except OSError:
                    import shutil
                    shutil.copyfile(target, backup)
            if L.hash_file(backup) != original_sha:
                raise ValueError("Physical backup does not match old SHA")
        else:
            backup = None
        next_entry = {"sha256": digest, "rows": old_rows + new_rows,
                      "symbol_style": target_style,
                      "minute_grid_contract": minute_contract,
                      "days": sorted(present | accepted_days),
                      "sources": sorted(set(current["sources"] if current else []) | {source_id}),
                      "previous_sha256": original_sha,
                      "backup": str(backup) if backup else None}
        intent = work / ("intent-" + month + ".json")
        if intent.exists() or intent.is_symlink():
            raise ValueError("Existing updater transaction intent: inspect before retry")
        _save(intent, {"format": FORMAT, "month": month, "target": str(target),
                       "old_sha256": original_sha, "new": next_entry,
                       "source_id": source_id})
        os.replace(scratch, target)
        if L.hash_file(target) != digest:
            raise ValueError("Atomic physical month SHA differs from preflight")
        ledger["periods"]["1min"][month] = next_entry
        _save(work / "commits.json", ledger)
        intent.unlink()
        summary = {"month": month, "status": "COMMITTED",
                   "added": new_rows, "rows": old_rows + new_rows,
                   "sha256": digest, "original_backup": str(backup) if backup else None}
        progress("MARKET_MONTH_COMMITTED=" + json.dumps(summary, sort_keys=True))
        return summary
    finally:
        if scratch.exists() and not scratch.is_symlink():
            scratch.unlink()


def recover_intent(root, *, workspace=STATE_DIR):
    """Finish crash after atomic swap; never overwrite unrelated external bytes."""
    work = Path(workspace)
    ledger = state_for(root, workspace=work)
    if not work.exists():
        return ledger
    for path in sorted(work.glob("intent-20??-??.json")):
        month = path.name.removeprefix("intent-").removesuffix(".json")
        intent = _json(path)
        if (intent.get("format") != FORMAT or intent.get("month") != month
                or intent.get("target") != str(target_path(root, month))):
            raise ValueError("Untrusted interrupted market month transaction")
        target = target_path(root, month)
        if (not target.is_file() or target.is_symlink()
                or L.hash_file(target) != intent["new"]["sha256"]):
            raise ValueError("Interrupted month not at committed SHA; manual audit required")
        ledger["periods"]["1min"][month] = intent["new"]
        _save(work / "commits.json", ledger)
        path.unlink()
    return ledger
