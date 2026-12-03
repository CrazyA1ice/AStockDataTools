#!/usr/bin/env python3
"""Pure and mocked no-download paid241 Nov gap cache-stage regressions."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import paid241_nov_missing_cache_stage as R

OLD = {
    ("2026-11-13", "SH600000"),
    ("2026-11-13", "SZ000001"),
    ("2026-11-16", "SZ000001"),
}
CODE = "600000.SH"
DAY = date(2026, 11, 13)


class NovCacheRecoveryTests(unittest.TestCase):
    def test_01_plans_only_true_missing_key_not_covered(self):
        jobs, count = R.jobs_for_missing(
            OLD, {("2026-11-13", "SH600000")}, set())
        self.assertEqual(count, 2)
        self.assertEqual(jobs, [
            {"day": "2026-11-13", "stocks": ["000001.SZ"]},
            {"day": "2026-11-16", "stocks": ["000001.SZ"]},
        ])

    def test_02_multiple_exchanges_deterministic_chunking(self):
        missing = {("2026-11-13", f"SH{i:06d}") for i in range(21)}
        jobs, count = R.jobs_for_missing(missing, set(), set())
        self.assertEqual(count, 21)
        self.assertEqual([len(x["stocks"]) for x in jobs], [20, 1])
        self.assertEqual(jobs[0]["stocks"][0], "000000.SH")

    def test_03_private_241_coverage_not_duplicated(self):
        jobs, count = R.jobs_for_missing(
            OLD, {("2026-11-13", "SH600000")},
            {("2026-11-13", "SH600000"), ("2026-11-16", "SZ000001")})
        self.assertEqual(count, 1)
        self.assertEqual(jobs, [
            {"day": "2026-11-13", "stocks": ["000001.SZ"]}])

    def test_04_no_bj_or_unknown_unproven_anchor_to_stage(self):
        for sym in ("BJ920000", "XX600000"):
            with self.assertRaisesRegex(ValueError, "UNSUPPORTED_MARKET"):
                R.jobs_for_missing({("2026-11-13", sym)}, set(), set())

    def test_05_no_earlier_month_mixed(self):
        with self.assertRaisesRegex(ValueError, "OUTSIDE_MONTH"):
            R.jobs_for_missing({("2026-10-14", "SH600000")}, set(), set())

    def test_06_batch_bound_no_extra(self):
        for bound in (0, 21, True):
            with self.assertRaisesRegex(ValueError, "BATCH_LIMIT_INVALID"):
                R.jobs_for_missing(OLD, set(), set(), limit=bound)

    @patch("qmt_backtest_bulk_private.save_private")
    @patch("qmt_backtest_calibrated_overlay.build")
    @patch("qmt_backtest_bulk_private.read_qmt")
    @patch("qmt_backtest_bulk_private.read_calendar_before_download")
    @patch("qmt_backtest_bulk_private.eligible_minute_days")
    @patch("qmt_1m_probe.normalize_frame")
    def test_07_cache_complete_241_staged_without_download(
        self, normalize, eligible, calendar, read_qmt, overlay, saver
    ):
        calendar.return_value = [DAY]
        read_qmt.return_value = {CODE: object()}
        normalize.return_value = [{"datetime_cn": "2026-11-13T09:30:00+08:00"}]
        eligible.return_value = ({DAY: [{"datetime_cn": "2026-11-13T09:30:00+08:00"}]}, {})
        saver.return_value = {"status": "PRIVATE_NATIVE_STAGE_VERIFIED",
                              "sha256": "a"*64}
        overlay.return_value = {"results": [{
            "stock": CODE, "status": "CALIBRATED_PRIVATE_SHARD",
            "accepted_days": 1, "rows": 241, "sha256": "b"*64}]}
        with patch("qmt_backtest_bulk_private.minute_records",
                   return_value=[{"ts":1}]):
            rows = R.cache_one(Path("D:/stock"), Path("D:/ChatGPT/AStockDataTools/ParquetLiveSync/work/qmt_backtest_bulk"),
                               "2026-11-13", [CODE], reader=object(),
                               calibration=({}, "c"*64), emit=lambda _: None)
        self.assertEqual(rows[0]["status"],
                         "PRIVATE_241_RECOVERED_AND_CALIBRATED")
        self.assertEqual(rows[0]["paid_overlay_SHA"], "b"*64)
        self.assertEqual(overlay.call_count, 1)

    @patch("qmt_backtest_bulk_private.save_private")
    @patch("qmt_backtest_calibrated_overlay.build")
    @patch("qmt_backtest_bulk_private.read_qmt")
    @patch("qmt_backtest_bulk_private.read_calendar_before_download")
    @patch("qmt_backtest_bulk_private.eligible_minute_days")
    def test_08_missing_or_partial_cache_leaves_no_immutable_receipt(
        self, eligible, calendar, read_qmt, overlay, saver
    ):
        calendar.return_value = [DAY]
        read_qmt.return_value = {}
        eligible.return_value = ({}, {"2026-11-13": "NO_MINUTE_DATA"})
        results = R.cache_one(Path("D:/stock"), Path("D:/ChatGPT/AStockDataTools/ParquetLiveSync/work/qmt_backtest_bulk"),
                              "2026-11-13", [CODE], reader=object(),
                              calibration=({}, "c"*64), emit=lambda _: None)
        self.assertEqual(results[0]["status"], "INCOMPLETE_QMT_CACHE_NOT_WRITTEN")
        self.assertEqual(results[0]["reason"], "NO_MINUTE_DATA")
        saver.assert_not_called()
        overlay.assert_not_called()

    def test_09_plan_action_no_qmt_cache_io(self):
        base={"jobs":[{"day":"2026-11-13","stocks":[CODE]}],
              "missing_stockdays":1}
        with patch.object(R, "make_plan", return_value=base), \
             patch("qmt_backtest_calibrated_overlay.load_cal") as cal:
            result = R.run("D:/stock", "W", "S", "B", action="plan")
        self.assertEqual(result["missing_stockdays"], 1)
        self.assertNotIn("jobs", result)
        cal.assert_not_called()

    def test_10_unauthorized_download_action_rejected(self):
        with self.assertRaisesRegex(ValueError, "ACTION_INVALID"):
            R.run("D:/stock", "W", "S", "B", action="download")

    def test_11_invalid_bounds_rejected_before_market_access(self):
        with self.assertRaisesRegex(ValueError, "BATCH_BOUNDS_INVALID"):
            R.run("D:/stock", "W", "S", "B", max_batches=0)

    def test_12_nonzero_old_batch_offset_cannot_skip_recomputed_missing_plan(self):
        with self.assertRaisesRegex(ValueError, "BATCH_BOUNDS_INVALID"):
            R.run("D:/stock", "W", "S", "B", start_batch=1)

    def test_13_source_has_no_automatic_download_or_formal_write(self):
        text=(HERE/"paid241_nov_missing_cache_stage.py").read_text(
            encoding="utf-8")
        self.assertNotIn("download_history_data(", text)
        self.assertNotIn("download_history_data2(", text)
        self.assertNotIn("pq.write_table(", text)
        self.assertNotIn("install_month(", text)
        self.assertNotIn("Register-ScheduledTask", text)
        self.assertNotIn('action="apply"', text)
        self.assertIn('"physical_month_replacement_authorized": False', text)


if __name__ == "__main__":
    unittest.main()
