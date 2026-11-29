#!/usr/bin/env python3
"""Read-only per-stockday SHA-backed coverage across private QMT 1m/1d/overlay.

Counts real QMT native-241, independently cached QMT 1d and calibrated
backtest minute stockdays separately. Does not infer a missing 1d from 1m.
No QMT SDK calls, history downloads, market writes, or missing bars invented.
"""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path

import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O

FORMAT = "qmt_backtest_stockday_coverage_readonly_v1"


def _source(work, code, start, end, which):
    """Inspect only same-window exact stock immutable receipt + Parquet."""
    base = B.check_work(work)
    folder = (base / "overlay" / "1min") if which == "overlay" else (
        base / "shards" / B.PERIOD[which])
    B.require(not folder.is_symlink(), "COVERAGE_PARENT_SYMLINK")
    stem = f"{start:%Y%m%d}-{end:%Y%m%d}-{code.replace('.', '_')}"
    receipt_path = folder / (stem + ".receipt.json")
    data_path = folder / (stem + ".parquet")
    if not receipt_path.exists():
        B.require(not data_path.exists() and not data_path.is_symlink(),
                  "COVERAGE_UNRECEIPTED_SHARD")
        return None
    receipt = O._load(receipt_path)
    if which == "overlay":
        B.require(receipt.get("format") == O.FORMAT
                  and receipt.get("stock") == code
                  and receipt.get("period") == "1min"
                  and receipt.get("window") == [str(start), str(end)]
                  and receipt.get("status") == "CALIBRATED_ANCHOR_CATEGORY_ONLY"
                  and receipt.get("native_0930_preserved") is True
                  and receipt.get("market_files_written") is False,
                  "COVERAGE_CALIBRATED_RECEIPT_INVALID")
        accepted = receipt.get("accepted_days")
        rejected = receipt.get("rejected_days")
    else:
        B.require(receipt.get("format") == B.FORMAT
                  and receipt.get("stock") == code
                  and receipt.get("period") == which
                  and receipt.get("window") == [str(start), str(end)]
                  and receipt.get("market_files_written") is False,
                  "COVERAGE_RAW_RECEIPT_INVALID")
        accepted = receipt.get("coverage", {}).get("accepted_days")
        rejected = receipt.get("coverage", {}).get("rejected")
    B.require(isinstance(accepted, list) and isinstance(rejected, dict)
              and all(isinstance(x, str) for x in accepted)
              and all(isinstance(k, str) for k in rejected)
              and len(accepted) == len(set(accepted))
              and not (set(accepted) & set(rejected)),
              "COVERAGE_BAD_DAY_PARTITION")
    rows = receipt.get("rows")
    B.require(type(rows) is int and rows >= 0
              and rows == len(accepted) * (1 if which == "1d" else 241),
              "COVERAGE_STOCKDAY_ROW_COUNT_MISMATCH")
    if rows:
        import pyarrow.parquet as pq
        B.require(data_path.is_file() and not data_path.is_symlink()
                  and B.sha_file(data_path) == receipt.get("sha256"),
                  "COVERAGE_PARQUET_SHA_CHANGED")
        pf = pq.ParquetFile(data_path)
        try:
            B.require(pf.metadata.num_rows == rows,
                      "COVERAGE_PARQUET_FOOTER_ROWS_MISMATCH")
        finally:
            pf.close()
    else:
        B.require(not data_path.exists()
                  and receipt.get("sha256") is None
                  and which != "overlay",
                  "COVERAGE_EMPTY_SHARD_MISMATCH")
    calendar = (receipt.get("coverage", {}).get("calendar_days")
                if which != "overlay" else None)
    if calendar is not None:
        B.require(isinstance(calendar, list)
                  and len(calendar) == len(set(calendar))
                  and set(calendar) == set(accepted) | set(rejected),
                  "COVERAGE_CALENDAR_PARTITION_MISMATCH")
    return {"accepted": accepted, "rejected": rejected,
            "calendar": calendar, "sha256": receipt.get("sha256"),
            "calibration_sha256": receipt.get("calibration_sha256"),
            "native_parquet_sha256": receipt.get("native_parquet_sha256")}


