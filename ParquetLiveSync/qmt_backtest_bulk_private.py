#!/usr/bin/env python3
"""QMT bulk backtest gap intake: read-only plan/overlap; explicit private staging.

First delivery deliberately does NOT publish purchased-compatible units or
touch AllCycleAStockData, H5, the legacy 240 ledger or scheduled tasks.
QMT download_history_data2 modifies its own terminal cache ONLY with both
explicit flags. Complete native 241 stock-days and independent daily bars
are stored as SHA-receipted private candidates, with coverage/holes reported.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import time as time_module

FORMAT = "qmt_bulk_backtest_private_native_stage_v1"
FIELDS = ("open", "high", "low", "close", "volume", "amount")
CN = timezone(timedelta(hours=8))
STOCK = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$")
PERIOD = {"1m": "1min", "1d": "day"}
ANCHORS = ("600000.SH", "000001.SZ", "688001.SH")
GRID = frozenset(
    [(9, m) for m in range(30, 60)]
    + [(10, m) for m in range(60)]
    + [(11, m) for m in range(31)]
    + [(13, m) for m in range(1, 60)]
    + [(14, m) for m in range(60)]
    + [(15, 0)]
)
DEFAULT_START = date(2026, 10, 14)


def require(condition, code):
    if not condition:
        raise ValueError(code)


def normal_stock(value):
    name = str(value).strip().upper()
    if re.fullmatch(r"(SH|SZ|BJ)\d{6}", name):
        name = name[2:] + "." + name[:2]
    require(STOCK.fullmatch(name) is not None, "BULK_STOCK_CODE_INVALID")
    return name


def canonical(doc):
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def sha_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_work(work):
    root = Path(work).absolute()
    require(root.name == "qmt_backtest_bulk"
            and root.parent.name == "work"
            and root.parent.parent.name == "ParquetLiveSync"
            and any(p.name == "AStockDataTools" for p in root.parents),
            "BULK_WORK_MUST_BE_PROJECT_PRIVATE")
    for path in (root, *root.parents):
        require(not path.is_symlink(), "BULK_WORK_SYMLINK")
    require(not root.exists() or root.is_dir(), "BULK_WORK_NOT_DIRECTORY")
    return root


def BATCH_ATTEMPTS_ROOT(work):
    root = check_work(work)
    folder = root / "attempts"
    require(not folder.is_symlink(), "BULK_ATTEMPTS_FOLDER_LINKED")
    return folder


def batch_attempt_path(work, start, end, codes):
    """Exactly the same immutable QMT 1m+1d download intent identity for recovery."""
    codes = stock_list(codes)
    identity = hashlib.sha256(canonical({
        "window": [str(start), str(end)], "stocks": codes,
        "periods": ["1m", "1d"]})).hexdigest()[:20]
    return BATCH_ATTEMPTS_ROOT(work) / ("download-" + identity + ".json")


def last_closed_day(now=None):
    stamp = now or datetime.now(CN)
    require(stamp.tzinfo is not None and stamp.utcoffset() is not None,
            "BULK_CLOCK_TZ_REQUIRED")
    stamp = stamp.astimezone(CN)
    end = stamp.date() if (stamp.hour, stamp.minute) >= (16, 30) else stamp.date() - timedelta(days=1)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def requested_window(start, end, now=None, *, historical_gap_repair=False):
    # Historical 10/08–13 was never eligible for general QMT backtest
    # staging. Permit it ONLY to the narrowly scoped 241 recovery pipeline,
    # leaving the original 10/14 scheduler/backtest start unchanged.
    require(type(historical_gap_repair) is bool,
            "BULK_HISTORICAL_GAP_FLAG_INVALID")
    earliest = (date(2026, 10, 8)
                if historical_gap_repair and isinstance(end, date)
                and end <= date(2026, 10, 13)
                else DEFAULT_START)
    require(isinstance(start, date) and isinstance(end, date)
            and earliest <= start <= end <= last_closed_day(now)
            and (end - start).days <= 62,
            "BULK_WINDOW_NOT_CLOSED_OR_TOO_LONG")
    return start, end


def stock_list(raw):
    require(type(raw) in (list, tuple) and 1 <= len(raw) <= 20,
            "BULK_BATCH_MUST_BE_1_TO_20")
    codes = [normal_stock(v) for v in raw]
    require(len(set(codes)) == len(codes), "BULK_STOCK_DUPLICATE")
    return codes


def parse_calendar(raw, start, end):
    from qmt_1m_probe import parse_time
    require(raw is not None and not isinstance(raw, (str, bytes, dict)),
            "BULK_QMT_CALENDAR_INVALID")
    result = set()
    for value in raw:
        value_str = str(value).strip()
        if re.fullmatch(r"\d{8}", value_str):
            day = date.fromisoformat(value_str[:4] + "-" + value_str[4:6]
                                     + "-" + value_str[6:])
        else:
            day = parse_time(value).date()
        require(start <= day <= end and day.weekday() < 5,
                "BULK_QMT_CALENDAR_OUT_OF_WINDOW")
        result.add(day)
    require(result, "BULK_QMT_CALENDAR_EMPTY")
    return sorted(result)



def read_calendar_before_download(xtdata, start, end, *, pause=None):
    """Only retry the READ-ONLY QMT trading-calendar call on known net reset.

    The first history cache write is guarded by an exclusive attempt file
    downstream, and this helper is always invoked BEFORE it is created.
    Do not retry the history download itself, even if its SDK raises 10054.
    """
    if pause is None:
        pause = time_module.sleep
    for retry in range(3):
        try:
            raw = xtdata.get_trading_dates(
                "SH", start_time=start.strftime("%Y%m%d"),
                end_time=end.strftime("%Y%m%d"), count=-1)
            return parse_calendar(raw, start, end)
        except RuntimeError as exc:
            message = str(exc)
            network_reset = ("10054" in message or
                             '"isNetError" : true' in message or
                             '"isNetError": true' in message)
            if not network_reset or retry == 2:
                raise
            pause(1 + retry)
    raise AssertionError("BULK_UNREACHABLE_CALENDAR_RETRY")



def eligible_minute_days(rows, calendar):
    """Classify each calendar stock-day; no padding or invented 09:30."""
    calendar = set(calendar)
    grouped = defaultdict(list)
    for bar in rows:
        dt = datetime.fromisoformat(bar["datetime_cn"]).astimezone(CN)
        require(dt.date() in calendar, "BULK_MINUTE_OUTSIDE_EXCHANGE_CALENDAR")
        grouped[dt.date()].append(bar)
    complete, rejected = {}, {}
    for day in sorted(calendar):
        items = sorted(grouped.get(day, []), key=lambda r: r["datetime_cn"])
        if not items:
            rejected[day.isoformat()] = "NO_MINUTE_DATA"
            continue
        clock = [(datetime.fromisoformat(r["datetime_cn"]).astimezone(CN).hour,
                  datetime.fromisoformat(r["datetime_cn"]).astimezone(CN).minute)
                 for r in items]
        if len(items) != 241 or set(clock) != GRID or len(set(clock)) != 241:
            rejected[day.isoformat()] = "NATIVE_241_GRID_INCOMPLETE"
            continue
        bad = any(
            not all(math.isfinite(float(r[k])) and float(r[k]) > 0
                    for k in FIELDS[:4])
            or float(r["high"]) < max(float(r["open"]), float(r["close"]))
            or float(r["low"]) > min(float(r["open"]), float(r["close"]))
            or not all(math.isfinite(float(r[k])) and float(r[k]) >= 0
                       for k in ("volume", "amount"))
            or (float(r["volume"]) > 0) != (float(r["amount"]) > 0)
            for r in items)
        if bad:
            rejected[day.isoformat()] = "NATIVE_OHLCVA_INVALID"
            continue
        complete[day] = items
    return complete, rejected


def parse_daily_date(value):
    """QMT 1d may index by YYYYMMDD, ISO day, datetime or Unix milliseconds."""
    from qmt_1m_probe import parse_time
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    label = str(value).strip()
    if re.fullmatch(r"\d{8}", label):
        return date.fromisoformat(label[:4] + "-" + label[4:6] + "-" + label[6:])
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", label):
        return date.fromisoformat(label)
    return parse_time(value).date()



def overlap_clock_diagnostic(rows, anchor_day):
    """Observe actual cached 1m labels without pretending 240/169 == 241.

    This is only a diagnostic for paid-source overlap. Production 241 native
    stock-days continue to need a full 241 separate-opening native grid.
    """
    clock = []
    for row in rows:
        timestamp = datetime.fromisoformat(row["datetime_cn"]).astimezone(CN)
        require(timestamp.date() == anchor_day, "BULK_OVERLAP_OUTSIDE_ANCHOR_DAY")
        clock.append((timestamp.hour, timestamp.minute))
    unique = set(clock)
    missing = sorted(GRID - unique)
    extra = sorted(unique - GRID)
    if not rows:
        status = "NO_CACHED_MINUTES"
    elif len(rows) == 241 and len(unique) == 241 and not missing and not extra:
        status = "EXACT_NATIVE_241"
    elif (len(rows) == 240 and len(unique) == 240
          and missing == [(9, 30)] and not extra):
        status = "REAL_240_MISSING_0930"
    else:
        status = "PARTIAL_OR_OFFGRID_NOT_241"
    return {
        "qmt_cached_minute_count": len(rows),
        "qmt_unique_clock_count": len(unique),
        "native_clock_status": status,
        "first_clock": f"{min(clock)[0]:02d}:{min(clock)[1]:02d}" if clock else None,
        "last_clock": f"{max(clock)[0]:02d}:{max(clock)[1]:02d}" if clock else None,
        "missing_241_clock_count": len(missing),
        "missing_clock_first_eight": [f"{h:02d}:{m:02d}" for h, m in missing[:8]],
        "offgrid_clock_count": len(extra),
        "offgrid_clock_first_eight": [f"{h:02d}:{m:02d}" for h, m in extra[:8]],
        "complete_241_source": status == "EXACT_NATIVE_241",
    }


def normalize_daily(frame, code, calendar):
    calendar = set(calendar)
    accepted, rejected, seen = {}, {}, set()
    if frame is None or not hasattr(frame, "iterrows"):
        return {}, {d.isoformat(): "NO_DAILY_DATA" for d in calendar}
    require(set(FIELDS).issubset(set(frame.columns)), "BULK_QMT_DAY_FIELDS_MISSING")
    for index, item in frame.iterrows():
        day = parse_daily_date(item["time"] if "time" in frame.columns else index)
        require(day in calendar, "BULK_QMT_DAY_OUTSIDE_CALENDAR")
        require(day not in seen, "BULK_QMT_DAY_DUPLICATE")
        seen.add(day)
        vals = {key: float(item[key]) for key in FIELDS}
        if (any(not math.isfinite(v) for v in vals.values())
                or min(vals[k] for k in FIELDS[:4]) <= 0
                or vals["high"] < max(vals["open"], vals["close"])
                or vals["low"] > min(vals["open"], vals["close"])
                or vals["volume"] < 0 or vals["amount"] < 0
                or (vals["volume"] > 0) != (vals["amount"] > 0)):
            rejected[day.isoformat()] = "QMT_DAILY_OHLCVA_INVALID"
            continue
        accepted[day] = {"ts": int(datetime.combine(day, time(0), CN).timestamp() * 1000),
                         "symbol": code.split(".")[1] + code.split(".")[0], **vals}
    for day in calendar:
        if day not in accepted and day.isoformat() not in rejected:
            rejected[day.isoformat()] = "NO_DAILY_DATA"
    return accepted, rejected


def minute_records(accepted, code):
    canonical_symbol = code.split(".")[1] + code.split(".")[0]
    rows = []
    for day in sorted(accepted):
        for r in accepted[day]:
            rows.append({
                "ts": int(datetime.fromisoformat(r["datetime_cn"]).timestamp() * 1000),
                "symbol": canonical_symbol,
                **{key: float(r[key]) for key in FIELDS},
            })
    return rows


def _write_once(path, body):
    """Exclusive create: partial bytes stay for explicit review, never overwrite."""
    require(not path.exists() and not path.is_symlink(), "BULK_EXISTING_FILE_REVIEW")
    with path.open("xb") as out:
        out.write(body)
        out.flush()
        os.fsync(out.fileno())


def save_private(work, period, code, start, end, rows, coverage):
    """Immutable native-unit Parquet + explicit zero-row gap receipt, no paid merge."""
    root = check_work(work)
    require(period in PERIOD and normal_stock(code) == code,
            "BULK_INVALID_OUTPUT_IDENTITY")
    dest_dir = root / "shards" / PERIOD[period]
    for parent in (root, root / "shards", dest_dir):
        require(not parent.is_symlink(), "BULK_OUTPUT_LINKED")
        parent.mkdir(parents=True, exist_ok=True)
    stem = f"{start:%Y%m%d}-{end:%Y%m%d}-{code.replace('.', '_')}"
    data_path = dest_dir / (stem + ".parquet")
    receipt_path = dest_dir / (stem + ".receipt.json")
    source_digest = hashlib.sha256(canonical(rows)).hexdigest()
    if receipt_path.exists():
        require(receipt_path.is_file() and not receipt_path.is_symlink(),
                "BULK_EXISTING_RECEIPT_UNSAFE")
        stored = json.loads(receipt_path.read_bytes())
        has_data = bool(rows)
        require((data_path.is_file() and not data_path.is_symlink()) if has_data
                else (not data_path.exists() and not data_path.is_symlink()),
                "BULK_EXISTING_PAIR_BROKEN")
        require(stored.get("format") == FORMAT
                and stored.get("stock") == code and stored.get("period") == period
                and stored.get("window") == [str(start), str(end)]
                and (stored.get("sha256") == sha_file(data_path) if has_data
                     else stored.get("sha256") is None)
                and stored.get("coverage") == coverage
                and stored.get("rows") == len(rows)
                and stored.get("source_content_sha256") == source_digest,
                "BULK_PRIOR_RECEIPT_CHANGED")
        return {"stock": code, "period": period,
                "status": "REUSED_SHA_VERIFIED" if has_data else "REUSED_NO_QUALIFIED_ROWS",
                "rows": len(rows), "sha256": stored["sha256"],
                "coverage": coverage}
    require(not data_path.exists() and not receipt_path.exists(),
            "BULK_UNRECEIPTED_FILE_REVIEW")
    doc = {"format": FORMAT, "stock": code, "period": period,
           "window": [str(start), str(end)], "rows": len(rows),
           "sha256": None, "coverage": coverage,
           "source_content_sha256": source_digest,
           "source": "QMT_NATIVE_NONE_ADJUSTMENT",
           "purchased_units_certified": False,
           "backtest_canonical_promotion_authorized": False,
           "market_files_written": False}
    if not rows:
        _write_once(receipt_path, canonical(doc))
        return {"stock": code, "period": period, "status": "NO_QUALIFIED_ROWS",
                "rows": 0, "coverage": coverage}
    import pyarrow as pa
    import pyarrow.parquet as pq
    from qmt_1m_pipeline import PRIVATE_SCHEMA
    table = pa.Table.from_pylist(rows, schema=PRIVATE_SCHEMA)
    require(table.num_rows == len(rows), "BULK_ROW_COUNT_MISMATCH")
    scratch = dest_dir / (stem + ".parquet.part")
    require(not scratch.exists() and not scratch.is_symlink(),
            "BULK_INTERRUPTED_PART_REVIEW")
    pq.write_table(table, scratch, compression="zstd", row_group_size=8192)
    saved = pq.ParquetFile(scratch)
    try:
        require(saved.schema_arrow == PRIVATE_SCHEMA
                and saved.metadata.num_rows == len(rows), "BULK_PARQUET_FOOTER_MISMATCH")
    finally:
        saved.close()
    with scratch.open("rb") as src, data_path.open("xb") as out:
        shutil.copyfileobj(src, out, 1024 * 1024)
        out.flush()
        os.fsync(out.fileno())
    scratch.unlink()
    doc["sha256"] = sha_file(data_path)
    _write_once(receipt_path, canonical(doc))
    return {"stock": code, "period": period, "status": "PRIVATE_NATIVE_STAGE_VERIFIED",
            "rows": len(rows), "sha256": doc["sha256"], "coverage": coverage}


def plan_purchased(root):
    """Only read purchased 09/30 Parquet schema and timestamp footer."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    source = Path(root) / "AllCycleAStockData" / "1min" / "2026-09.parquet"
    require(source.is_file() and not source.is_symlink(), "BULK_PAID_REFERENCE_MISSING")
    pf = pq.ParquetFile(source)
    try:
        schema = pf.schema_arrow
        require(all(key in schema.names for key in ("ts", "symbol", *FIELDS))
                and schema.field("ts").type == pa.int64()
                and schema.field("symbol").type == pa.string()
                and all(schema.field(k).type == pa.float64() for k in FIELDS),
                "BULK_PAID_SCHEMA_MISMATCH")
        rows = pf.metadata.num_rows
    finally:
        pf.close()
    return {"paid_reference": str(source), "paid_source_sha256": sha_file(source),
            "purchased_reference_rows": rows, "canonical_schema_eight_columns": True,
            "purchased_last_real_session_must_be_verified_separately": True}


