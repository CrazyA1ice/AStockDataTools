#!/usr/bin/env python3
"""Read-only nine-day QMT *local* 1m DAT provenance probe for three anchors.

Classifies previously unproven 2026-11-13..25 physical-date coverage. Does
NOT download QMT, write source receipts or claim all-stock source fitness.
An SDK local-data read might maintain SDK-internal state/logs, but this
script does not request downloads, connect, or modify DAT / market files.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path

import qmt_1m_pipeline as P
import qmt_local_dat_241_native_readonly as N


FORMAT = "astock_paid241_nov_9day_qmt_local_native_probe_readonly_v1"
SAFE_ERRORS = frozenset({
    "QMT_NATIVE_READONLY_ROOT_INVALID",
    "QMT_NATIVE_READONLY_ANCHORS_INVALID",
    "QMT_NATIVE_READONLY_DATES_INVALID",
    "QMT_NATIVE_READONLY_XTQUANT_UNAVAILABLE",
    "QMT_NATIVE_READONLY_XTQUANT_IMPORT_FAILED",
    "QMT_NATIVE_READONLY_DUPLICATE_DAT_VARIANTS",
    "QMT_NATIVE_READONLY_DATE_WINDOW_DRIFT",
    "QMT_NATIVE_READONLY_UNPAIRED_TURNOVER",
    "QMT_NATIVE_READONLY_DAT_CHANGED_DURING_READ",
})


def safe_error(exc):
    # Do not echo arbitrary SDK exceptions, local paths or market values.
    value = str(exc)
    if type(exc) is ValueError and value in SAFE_ERRORS:
        return value
    return "QMT_NATIVE_READONLY_UNKNOWN_ERROR_REVIEW_REQUIRED"
DAYS = tuple(date.fromisoformat(day) for day in (
    "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18",
    "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24",
    "2026-11-25",
))
ANCHORS = N.CODES



def source_path(root, code):
    """Resolve only two documented QMT native DAT spellings for an anchor."""
    number, market = code.split(".")
    if code not in ANCHORS:
        raise ValueError("QMT_NATIVE_READONLY_ANCHORS_INVALID")
    base = Path(root) / market / "60"
    choices = (base / (number + ".DAT"), base / (code + ".DAT"))
    existing = [path for path in choices if path.is_file() or path.is_symlink()]
    if len(existing) > 1:
        raise ValueError("QMT_NATIVE_READONLY_DUPLICATE_DAT_VARIANTS")
    return existing[0] if existing else choices[0]


def _clock_missing_intervals(missing):
    """Bounded display of missing official-minute LABELS, no market values.

    Split across midday and preserve exact per-interval missing-bar counts.
    Do not print large lists of potentially private source timestamps.
    """
    ranges = []
    for hour, minute in missing:
        pos = hour * 60 + minute
        label = f"{hour:02d}:{minute:02d}"
        if ranges and pos == ranges[-1]["last_pos"] + 1:
            ranges[-1]["end"] = label
            ranges[-1]["count"] += 1
            ranges[-1]["last_pos"] = pos
        else:
            ranges.append({"start": label, "end": label,
                           "count": 1, "last_pos": pos})
    return ([{"start": x["start"], "end": x["end"], "count": x["count"]}
             for x in ranges[:6]], len(ranges))


def classify(rows, day):
    """Strict physical 241/240 clock census, not a daily-value admission."""
    selected = [r for r in rows
                if datetime.fromtimestamp(r["ts"] / 1000, N.CN).date() == day]
    ticks = [datetime.fromtimestamp(r["ts"] / 1000, N.CN)
             for r in selected]
    clock = [(stamp.hour, stamp.minute) for stamp in ticks]
    full = sorted(P.GRID)
    full_set = set(full)
    observed = set(clock)
    missing = [stamp for stamp in full if stamp not in observed]
    missing_examples, missing_interval_total = _clock_missing_intervals(missing)
    extra = sum(stamp not in full_set for stamp in clock)
    minute_precision = all(stamp.second == 0 and stamp.microsecond == 0
                           for stamp in ticks)
    if not selected:
        state = "NATIVE_LOCAL_NO_ROWS_FOR_DATE"
    elif minute_precision and clock == full:
        state = "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED"
    elif minute_precision and clock == full[1:]:
        state = "NATIVE_LOCAL_240_NO_SEPARATE_0930"
    else:
        state = "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED"
    return {
        "day": day.isoformat(),
        "bars": len(selected),
        "first_minute_label": (f"{clock[0][0]:02d}:{clock[0][1]:02d}"
                               if clock else None),
        "last_minute_label": (f"{clock[-1][0]:02d}:{clock[-1][1]:02d}"
                              if clock else None),
        "missing_official_grid_bars": len(missing),
        "missing_official_grid_intervals": missing_examples,
        "missing_interval_total": missing_interval_total,
        "offgrid_bars": extra,
        "observed_grid_is_strict_suffix": bool(clock) and minute_precision
            and len(clock) < len(full) and clock == full[len(full)-len(clock):],
        "grid_status": state,
        "separate_0930": state == "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED",
        "date_market_241_admission_certified": False,
    }


def run(root, *, codes=ANCHORS, days=DAYS, reader=None, emit=print,
        diagnostic=None):
    """One local xtdata read per existing DAT, with before/after SHA guard.

    diagnostic is an optional caller-owned dict of fixed, non-sensitive phase
    labels only. It is never persisted to the actual data workspace.
    """
    def checkpoint(stage, anchor_index=0):
        if diagnostic is not None:
            diagnostic["failed_stage"] = stage
            diagnostic["anchor_index"] = anchor_index

    checkpoint("INPUT")
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("QMT_NATIVE_READONLY_ROOT_INVALID")
    if (not codes or len(codes) > len(ANCHORS) or len(set(codes)) != len(codes)
            or any(code not in ANCHORS for code in codes)):
        raise ValueError("QMT_NATIVE_READONLY_ANCHORS_INVALID")
    if (not days or len(days) > len(DAYS) or len(set(days)) != len(days)
            or any(day not in DAYS for day in days)):
        raise ValueError("QMT_NATIVE_READONLY_DATES_INVALID")
    checkpoint("XTQUANT_IMPORT")
    if reader is None:
        try:
            from xtquant import xtdata
            reader = xtdata.get_local_data
        except (ImportError, OSError) as exc:
            raise ValueError("QMT_NATIVE_READONLY_XTQUANT_UNAVAILABLE") from exc
        except Exception as exc:
            # Certain vendor SDK versions use a bare Exception for failed
            # service/DLL initialization. Never expose that raw message.
            raise ValueError("QMT_NATIVE_READONLY_XTQUANT_IMPORT_FAILED") from exc
    ordered = sorted(days)
    first, last = ordered[0], ordered[-1]
    counts = Counter()
    results = []
    for anchor_index, code in enumerate(codes, start=1):
        checkpoint("SOURCE_SELECTION", anchor_index)
        path = source_path(root, code)
        if not path.is_file() or path.is_symlink():
            record = {
                "stock": code,
                "status": "NATIVE_LOCAL_DAT_MISSING_NOT_CERTIFIED",
                "dates": [],
                "market_modified": False,
                "production_merge_authorized": False,
            }
            results.append(record)
            counts[record["status"]] += 1
            emit("QMT_LOCAL_NATIVE_SOURCE=" + json.dumps(record, sort_keys=True))
            continue
        checkpoint("SOURCE_SHA_BEFORE", anchor_index)
        before = N.fingerprint(path)
        failure_stage = None
        try:
            try:
                checkpoint("SDK_LOCAL_READ", anchor_index)
                # The ONLY SDK action is reading the user's existing local
                # 1m DAT. No get_market_data_ex/download_history_data.
                loaded = reader(
                    field_list=list(N.FIELDS) + ["time"],
                    stock_list=[code], period="1m",
                    start_time=first.strftime("%Y%m%d") + "000000",
                    end_time=last.strftime("%Y%m%d") + "235959",
                    count=-1, dividend_type="none", fill_data=False,
                    data_dir=str(root))
                checkpoint("SDK_RETURN_NORMALIZATION", anchor_index)
                bars, shape = N.normalize(loaded, code)
                if shape not in ("XT_FIELD_BY_STOCK_TIMES", "XT_STOCK_FRAME"):
                    # Empty/unsupported SDK shapes cannot establish absence
                    # of actual QMT native minute bars on any target date.
                    bars = None
                    shape = "NATIVE_LOCAL_UNSUPPORTED_SDK_RETURN_NOT_CERTIFIED"
            except Exception:
                # Some QMT SDK implementations raise base Exception rather
                # than RuntimeError. A failed read is NOT a no-data result.
                # Never print the raw SDK message or skip DAT mutation check.
                bars, shape = None, "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED"
            if bars is not None:
                if any(datetime.fromtimestamp(b["ts"] / 1000, N.CN).date()
                       < first or datetime.fromtimestamp(b["ts"] / 1000, N.CN).date()
                       > last for b in bars):
                    raise ValueError("QMT_NATIVE_READONLY_DATE_WINDOW_DRIFT")
                if any((float(b["volume"]) > 0) != (float(b["amount"]) > 0)
                       for b in bars):
                    raise ValueError("QMT_NATIVE_READONLY_UNPAIRED_TURNOVER")
            per_day = ([classify(bars, day) for day in ordered]
                       if bars is not None else [])
            record = {
                "stock": code,
                "status": shape,
                "source_dat_sha256": before["sha256"],
                "dates": per_day,
                "full_241_grid_date_count": sum(
                    item["grid_status"] == "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED"
                    for item in per_day),
                "market_modified": False,
                "qmt_download_called": False,
                "all_stock_241_month_source_certified": False,
                "production_merge_authorized": False,
            }
        except Exception:
            # Record the original failure phase. The mandatory post-read
            # hash may itself fail, in which case THAT phase takes priority.
            failure_stage = (diagnostic.get("failed_stage")
                             if diagnostic is not None else None)
            raise
        finally:
            checkpoint("SOURCE_SHA_AFTER", anchor_index)
            after = N.fingerprint(path)
            if after != before:
                raise ValueError("QMT_NATIVE_READONLY_DAT_CHANGED_DURING_READ")
            if failure_stage is not None:
                checkpoint(failure_stage, anchor_index)
        checkpoint("REPORT_OUTPUT", anchor_index)
        results.append(record)
        if not record["dates"]:
            # An SDK or schema failure is not missing data; make that
            # classification visible in the aggregate summary as well.
            counts[record["status"]] += 1
        for item in record["dates"]:
            counts[item["grid_status"]] += 1
        emit("QMT_LOCAL_NATIVE_SOURCE=" + json.dumps(record, sort_keys=True))
    summary = {
        "format": FORMAT, "target_dates": [x.isoformat() for x in ordered],
        "stocks_probed": len(codes),
        "source_status_counts": dict(sorted(counts.items())),
        "qmt_download_called": False,
        "no_tick_source_read": True,
        "market_files_written": False,
        "original_dat_modified": False,
        "legacy_240_month_modified": False,
        "purchased_original_modified": False,
        "all_stock_241_month_source_certified": False,
        "migration_apply_authorized": False,
        "status": "NATIVE_CACHE_GRID_INVENTORY_ONLY_NOT_SOURCE_ADMISSION",
    }
    emit("QMT_LOCAL_NATIVE_241_SUMMARY=" + json.dumps(summary, sort_keys=True))
    return summary


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data-dir", required=True, type=Path)
    args = cli.parse_args(argv)
    diagnostic = {}
    try:
        run(args.data_dir, diagnostic=diagnostic)
        return 0
    except Exception as exc:
        # Do not print raw exception strings (path/price/symbol leakage).
        print(json.dumps({
            "status": "QMT_NATIVE_LOCAL_SOURCE_REVIEW_REQUIRED",
            "exception_type": type(exc).__name__,
            "failure_code": safe_error(exc),
            "failed_stage": diagnostic.get("failed_stage", "INPUT"),
            "anchor_index": diagnostic.get("anchor_index", 0),
            "market_files_written": False,
            "migration_apply_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