def audit(work, start, end, codes):
    B.require(isinstance(start, date) and isinstance(end, date)
              and B.DEFAULT_START <= start <= end
              and (end - start).days <= 62,
              "COVERAGE_WINDOW_INVALID")
    codes = B.stock_list(codes)
    evidence = {}
    calendar_sets = []
    cal_path = B.check_work(work) / "calibration" / O.CAL_NAME
    cal_sha = B.sha_file(cal_path) if cal_path.is_file() and not cal_path.is_symlink() else None
    for code in codes:
        trio = {p: _source(work, code, start, end, p)
                for p in ("1m", "1d", "overlay")}
        for p in ("1m", "1d"):
            if trio[p] is not None:
                calendar_sets.append(set(trio[p]["calendar"]))
        raw = trio["1m"]
        final = trio["overlay"]
        if final is not None:
            B.require(raw is not None
                      and final["accepted"] == raw["accepted"]
                      and final["rejected"] == raw["rejected"]
                      and final["native_parquet_sha256"] == raw["sha256"]
                      and final["calibration_sha256"] == cal_sha,
                      "COVERAGE_OVERLAY_PROVENANCE_MISMATCH")
        evidence[code] = trio
    if calendar_sets:
        B.require(all(dates == calendar_sets[0] for dates in calendar_sets),
                  "COVERAGE_SOURCE_CALENDARS_CONFLICT")
        calendar = sorted(calendar_sets[0])
    else:
        calendar = []
    n = len(codes) * len(calendar)
    counts = {"native_1m": 0, "qmt_1d": 0, "calibrated_overlay_1min": 0}
    examples = []
    per_stock = []
    for code, trio in evidence.items():
        row = {"stock": code}
        for key, p in (("native_1m", "1m"), ("qmt_1d", "1d"),
                       ("calibrated_overlay_1min", "overlay")):
            d = trio[p]
            accepted = set(d["accepted"]) if d else set()
            missing = sorted(set(calendar) - accepted)
            B.require(not d or accepted <= set(calendar),
                      "COVERAGE_ACCEPTED_DAY_OUTSIDE_CALENDAR")
            row[key + "_accepted_days"] = len(accepted)
            row[key + "_missing_days"] = len(missing)
            counts[key] += len(accepted)
            if missing:
                examples.append({"stock": code, "period": key,
                                 "dates": missing[:12],
                                 "reasons": ({x: d["rejected"][x]
                                              for x in missing[:12]
                                              if x in d["rejected"]}
                                             if d else {})})
        per_stock.append(row)
    return {"format": FORMAT, "status": "PRIVATE_STOCKDAY_COVERAGE_READONLY",
            "window": [str(start), str(end)], "stock_count": len(codes),
            "exchange_calendar_days": calendar,
            "expected_stockdays_if_continuously_listed": n,
            "native_1m_complete_stockdays": counts["native_1m"],
            "qmt_1d_observed_stockdays": counts["qmt_1d"],
            "calibrated_overlay_1min_stockdays": counts["calibrated_overlay_1min"],
            "native_1m_gap_stockdays": n-counts["native_1m"],
            "qmt_1d_gap_stockdays": n-counts["qmt_1d"],
            "calibrated_overlay_1min_gap_stockdays": n-counts["calibrated_overlay_1min"],
            "stock_samples": per_stock,
            "gap_examples": examples[:20],
            "calendar_proven": bool(calendar),
            "listed_at_every_date_not_independently_proven": True,
            "qmt_history_download_called": False,
            "market_files_written": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat,
                        default=date(2026, 10, 14))
    parser.add_argument("--end", type=date.fromisoformat,
                        default=date(2026, 11, 27))
    parser.add_argument("--stocks", default=",".join(B.ANCHORS))
    args = parser.parse_args(argv)
    try:
        doc = audit(args.work, args.start, args.end,
                    args.stocks.split(","))
        print("QMT_BACKTEST_STOCKDAY_COVERAGE=" +
              json.dumps(doc, sort_keys=True, ensure_ascii=False))
        return 0
    except Exception as exc:
        print("QMT_BACKTEST_COVERAGE_REVIEW_REQUIRED=" +
              json.dumps({"reason": type(exc).__name__ + ": " + str(exc)[:250],
                          "market_files_written": False,
                          "qmt_history_download_called": False},
                         sort_keys=True, ensure_ascii=False))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