def read_qmt(xtdata, codes, period, start, end):
    data = xtdata.get_market_data_ex(
        field_list=list(FIELDS), stock_list=codes, period=period,
        start_time=start.strftime("%Y%m%d"), end_time=end.strftime("%Y%m%d"),
        count=-1, dividend_type="none", fill_data=False)
    require(type(data) is dict, "BULK_QMT_RETURN_SHAPE_INVALID")
    return data


def run(root, work, start, end, codes, *, action="plan",
        download=False, allow_cache_mutation=False, xtdata=None, emit=print):
    from qmt_1m_probe import normalize_frame
    requested_window(start, end)
    codes = stock_list(codes)
    check_work(work)
    require(action in ("plan", "overlap", "stage", "stage-cache"), "BULK_ACTION_INVALID")
    require(not download or (action in ("stage", "overlap")
                             and allow_cache_mutation),
            "BULK_DOWNLOAD_TWO_FLAGS_REQUIRED")
    require(not allow_cache_mutation or download,
            "BULK_CACHE_FLAG_WITHOUT_DOWNLOAD")
    if action == "plan":
        paid = plan_purchased(root)
        result = {"status": "BULK_PLAN_READONLY", "window": [str(start), str(end)],
                  "stocks": codes, "max_stocks_per_call": 20,
                  "QMT_history_download_called": False,
                  "market_files_written": False, **paid}
        emit("QMT_BACKTEST_BULK_PLAN=" + json.dumps(result, sort_keys=True))
        return result
    if action == "stage":
        require(download and allow_cache_mutation, "BULK_STAGE_REQUIRES_DOWNLOAD_AUTH")
    if xtdata is None:
        from xtquant import xtdata
    if action == "overlap":
        from minute_paid_calibration import source_day_rows
        from qmt_1m_pipeline import overlap_calibrate
        anchor_day = date(2026, 9, 30)
        if download:
            # The user authorized a SINGLE anchor-day refill, never a
            # historical bulk catch-up. A prior attempt intent is a hard
            # re-entry block even if download_history_data2 raised halfway.
            require(tuple(codes) == ANCHORS,
                    "BULK_CALIBRATION_SYMBOL_NOT_ALLOWED")
            require(hasattr(xtdata, "download_history_data2"),
                    "BULK_QMT_BATCH_DOWNLOAD_API_MISSING")
            paid = plan_purchased(root)
            require(paid["paid_source_sha256"] ==
                    "f2ce503fa3b779f8f1364551b675f56c85c7693818258fb8262a6a5f164b6a53",
                    "BULK_PAID_SEPTEMBER_SOURCE_SHA_CHANGED")
            check_work(work)
            folder = Path(work) / "calibration"
            require(not folder.is_symlink(), "BULK_CALIBRATION_FOLDER_LINKED")
            folder.mkdir(parents=True, exist_ok=True)
            identity = hashlib.sha256(canonical(sorted(codes))).hexdigest()[:16]
            intent = folder / ("qmt-20260930-1m-download-" + identity + ".json")
            _write_once(intent, canonical({
                "format": FORMAT,
                "status": "ONE_TIME_QMT_20260930_DOWNLOAD_ATTEMPT_NOT_SUCCESS_RECEIPT",
                "anchor_date": "2026-09-30",
                "period": "1m",
                "stock_list": codes,
                "paid_reference_sha256": paid["paid_source_sha256"],
                "QMT_cache_mutation_explicitly_authorized": True,
                "purchased_parquet_written": False,
                "rerun_requires_manual_review": True,
            }))
            emit("QMT_BACKTEST_OVERLAP_DOWNLOAD_ATTEMPT=" + json.dumps({
                "date": "2026-09-30", "period": "1m",
                "stocks": codes, "intent": str(intent),
                "cache_mutation_authorized": True,
                "purchased_parquet_written": False,
            }, sort_keys=True))
            xtdata.download_history_data2(
                codes, period="1m", start_time="20260930", end_time="20260930",
                callback=None, incrementally=False)
        raw = read_qmt(xtdata, codes, "1m", anchor_day, anchor_day)
        proof = {}
        for code in codes:
            evidence = {"QMT_history_download_called": bool(download),
                        "purchased_241_append_authorized": False}
            try:
                frame = raw.get(code)
                actual = ([] if frame is None
                          else normalize_frame(frame, code, anchor_day, anchor_day))
                clock = overlap_clock_diagnostic(actual, anchor_day)
                evidence.update(clock)
                if len(actual) < 200 or clock["offgrid_clock_count"]:
                    evidence["status"] = "READONLY_SOURCE_GRID_DIAGNOSIS_ONLY"
                    evidence["reason"] = "QMT_200_COMMON_REAL_BARS_REQUIRED_FOR_CALIBRATION"
                    proof[code] = evidence
                    continue
                # Measure only genuinely observed overlap. A 240 source is
                # useful for clock/unit diagnosis, NEVER proof of native 241.
                original, _, paid_sha = source_day_rows(
                    root, "1min", anchor_day,
                    [code.split(".")[1] + code.split(".")[0]])
                evidence["purchased_source_sha256"] = paid_sha
                gate = overlap_calibrate(code, actual, original)
                evidence["gate"] = gate
                evidence["native_241_paid_timestamp_ready"] = (
                    clock["complete_241_source"] and gate["offset_ms"] == 0)
                evidence["status"] = (
                    "OVERLAP_MEASURED_NATIVE_241" if clock["complete_241_source"]
                    else "OVERLAP_MEASURED_NOT_COMPLETE_241")
            except Exception as exc:
                evidence["status"] = "REVIEW_REQUIRED"
                evidence["reason"] = type(exc).__name__ + ": " + str(exc)[:180]
            proof[code] = evidence
        result = {"status": ("BULK_OVERLAP_AFTER_ONE_TIME_CACHE_DOWNLOAD"
                             if download else "BULK_OVERLAP_READONLY"),
                  "proof": proof,
                  "QMT_history_download_called": bool(download),
                  "QMT_cache_may_have_been_modified": bool(download),
                  "purchased_241_append_authorized": False,
                  "market_files_written": False,
                  "measured_stocks": sum(v.get("status", "").startswith("OVERLAP_MEASURED")
                                         for v in proof.values()),
                  "source_diagnostic_stocks": sum(
                      v.get("status") == "READONLY_SOURCE_GRID_DIAGNOSIS_ONLY"
                      for v in proof.values()),
                  "review_stocks": sum(v.get("status") == "REVIEW_REQUIRED"
                                       for v in proof.values())}
        emit("QMT_BACKTEST_OVERLAP=" + json.dumps(result, sort_keys=True))
        return result
    # Stage download is separately authorized, guarded with a one-time
    # intention receipt. stage-cache rechecks local QMT cache WITHOUT any
    # download; use it after interruption, never blindly retry stage.
    require(action != "stage" or (download and allow_cache_mutation),
            "BULK_STAGE_REQUIRES_DOWNLOAD_AUTH")
    require(action != "stage-cache" or not download,
            "BULK_STAGE_CACHE_MUST_BE_READONLY")
    calendar = read_calendar_before_download(xtdata, start, end)
    if action == "stage":
        require(hasattr(xtdata, "download_history_data2"),
                "BULK_QMT_BATCH_DOWNLOAD_API_MISSING")
        folder = BATCH_ATTEMPTS_ROOT(work)
        folder.mkdir(parents=True, exist_ok=True)
        attempt = batch_attempt_path(work, start, end, codes)
        _write_once(attempt, canonical({
            "format": FORMAT, "status": "QMT_DOWNLOAD_ATTEMPT_NOT_SUCCESS_RECEIPT",
            "window": [str(start), str(end)], "stocks": codes,
            "periods": ["1m", "1d"], "cache_mutation_authorized": True,
            "no_automatic_retry": True, "market_files_written": False}))
        emit("QMT_BACKTEST_BULK_DOWNLOAD_ATTEMPT=" + json.dumps({
            "attempt_file": str(attempt), "stocks": codes,
            "window": [str(start), str(end)], "market_files_written": False,
        }, sort_keys=True))
    outcomes = []
    for period in ("1m", "1d"):
        if action == "stage":
            xtdata.download_history_data2(
                codes, period=period, start_time=start.strftime("%Y%m%d"),
                end_time=end.strftime("%Y%m%d"), callback=None, incrementally=False)
        sources = read_qmt(xtdata, codes, period, start, end)
        for code in codes:
            try:
                if period == "1m":
                    frame = sources.get(code)
                    bars = [] if frame is None else normalize_frame(frame, code, start, end)
                    accepted, rejected = eligible_minute_days(bars, calendar)
                    if frame is None:
                        rejected = {str(day): "QMT_SOURCE_SYMBOL_MISSING"
                                    for day in calendar}
                    rows = minute_records(accepted, code)
                else:
                    accepted, rejected = normalize_daily(sources.get(code), code, calendar)
                    rows = [accepted[d] for d in sorted(accepted)]
                coverage = {"calendar_days": [str(d) for d in calendar],
                            "accepted_days": [str(d) for d in sorted(accepted)],
                            "rejected": dict(sorted(rejected.items()))}
                outcome = save_private(work, period, code, start, end, rows, coverage)
            except Exception as exc:
                outcome = {"stock": code, "period": period, "status": "REVIEW_REQUIRED",
                           "reason": type(exc).__name__ + ":" + str(exc)[:160]}
            outcomes.append(outcome)
            emit("QMT_BACKTEST_BULK_STOCK=" + json.dumps(outcome, sort_keys=True))
    result = {"status": "PRIVATE_NATIVE_STAGE_PARTIAL_OR_COMPLETE",
              "window": [str(start), str(end)],
              "outcomes": len(outcomes),
              "accepted_shards": sum(x["status"] in ("PRIVATE_NATIVE_STAGE_VERIFIED",
                                                     "REUSED_SHA_VERIFIED")
                                     for x in outcomes),
              "review_shards": sum(x["status"] == "REVIEW_REQUIRED" for x in outcomes),
              "empty_shards": sum(x["status"] in
                    ("NO_QUALIFIED_ROWS", "REUSED_NO_QUALIFIED_ROWS")
                    for x in outcomes),
              "QMT_history_download_called": bool(download),
              "QMT_cache_may_have_been_modified": bool(download),
              "market_files_written": False,
              "purchased_units_certified": False,
              "backtest_canonical_promotion_authorized": False}
    emit("QMT_BACKTEST_BULK_COMPLETE=" + json.dumps(result, sort_keys=True))
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path("D:/stock"))
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--action", choices=("plan", "overlap", "stage", "stage-cache"), default="plan")
    ap.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    ap.add_argument("--end", type=date.fromisoformat, default=date(2026, 11, 27))
    ap.add_argument("--stocks", default=",".join(ANCHORS))
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--allow-qmt-cache-mutation", action="store_true")
    args = ap.parse_args(argv)
    try:
        run(args.root, args.work, args.start, args.end, args.stocks.split(","),
            action=args.action, download=args.download,
            allow_cache_mutation=args.allow_qmt_cache_mutation)
        return 0
    except Exception as exc:
        print("QMT_BACKTEST_BULK_REVIEW_REQUIRED=" + json.dumps({
            "status": "REVIEW_REQUIRED", "reason": type(exc).__name__ + ":" + str(exc)[:160],
            "QMT_cache_may_have_been_modified": args.download,
            "market_files_written": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
