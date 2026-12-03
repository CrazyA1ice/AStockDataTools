#!/usr/bin/env python3
"""Oct8-13 old-ASOF 240-only recovery from genuine cached 241 QMT (synthetic)."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import paid241_oct_early_missing_cache_stage as R
import paid241_nov_missing_cache_stage as N
import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O

OLD={
    ("2026-10-08","SH600000"),
    ("2026-10-08","SZ000001"),
    ("2026-10-08","BJ920000"),
    ("2026-10-09","SH600000"),
    ("2026-10-12","SZ000001"),
    ("2026-10-13","SH688001"),
}


class OctEarlyRecoveryTests(unittest.TestCase):
    def test_01_only_early_month_real_missing_keys(self):
        jobs,summary=R.early_gap_jobs(OLD,set(),set())
        self.assertEqual(summary["missing_total"],6)
        self.assertEqual(summary["qmt_cache_eligible_SH_SZ_stockdays"],5)
        self.assertEqual(summary["bj_paid_calibration_missing_stockdays"],1)
        self.assertEqual(summary["by_market"],{"BJ":1,"SH":3,"SZ":2})
        self.assertEqual([job["day"] for job in jobs],
                         ["2026-10-08","2026-10-09","2026-10-12","2026-10-13"])

    def test_02_staged_241_keys_not_planned_again(self):
        keys={("2026-10-08","SH600000"),("2026-10-08","SZ000001")}
        jobs,summary=R.early_gap_jobs(OLD,keys,set())
        self.assertEqual(summary["missing_total"],4)
        self.assertEqual(summary["qmt_cache_eligible_SH_SZ_stockdays"],3)

    def test_03_old_240_date_out_of_four_day_scope_is_blocked(self):
        with self.assertRaisesRegex(ValueError,"OUTSIDE_FOUR_EARLY_DAYS"):
            R.early_gap_jobs(OLD|{("2026-10-14","SH600001")},set(),set())

    def test_04_unknown_market_fails_closed(self):
        with self.assertRaisesRegex(ValueError,"UNKNOWN_STOCK_EXCHANGE"):
            R.early_gap_jobs({("2026-10-08","XX123456")},set(),set())

    def test_05_regular_backtest_window_rejects_pre_cutover_dates(self):
        with self.assertRaisesRegex(ValueError,"BULK_WINDOW"):
            B.requested_window(date(2026,10,8),date(2026,10,8))

    def test_06_historical_only_flag_accepts_four_eligible_dates(self):
        for d in ("2026-10-08","2026-10-09","2026-10-12","2026-10-13"):
            day=date.fromisoformat(d)
            self.assertEqual(B.requested_window(day,day,
                                historical_gap_repair=True), (day,day))

    def test_07_historical_flag_never_expands_earlier_or_beyond_oct13(self):
        for a,b in (("2026-10-07","2026-10-08"),
                    ("2026-10-13","2026-10-14")):
            with self.assertRaisesRegex(ValueError,"BULK_WINDOW"):
                B.requested_window(date.fromisoformat(a),
                                   date.fromisoformat(b),
                                   historical_gap_repair=True)

    def test_08_early_oct_241_clock_needs_explicit_overlay_flag(self):
        from qmt_1m_pipeline import PRIVATE_SCHEMA
        import pyarrow as pa
        import qmt_backtest_bulk_private as Q
        day=date(2026,10,8)
        rows=[{"ts":int(__import__("datetime").datetime(
            day.year,day.month,day.day,h,m,tzinfo=Q.CN).timestamp()*1000),
            "symbol":"SH600000","open":10.,"high":10.2,"low":9.8,
            "close":10.,"volume":2.,"amount":100.}
            for h,m in sorted(Q.GRID)]
        table=pa.Table.from_pylist(rows,schema=PRIVATE_SCHEMA)
        with self.assertRaisesRegex(ValueError,"SYMBOL_OR_DATE"):
            O._validate_paid_minute(table,"600000.SH")
        self.assertEqual(len(O._validate_paid_minute(
            table,"600000.SH",historical_gap_repair=True)),1)

    def test_09_default_plan_never_calls_QMT_or_writes(self):
        plan={"jobs":[{"day":"2026-10-08","stocks":["600000.SH"]}],
              "missing_total":2,"bj_paid_calibration_missing_stockdays":1}
        with patch.object(R,"plan",return_value=plan), \
             patch("qmt_backtest_calibrated_overlay.load_cal") as cal:
            value=R.run("R","W","S","B",action="plan")
        self.assertNotIn("jobs",value)
        cal.assert_not_called()

    def test_10_cache_stage_only_invokes_explicit_historical_mode(self):
        plan={"jobs":[{"day":"2026-10-08","stocks":["600000.SH"]}],
              "missing_total":1,"bj_paid_calibration_missing_stockdays":0,
              "original_240_physical_sha256":"a"*64}
        with patch.object(R,"plan",return_value=plan), \
             patch("qmt_backtest_calibrated_overlay.load_cal",
                   return_value=({"status":"CAL"}, "b"*64)), \
             patch("local_layout.hash_file",return_value="a"*64), \
             patch("market_month_storage.target_path",return_value=Path("test")), \
             patch.object(N,"cache_one",return_value=[
                 {"status":"PRIVATE_241_RECOVERED_AND_CALIBRATED"}]) as cache:
            result=R.run("R","W","S","B",action="cache-stage",reader=object())
        self.assertEqual(result["new_private_241_stockdays"],1)
        self.assertTrue(cache.call_args.kwargs["historical_gap_repair"])
        self.assertFalse(result["market_files_written"])
        self.assertFalse(result["physical_month_replacement_authorized"])

    def test_11_forbidden_download_action_is_refused(self):
        with self.assertRaisesRegex(ValueError,"ACTION_INVALID"):
            R.run("R","W","S","B",action="download")

    def test_12_no_fake_0930_download_or_market_apply(self):
        code=(HERE/"paid241_oct_early_missing_cache_stage.py").read_text(
            encoding="utf-8")
        self.assertNotIn("download_history_data(",code)
        self.assertNotIn("download_history_data2(",code)
        self.assertNotIn("install_month(",code)
        self.assertNotIn("os.replace(",code)
        self.assertNotIn('action="apply"',code)
        self.assertIn('"physical_month_replacement_authorized": False',code)


if __name__=="__main__":
    unittest.main()
