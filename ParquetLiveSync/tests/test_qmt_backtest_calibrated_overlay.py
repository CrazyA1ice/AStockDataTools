#!/usr/bin/env python3
"""Offline synthetic tests for purchased-first, SHA-gated backtest patch layer."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O


class CacheFrame:
    columns = list(B.FIELDS)

    def __init__(self, day, *, limit=241):
        self.day = day
        self.limit = limit

    def iterrows(self):
        for h, m in sorted(B.GRID)[:self.limit]:
            stamp = datetime(self.day.year, self.day.month, self.day.day,
                             h, m, tzinfo=B.CN)
            row = {"open": 10.0, "high": 10.1, "low": 9.9,
                   "close": 10.0, "volume": 100.0, "amount": 1000.0}
            yield int(stamp.timestamp() * 1000), row


def native(day, code):
    from qmt_1m_probe import normalize_frame
    from collections import defaultdict
    bars = normalize_frame(CacheFrame(day), code, day, day)
    return B.minute_records({day: bars}, code)


def gate(code):
    from qmt_1m_pipeline import category
    return {"symbol": code, "category": category(code), "offset_ms": 0,
            "price_fit": 0.99, "overlap_pairs": 241,
            "volume": {"factor": 100.0, "inlier_fraction": .99},
            "amount": {"factor": 1.0, "inlier_fraction": .99}}


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "AStockDataTools"
        self.work = self.home / "ParquetLiveSync" / "work" / "qmt_backtest_bulk"
        self.root = Path(self.tmp.name) / "stock"
        self.day = date(2026, 10, 14)
        self.anchor = date(2026, 9, 30)
        self.paid = {"paid_source_sha256": O.PAID_SHA}

    def tearDown(self):
        self.tmp.cleanup()

    def _seal(self, *, incomplete=None):
        raw = {code: CacheFrame(self.anchor,
                               limit=240 if code == incomplete else 241)
               for code in B.ANCHORS}
        with patch.object(B, "plan_purchased", return_value=self.paid), \
             patch.object(B, "read_qmt", return_value=raw), \
             patch("minute_paid_calibration.source_day_rows",
                   return_value=({}, None, O.PAID_SHA)), \
             patch("qmt_1m_pipeline.overlap_calibrate", side_effect=lambda code, *_: gate(code)):
            return O.seal(self.root, self.work, reader=object())

    def _native(self, code="600000.SH"):
        records = native(self.day, code)
        coverage = {"calendar_days": [str(self.day)],
                    "accepted_days": [str(self.day)], "rejected": {}}
        return B.save_private(self.work, "1m", code, self.day, self.day,
                              records, coverage)

    def _build(self, codes=None):
        with patch.object(B, "plan_purchased", return_value=self.paid):
            return O.build(self.root, self.work, self.day, self.day,
                           codes or ["600000.SH"])

    def _query(self, start, end):
        with patch.object(B, "plan_purchased", return_value=self.paid):
            return O.query(self.root, self.work, "600000.SH", start, end)

    def test_01_calibration_is_241_and_has_all_three_categories(self):
        result = self._seal()
        self.assertEqual(result["status"], "OVERLAY_REAL_CALIBRATION_SEALED")
        self.assertEqual(result["categories"], ["SH_OTHER", "STAR", "SZ"])
        payload = O._load(O._cal_path(self.work))
        self.assertEqual(payload["paid_reference_sha256"], O.PAID_SHA)
        self.assertTrue(payload["bj_not_calibrated"])
        self.assertEqual(payload["volume_factor"], 100)

    def test_02_reuse_identical_seal_preserves_sha(self):
        original = self._seal()
        same = self._seal()
        self.assertEqual(same["sha256"], original["sha256"])

    def test_03_missing_0930_never_sealed_as_full_241(self):
        with self.assertRaisesRegex(ValueError, "OVERLAY_ANCHOR_NOT_NATIVE_241"):
            self._seal(incomplete="688001.SH")
        self.assertFalse(O._cal_path(self.work).exists())

    def test_04_tampered_calibration_category_refused(self):
        self._seal()
        file = O._cal_path(self.work)
        payload = O._load(file)
        del payload["categories"]["STAR"]
        file.write_bytes(B.canonical(payload))
        with patch.object(B, "plan_purchased", return_value=self.paid):
            with self.assertRaisesRegex(ValueError, "OVERLAY_SEALED_CALIBRATION_INVALID"):
                O.load_cal(self.root, self.work)

    def test_05_native_241_has_separate_opening(self):
        records = native(self.day, "600000.SH")
        self.assertEqual(len(records), 241)
        self.assertEqual(records[1]["ts"] - records[0]["ts"], 60000)

    def test_06_build_real_native_private_to_paid_volume_units(self):
        self._seal()
        self._native()
        report = self._build()
        self.assertEqual(report["results"][0]["status"], "CALIBRATED_PRIVATE_SHARD")
        self.assertEqual(report["results"][0]["rows"], 241)
        output = self.work / "overlay" / "1min" / "20261014-20261014-600000_SH.parquet"
        import pyarrow.parquet as pq
        bar = pq.read_table(output).slice(0, 1).to_pylist()[0]
        self.assertEqual(bar["volume"], 10000)
        self.assertEqual(bar["amount"], 1000)
        self.assertEqual(bar["symbol"], "SH600000")
        self.assertFalse(report["market_files_written"])

    def test_07_calibrated_build_is_idempotent(self):
        self._seal()
        self._native()
        first = self._build()
        second = self._build()
        self.assertEqual(first["results"][0]["sha256"],
                         second["results"][0]["sha256"])
        self.assertEqual(second["results"][0]["status"],
                         "REUSED_CALIBRATED")

    def test_08_bj_not_admitted_from_three_sample_gate(self):
        self._seal()
        self._native("920021.BJ")
        result = self._build(["920021.BJ"])
        self.assertEqual(result["results"][0]["status"], "ISOLATED")
        self.assertIn("NOT_CALIBRATED", result["results"][0]["reason"])

    def test_09_corrupt_native_source_is_isolated(self):
        self._seal()
        self._native()
        filename = self.work / "shards" / "1min" / "20261014-20261014-600000_SH.parquet"
        filename.write_bytes(b"tampered")
        result = self._build()
        self.assertEqual(result["results"][0]["status"], "ISOLATED")
        self.assertIn("OVERLAY_RAW_SHA_INVALID", result["results"][0]["reason"])

    def test_10_raw_partial_169_never_promoted(self):
        self._seal()
        rows = native(self.day, "600000.SH")[:169]
        coverage = {"calendar_days": [str(self.day)],
                    "accepted_days": [str(self.day)], "rejected": {}}
        B.save_private(self.work, "1m", "600000.SH",
                       self.day, self.day, rows, coverage)
        result = self._build()
        self.assertEqual(result["results"][0]["status"], "ISOLATED")

    def test_11_query_qmt_overlay_returns_scaled_rows(self):
        self._seal()
        self._native()
        self._build()
        result = self._query(self.day, self.day)
        self.assertEqual(result["total_rows"], 241)
        self.assertEqual(result["purchased_rows"], 0)
        self.assertEqual(result["calibrated_qmt_rows"], 241)
        self.assertEqual(result["rows"][0]["volume"], 10000)

    def test_12_query_purchased_prefix_excludes_legacy_240_suffix(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        from qmt_1m_pipeline import PRIVATE_SCHEMA
        self._seal()
        self._native()
        self._build()
        previous = date(2026, 10, 13)
        prefix = native(previous, "600000.SH")
        # Simulate a pre-existing October 240-bar private product month.
        legacy = native(self.day, "600000.SH")[1:]
        folder = self.root / "AllCycleAStockData" / "1min"
        folder.mkdir(parents=True)
        pq.write_table(pa.Table.from_pylist(prefix + legacy,
                                            schema=PRIVATE_SCHEMA),
                       folder / "2026-10.parquet")
        result = self._query(previous, self.day)
        self.assertEqual(result["purchased_rows"], 241)
        self.assertEqual(result["calibrated_qmt_rows"], 241)
        self.assertEqual(result["total_rows"], 482)
        self.assertEqual(result["rows"][241]["volume"], 10000)

    def test_13_query_overlay_sha_tamper_refused(self):
        self._seal()
        self._native()
        self._build()
        output = self.work / "overlay" / "1min" / "20261014-20261014-600000_SH.parquet"
        output.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "OVERLAY_QUERY_PARQUET_SHA_CHANGED"):
            self._query(self.day, self.day)

    def test_14_query_without_calibration_refused_after_cutover(self):
        with self.assertRaisesRegex(ValueError, "OVERLAY_FILE_MISSING_OR_LINKED"):
            self._query(self.day, self.day)

    def test_15_overlay_query_empty_is_truthful(self):
        self._seal()
        result = self._query(self.day, self.day)
        self.assertEqual(result["total_rows"], 0)
        self.assertTrue(result["missing_stockdays_not_fabricated"])


    def test_16_changed_anchor_factor_rejected_on_load(self):
        self._seal()
        file = O._cal_path(self.work)
        payload = O._load(file)
        payload["categories"]["SZ"]["gate"]["volume"]["factor"] = 1.0
        file.write_bytes(B.canonical(payload))
        with patch.object(B, "plan_purchased", return_value=self.paid):
            with self.assertRaisesRegex(ValueError, "OVERLAY_SEALED_ANCHOR_GATE_INVALID"):
                O.load_cal(self.root, self.work)

    def test_17_build_no_native_source_only_isolates_one_stock(self):
        self._seal()
        report = self._build()
        self.assertEqual(report["results"][0]["status"], "ISOLATED")
        self.assertIn("OVERLAY_FILE_MISSING_OR_LINKED",
                      report["results"][0]["reason"])
        self.assertFalse(report["market_files_written"])


if __name__ == "__main__":
    unittest.main()
