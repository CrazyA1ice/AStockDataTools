#!/usr/bin/env python3
"""Offline proofs of exact stockday gaps and receipt tamper detection."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O
import qmt_backtest_stockday_coverage as C


class StockdayCoverageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = (Path(self.tmp.name) / "AStockDataTools"
                     / "ParquetLiveSync" / "work" / "qmt_backtest_bulk")
        self.start = date(2026, 11, 12)
        self.end = date(2026, 11, 13)
        self.code = "000001.SZ"
        self.calendar = [self.start, self.end]

    def tearDown(self):
        self.tmp.cleanup()

    def _days(self, period, accepted, rejected=None):
        accepted = list(accepted)
        rejected = rejected or {str(day): "NO_DAILY_DATA" if period == "1d"
                                  else "NO_MINUTE_DATA"
                                for day in self.calendar if day not in accepted}
        coverage = {"calendar_days": [str(d) for d in self.calendar],
                    "accepted_days": [str(d) for d in accepted],
                    "rejected": rejected}
        rows = []
        symbol = "SZ000001"
        if period == "1m":
            for day in accepted:
                for h, m in sorted(B.GRID):
                    stamp = datetime(day.year, day.month, day.day,
                                     h, m, tzinfo=B.CN)
                    rows.append({"ts": int(stamp.timestamp()*1000),
                                 "symbol": symbol,
                                 "open": 10., "high": 11.,
                                 "low": 9., "close": 10.,
                                 "volume": 100., "amount": 1000.})
        else:
            for day in accepted:
                stamp = datetime(day.year, day.month, day.day, tzinfo=B.CN)
                rows.append({"ts": int(stamp.timestamp()*1000),
                             "symbol": symbol,
                             "open": 10., "high": 11.,
                             "low": 9., "close": 10.,
                             "volume": 100., "amount": 1000.})
        return B.save_private(self.work, period, self.code,
                              self.start, self.end, rows, coverage)

    def _overlay(self):
        raw = self.work / "shards" / "1min" / "20261112-20261113-000001_SZ.parquet"
        raw_receipt = O._load(raw.with_name(raw.stem + ".receipt.json"))
        cal = self.work / "calibration" / O.CAL_NAME
        cal.parent.mkdir(parents=True, exist_ok=True)
        B._write_once(cal, B.canonical({"fake_test_calibration": True}))
        folder = self.work / "overlay" / "1min"
        folder.mkdir(parents=True, exist_ok=True)
        dst = folder / raw.name
        shutil.copyfile(raw, dst)
        receipt = {"format": O.FORMAT,
                   "stock": self.code, "period": "1min",
                   "status": "CALIBRATED_ANCHOR_CATEGORY_ONLY",
                   "window": [str(self.start), str(self.end)],
                   "accepted_days": raw_receipt["coverage"]["accepted_days"],
                   "rejected_days": raw_receipt["coverage"]["rejected"],
                   "native_parquet_sha256": B.sha_file(raw),
                   "calibration_sha256": B.sha_file(cal),
                   "native_0930_preserved": True,
                   "market_files_written": False,
                   "sha256": B.sha_file(dst), "rows": 482}
        B._write_once(folder / "20261112-20261113-000001_SZ.receipt.json",
                      B.canonical(receipt))

    def _audit(self):
        return C.audit(self.work, self.start, self.end, [self.code])

    def test_01_missing_receipts_never_claim_trading_calendar(self):
        result = self._audit()
        self.assertFalse(result["calendar_proven"])
        self.assertEqual(result["expected_stockdays_if_continuously_listed"], 0)
        self.assertEqual(result["calibrated_overlay_1min_stockdays"], 0)

    def test_02_real_minute_and_day_gap_count_separately(self):
        self._days("1m", self.calendar)
        self._days("1d", [self.start])
        result = self._audit()
        self.assertEqual(result["native_1m_complete_stockdays"], 2)
        self.assertEqual(result["qmt_1d_observed_stockdays"], 1)
        self.assertEqual(result["qmt_1d_gap_stockdays"], 1)
        self.assertEqual(result["calibrated_overlay_1min_stockdays"], 0)
        self.assertIn({"stock": self.code, "period": "qmt_1d",
                       "dates": ["2026-11-13"],
                       "reasons": {"2026-11-13": "NO_DAILY_DATA"}},
                      result["gap_examples"])

    def test_03_overlay_counts_241_exact_derived_stockdays(self):
        self._days("1m", self.calendar)
        self._days("1d", [self.start])
        self._overlay()
        result = self._audit()
        self.assertEqual(result["calibrated_overlay_1min_stockdays"], 2)
        self.assertEqual(result["native_1m_gap_stockdays"], 0)
        self.assertEqual(result["qmt_1d_gap_stockdays"], 1)
        self.assertFalse(result["market_files_written"])
        self.assertFalse(result["qmt_history_download_called"])

    def test_04_source_byte_tamper_is_fatal(self):
        self._days("1m", self.calendar)
        path = (self.work / "shards" / "1min"
                / "20261112-20261113-000001_SZ.parquet")
        path.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "COVERAGE_PARQUET_SHA_CHANGED"):
            self._audit()

    def test_05_conflicting_calendar_is_fatal(self):
        self._days("1m", self.calendar)
        self._days("1d", [self.start])
        path = (self.work / "shards" / "day"
                / "20261112-20261113-000001_SZ.receipt.json")
        rec = O._load(path)
        rec["coverage"]["calendar_days"] = ["2026-11-12"]
        rec["coverage"]["rejected"] = {}
        path.write_bytes(B.canonical(rec))
        with self.assertRaisesRegex(ValueError, "COVERAGE_SOURCE_CALENDARS_CONFLICT"):
            self._audit()

    def test_06_tampered_calibration_provenance_is_fatal(self):
        self._days("1m", self.calendar)
        self._overlay()
        path = (self.work / "overlay" / "1min"
                / "20261112-20261113-000001_SZ.receipt.json")
        rec = O._load(path)
        rec["calibration_sha256"] = "fake"
        path.write_bytes(B.canonical(rec))
        with self.assertRaisesRegex(ValueError, "COVERAGE_OVERLAY_PROVENANCE_MISMATCH"):
            self._audit()

    def test_07_zero_data_day_is_receipted_not_fabricated(self):
        self._days("1m", [self.start])
        self._days("1d", [])
        result = self._audit()
        self.assertEqual(result["native_1m_complete_stockdays"], 1)
        self.assertEqual(result["qmt_1d_observed_stockdays"], 0)
        self.assertEqual(result["qmt_1d_gap_stockdays"], 2)

    def test_08_never_return_false_full_coverage_on_unmatched_calendars(self):
        self._days("1m", self.calendar)
        self._days("1d", [self.end])
        # This is valid and distinctly shows full 1m, partial day coverage.
        result = self._audit()
        self.assertEqual(result["native_1m_complete_stockdays"], 2)
        self.assertEqual(result["qmt_1d_gap_stockdays"], 1)
        self.assertEqual(result["stock_samples"][0]["qmt_1d_missing_days"], 1)


if __name__ == "__main__":
    unittest.main()
