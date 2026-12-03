#!/usr/bin/env python3
"""Purchased-first 1m backtest overlay from separately calibrated QMT private stages.

No QMT cache download and no writes to purchased Parquet/H5. The only writes
(--action seal, --action build) create SHA-bound private evidence/output.
Reading 2026-10-14 onward deliberately EXCLUDES older 240-bar materialized
monthly data even when physical Parquet happens to contain such rows.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
import hashlib
import json
import math
from pathlib import Path

import qmt_backtest_bulk_private as B

FORMAT = "qmt_backtest_paid_241_overlay_v1"
CAL_NAME = "paid-20260930-three-anchors-241.json"
CUTOVER = date(2026, 10, 14)
CAL_DAY = date(2026, 9, 30)
PAID_SHA = "f2ce503fa3b779f8f1364551b675f56c85c7693818258fb8262a6a5f164b6a53"


def _load(path):
    path = Path(path)
    B.require(path.is_file() and not path.is_symlink()
              and not path.parent.is_symlink(), "OVERLAY_FILE_MISSING_OR_LINKED")
    return json.loads(path.read_bytes())


def _stem(code, start, end):
    return f"{start:%Y%m%d}-{end:%Y%m%d}-{B.normal_stock(code).replace('.', '_')}"


def _cal_path(work):
    return B.check_work(work) / "calibration" / CAL_NAME


def _seal_payload(root, reader):
    from qmt_1m_probe import normalize_frame
    from qmt_1m_pipeline import overlap_calibrate, category
    from minute_paid_calibration import source_day_rows
    paid = B.plan_purchased(root)
    B.require(paid["paid_source_sha256"] == PAID_SHA,
              "OVERLAY_PAID_REFERENCE_SHA_CHANGED")
    cached = B.read_qmt(reader, list(B.ANCHORS), "1m", CAL_DAY, CAL_DAY)
    evidence = {}
    for code in B.ANCHORS:
        rows = normalize_frame(cached.get(code), code, CAL_DAY, CAL_DAY)
        complete, gaps = B.eligible_minute_days(rows, [CAL_DAY])
        B.require(len(complete) == 1 and not gaps,
                  "OVERLAY_ANCHOR_NOT_NATIVE_241_" + code)
        original, _, source_sha = source_day_rows(root, "1min", CAL_DAY,
                          [code.split(".")[1] + code.split(".")[0]])
        B.require(source_sha == PAID_SHA, "OVERLAY_PAID_REFERENCE_SHA_CHANGED")
        gate = overlap_calibrate(code, rows, original)
        B.require(gate["offset_ms"] == 0 and
                  gate["volume"]["factor"] == 100.0 and
                  gate["amount"]["factor"] == 1.0 and
                  gate["price_fit"] >= .91 and
                  gate["overlap_pairs"] >= 200,
                  "OVERLAY_ANCHOR_CALIBRATION_DIFFERENT_" + code)
        evidence[category(code)] = {
            "anchor_code": code,
            "native_241_full": True,
            "raw_241_sha256": hashlib.sha256(B.canonical(rows)).hexdigest(),
            "paid_reference_sha256": source_sha,
            "gate": gate,
        }
    B.require(set(evidence) == {"SZ", "STAR", "SH_OTHER"},
              "OVERLAY_CALIBRATION_CATEGORY_MISSING")
    return {"format": FORMAT, "status": "PAID_1MIN_THREE_CATEGORY_REAL_ANCHORS",
            "anchor_day": str(CAL_DAY), "paid_reference_sha256": PAID_SHA,
            "categories": evidence,
            "volume_factor": 100.0, "amount_factor": 1.0, "offset_ms": 0,
            "qmt_history_download_called": False,
            "purchased_parquet_written": False,
            "source_is_not_official_day_certification": True,
            "bj_not_calibrated": True}


def seal(root, work, *, reader=None):
    """Seal actual cached 241 overlap. No downloads, exclusive private create."""
    if reader is None:
        from xtquant import xtdata as reader
    payload = _seal_payload(root, reader)
    folder = B.check_work(work) / "calibration"
    B.require(not folder.is_symlink(), "OVERLAY_CAL_FOLDER_LINKED")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / CAL_NAME
    body = B.canonical(payload)
    if target.exists():
        B.require(target.is_file() and not target.is_symlink()
                  and target.read_bytes() == body,
                  "OVERLAY_CALIBRATION_CHANGED_NO_OVERWRITE")
    else:
        B._write_once(target, body)
    return {"status": "OVERLAY_REAL_CALIBRATION_SEALED",
            "file": str(target), "sha256": B.sha_file(target),
            "categories": sorted(payload["categories"]),
            "market_files_written": False}


def load_cal(root, work):
    path = _cal_path(work)
    doc = _load(path)
    B.require(doc.get("format") == FORMAT
              and doc.get("status") == "PAID_1MIN_THREE_CATEGORY_REAL_ANCHORS"
              and doc.get("anchor_day") == str(CAL_DAY)
              and doc.get("paid_reference_sha256") == PAID_SHA
              and doc.get("volume_factor") == 100.0
              and doc.get("amount_factor") == 1.0
              and doc.get("offset_ms") == 0
              and set(doc.get("categories", {})) ==
                  {"SZ", "STAR", "SH_OTHER"}
              and doc.get("bj_not_calibrated") is True,
              "OVERLAY_SEALED_CALIBRATION_INVALID")
    expected = {"SZ": "000001.SZ", "STAR": "688001.SH",
                "SH_OTHER": "600000.SH"}
    for group, anchor in expected.items():
        entry = doc["categories"][group]
        gate = entry.get("gate", {})
        B.require(entry.get("anchor_code") == anchor
                  and entry.get("native_241_full") is True
                  and entry.get("paid_reference_sha256") == PAID_SHA
                  and gate.get("category") == group
                  and gate.get("offset_ms") == 0
                  and gate.get("volume", {}).get("factor") == 100.0
                  and gate.get("amount", {}).get("factor") == 1.0
                  and gate.get("overlap_pairs", 0) >= 200
                  and gate.get("price_fit", 0) >= .91,
                  "OVERLAY_SEALED_ANCHOR_GATE_INVALID")
    B.require(B.plan_purchased(root)["paid_source_sha256"] == PAID_SHA,
              "OVERLAY_PAID_REFERENCE_SHA_CHANGED")
    return doc, B.sha_file(path)


def _raw_one(work, code, start, end, period):
    B.require(period in ("1m", "1d"), "OVERLAY_RAW_PERIOD_INVALID")
    folder = B.check_work(work) / "shards" / B.PERIOD[period]
    stem = _stem(code, start, end)
    path = folder / (stem + ".parquet")
    receipt = _load(folder / (stem + ".receipt.json"))
    B.require(receipt.get("format") == B.FORMAT
              and receipt.get("stock") == code
              and receipt.get("period") == period
              and receipt.get("window") == [str(start), str(end)]
              and receipt.get("market_files_written") is False,
              "OVERLAY_RAW_RECEIPT_INVALID")
    B.require(path.is_file() and not path.is_symlink()
              and receipt.get("sha256") == B.sha_file(path),
              "OVERLAY_RAW_SHA_INVALID")
    return path, receipt


def _validate_paid_minute(table, code, *, historical_gap_repair=False):
    from qmt_1m_pipeline import PRIVATE_SCHEMA
    import local_layout as L
    B.require(table.schema == PRIVATE_SCHEMA and table.num_rows > 0
              and table.num_rows % 241 == 0,
              "OVERLAY_INCOMING_SCHEMA_OR_241_INVALID")
    sym = L.normal_symbol(code)
    rows = table.to_pylist()
    grouped = defaultdict(list)
    for row in rows:
        stamp = datetime.fromtimestamp(int(row["ts"]) / 1000, B.CN)
        allowed_day = (date(2026, 10, 8) <= stamp.date() <= date(2026, 10, 13)
                       if historical_gap_repair else stamp.date() >= CUTOVER)
        B.require(row["symbol"] == sym and allowed_day,
                  "OVERLAY_SOURCE_SYMBOL_OR_DATE_INVALID")
        grouped[stamp.date()].append(row)
    B.require(len(grouped) * 241 == len(rows),
              "OVERLAY_SOURCE_STOCKDAY_COUNT_INVALID")
    for day, bars in grouped.items():
        hours = [(datetime.fromtimestamp(int(r["ts"]) / 1000, B.CN).hour,
                  datetime.fromtimestamp(int(r["ts"]) / 1000, B.CN).minute)
                 for r in bars]
        B.require(hours == sorted(B.GRID),
                  "OVERLAY_SOURCE_NATIVE_GRID_INVALID")
        B.require(all(math.isfinite(float(r[k])) and float(r[k]) >= 0
                      for r in bars for k in ("volume", "amount")),
                  "OVERLAY_SOURCE_VOLUME_AMOUNT_INVALID")
    return grouped


def build(root, work, start, end, codes, *, calibrated_context=None,
          historical_gap_repair=False):
    """Calibrate SHA-proven 241 private native shards, never modify purchased.

    Market catch-up can pass the already SHA-verified calibration from
    load_cal to avoid rehashing 28m purchased rows in every 20-code batch.
    """
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    from qmt_1m_pipeline import PRIVATE_SCHEMA, category
    if historical_gap_repair:
        B.requested_window(start, end, historical_gap_repair=True)
    else:
        B.requested_window(start, end)
    codes = B.stock_list(codes)
    cal, cal_sha = (load_cal(root, work) if calibrated_context is None
                    else calibrated_context)
    result = []
    directory = B.check_work(work) / "overlay" / "1min"
    B.require(not directory.is_symlink(), "OVERLAY_DIR_LINKED")
    directory.mkdir(parents=True, exist_ok=True)
    for code in codes:
        try:
            group = category(code) if not code.endswith(".BJ") else "BJ"
            B.require(group in cal["categories"],
                      "OVERLAY_STOCK_CATEGORY_NOT_CALIBRATED")
            source, rec = _raw_one(work, code, start, end, "1m")
            source_table = pq.read_table(source)
            grouped = (_validate_paid_minute(source_table, code,
                             historical_gap_repair=True) if historical_gap_repair
                       else _validate_paid_minute(source_table, code))
            B.require(sorted(str(d) for d in grouped) ==
                      rec["coverage"]["accepted_days"]
                      and all(start <= d <= end for d in grouped)
                      and all(str(d) in rec["coverage"]["calendar_days"]
                              for d in grouped),
                      "OVERLAY_SOURCE_COVERAGE_MISMATCH")
            # QMT native OHLC untouched. 09:30 is an independent real bar.
            # Only volume and amount are scaled by a measured category gate.
            gate = cal["categories"][group]["gate"]
            factors = {"volume": gate["volume"]["factor"],
                       "amount": gate["amount"]["factor"]}
            columns = [
                pc.multiply(source_table[field.name],
                            pa.scalar(factors[field.name], pa.float64()))
                if field.name in factors else source_table[field.name]
                for field in PRIVATE_SCHEMA
            ]
            adapted = pa.Table.from_arrays(columns, schema=PRIVATE_SCHEMA)
            if historical_gap_repair:
                _validate_paid_minute(adapted, code, historical_gap_repair=True)
            else:
                _validate_paid_minute(adapted, code)
            stem = _stem(code, start, end)
            path = directory / (stem + ".parquet")
            rec_path = directory / (stem + ".receipt.json")
            report = {"format": FORMAT, "stock": code,
                      "window": [str(start), str(end)], "period": "1min",
                      "status": "CALIBRATED_ANCHOR_CATEGORY_ONLY",
                      "calibration_sha256": cal_sha,
                      "native_parquet_sha256": rec["sha256"],
                      "native_source_content_sha256":
                          rec["source_content_sha256"],
                      "accepted_days": rec["coverage"]["accepted_days"],
                      "rejected_days": rec["coverage"]["rejected"],
                      "rows": adapted.num_rows,
                      "volume_factor": factors["volume"],
                      "amount_factor": factors["amount"],
                      "native_0930_preserved": True,
                      "market_files_written": False}
            if rec_path.exists() or path.exists():
                stored = _load(rec_path)
                B.require(path.is_file() and not path.is_symlink()
                          and stored.get("sha256") == B.sha_file(path)
                          and {k: v for k, v in stored.items() if k != "sha256"}
                              == report,
                          "OVERLAY_PRIOR_CALIBRATED_SHARD_CHANGED")
                state = "REUSED_CALIBRATED"
                saved_sha = stored["sha256"]
            else:
                scratch = path.with_suffix(".parquet.part")
                B.require(not scratch.exists() and not scratch.is_symlink(),
                          "OVERLAY_PART_NEEDS_REVIEW")
                pq.write_table(adapted, scratch, compression="zstd")
                B.require(pq.read_table(scratch).equals(adapted),
                          "OVERLAY_CALIBRATED_ROUNDTRIP_FAILED")
                # Exclusive create, a crash leaves evidence rather than
                # authorizing an unnoticed replacement of previous output.
                with scratch.open("rb") as src, path.open("xb") as out:
                    import shutil
                    shutil.copyfileobj(src, out, 1024 * 1024)
                scratch.unlink()
                saved_sha = B.sha_file(path)
                report["sha256"] = saved_sha
                B._write_once(rec_path, B.canonical(report))
                state = "CALIBRATED_PRIVATE_SHARD"
            result.append({"stock": code, "status": state,
                           "rows": adapted.num_rows, "sha256": saved_sha,
                           "accepted_days": len(grouped),
                           "rejected_days": len(rec["coverage"]["rejected"])})
        except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
            result.append({"stock": code, "status": "ISOLATED",
                           "reason": str(exc)[:180]})
    return {"status": "OVERLAY_BUILD_PRIVATE_PARTIAL_OR_COMPLETE",
            "results": result, "calibration_sha256": cal_sha,
            "market_files_written": False}


def _read_one(root, work, code, start, end):
    """Read purchased prefix then QMT-only overlay suffix; never old 240 suffix."""
    import pyarrow.parquet as pq
    import local_layout as L
    B.require(isinstance(start, date) and isinstance(end, date)
              and date(2011, 1, 1) <= start <= end
              and (end - start).days <= 62,
              "OVERLAY_READ_WINDOW_INVALID")
    root = Path(root) / "AllCycleAStockData" / "1min"
    symbol = L.normal_symbol(code)
    paid_rows = []
    current = start.replace(day=1)
    while start < CUTOVER and current <= min(end, CUTOVER - timedelta(days=1)):
        source = (root / (str(current.year) + ".parquet")
                  if current.year < 2026 else
                  root / f"{current.year}-{current.month:02}.parquet")
        B.require(source.is_file() and not source.is_symlink(),
                  "OVERLAY_PURCHASED_MONTH_MISSING")
        lo = max(start, current)
        next_month = (current.replace(year=current.year+1, month=1)
                      if current.month == 12 else
                      current.replace(month=current.month+1))
        hi = min(end + timedelta(days=1), next_month, CUTOVER)
        min_ts = int(datetime(lo.year, lo.month, lo.day,
                              tzinfo=B.CN).timestamp() * 1000)
        max_ts = int(datetime(hi.year, hi.month, hi.day,
                              tzinfo=B.CN).timestamp() * 1000)
        table = pq.read_table(source, columns=list(L.COLS),
                              filters=[("ts", ">=", min_ts),
                                       ("ts", "<", max_ts)])
        for row in table.to_pylist():
            if L.normal_symbol(row["symbol"]) == symbol:
                paid_rows.append({**row, "symbol": symbol})
        current = next_month
    patch_rows = []
    if end >= CUTOVER:
        cal, cal_sha = load_cal(Path(root).parents[1], work)
        folder = B.check_work(work) / "overlay" / "1min"
        B.require(not folder.is_symlink(), "OVERLAY_DIR_LINKED")
        for receipt_path in sorted(folder.glob("*-" + code.replace(".", "_") + ".receipt.json")):
            receipt = _load(receipt_path)
            if receipt.get("stock") != code:
                continue
            a, b = (date.fromisoformat(v) for v in receipt["window"])
            if b < start or a > end:
                continue
            B.require(receipt.get("calibration_sha256") == cal_sha
                      and receipt.get("format") == FORMAT
                      and receipt.get("status") == "CALIBRATED_ANCHOR_CATEGORY_ONLY"
                      and receipt.get("market_files_written") is False,
                      "OVERLAY_QUERY_RECEIPT_NOT_ADMITTED")
            path = receipt_path.with_name(receipt_path.name.replace(".receipt.json", ".parquet"))
            B.require(path.is_file() and not path.is_symlink()
                      and B.sha_file(path) == receipt["sha256"],
                      "OVERLAY_QUERY_PARQUET_SHA_CHANGED")
            table = pq.read_table(path, columns=list(L.COLS))
            B.require(table.num_rows == receipt["rows"], "OVERLAY_QUERY_ROWS_CHANGED")
            for row in table.to_pylist():
                day = L.market_ts_day(int(row["ts"]))
                if max(start, CUTOVER) <= day <= end:
                    B.require(L.normal_symbol(row["symbol"]) == symbol,
                              "OVERLAY_QUERY_STOCK_MISMATCH")
                    patch_rows.append(row)
    keys = set()
    for bar in paid_rows + patch_rows:
        key = (bar["symbol"], int(bar["ts"]))
        B.require(key not in keys, "OVERLAY_QUERY_DUPLICATE_KEY")
        keys.add(key)
    output = sorted(paid_rows + patch_rows, key=lambda row: row["ts"])
    return output, len(paid_rows), len(patch_rows)


def query(root, work, stock, start, end):
    """Stable read API for first backtest consumer, with source count metadata."""
    code = B.normal_stock(stock)
    rows, paid_count, qmt_count = _read_one(root, work, code, start, end)
    return {"status": "PURCHASED_FIRST_1MIN_BACKTEST_READONLY",
            "symbol": code, "window": [str(start), str(end)],
            "rows": rows, "total_rows": len(rows),
            "purchased_rows": paid_count, "calibrated_qmt_rows": qmt_count,
            "missing_stockdays_not_fabricated": True,
            "original_purchased_modified": False}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path("D:/stock"))
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--action", choices=("seal", "build", "query"), required=True)
    ap.add_argument("--start", type=date.fromisoformat, default=CUTOVER)
    ap.add_argument("--end", type=date.fromisoformat,
                    default=date(2026, 11, 27))
    ap.add_argument("--stocks", default=",".join(B.ANCHORS))
    args = ap.parse_args(argv)
    try:
        if args.action == "seal":
            report = seal(args.root, args.work)
        elif args.action == "build":
            report = build(args.root, args.work, args.start,
                           args.end, args.stocks.split(","))
        else:
            codes = B.stock_list(args.stocks.split(","))
            B.require(len(codes) == 1, "OVERLAY_QUERY_ONE_STOCK")
            result = query(args.root, args.work, codes[0], args.start, args.end)
            report = {k: v for k, v in result.items() if k != "rows"}
            report["first_bar"] = result["rows"][0] if result["rows"] else None
            report["last_bar"] = result["rows"][-1] if result["rows"] else None
        print("QMT_BACKTEST_OVERLAY=" + json.dumps(report, ensure_ascii=False,
                                                sort_keys=True))
        return 0
    except Exception as exc:
        print("QMT_BACKTEST_OVERLAY_REVIEW_REQUIRED=" + json.dumps({
            "reason": type(exc).__name__ + ": " + str(exc)[:250],
            "original_purchased_modified": False,
        }, ensure_ascii=False, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
