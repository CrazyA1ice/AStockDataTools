#!/usr/bin/env python3
"""Synthetic preflight for complete ORIGINAL-Nov-stockdays 241 candidate only."""
from __future__ import annotations
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json, math, sys, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import build_paid241_nov_private_candidate as C
import qmt_backtest_bulk_private as Q


def stockday(day, code):
    return (day, code)


def rows(day="2026-11-13",code="SH600000",count=241):
    from qmt_1m_pipeline import PRIVATE_SCHEMA
    import pyarrow as pa
    d=datetime.fromisoformat(day)
    records=[]
    for hh,mm in sorted(Q.GRID)[:count]:
        stamp=datetime(d.year,d.month,d.day,hh,mm,tzinfo=Q.CN)
        records.append({"ts":int(stamp.timestamp()*1000),"symbol":code,
                        "open":10., "high":10.2, "low":9.8,
                        "close":10.1,"volume":100.,"amount":1000.})
    return pa.Table.from_pylist(records,schema=PRIVATE_SCHEMA)


class NovPrivateCandidateTests(unittest.TestCase):
    def setUp(self):
        self.old = {stockday("2026-11-02","SH600000"),
                    stockday("2026-11-13","SH600000"),
                    stockday("2026-11-16","SZ000001")}
        self.bridge = {stockday("2026-11-02","SH600000")}
        self.overlay = {stockday("2026-11-13","SH600000"),
                        stockday("2026-11-16","SZ000001")}

    def test_01_preferred_sources_cover_only_original_stockdays(self):
        early,late=C.split_sources(self.old,self.bridge,self.overlay)
        self.assertEqual(early,self.bridge)
        self.assertEqual(late,self.overlay)
        self.assertFalse(early & late)

    def test_02_early_240_must_never_fall_back_to_legacy(self):
        with self.assertRaisesRegex(ValueError,"EARLY_BRIDGE_MISSING"):
            C.split_sources(self.old,set(),self.overlay)

    def test_03_late_240_must_never_fill_source_gap(self):
        with self.assertRaisesRegex(ValueError,"LATE_OVERLAY_MISSING"):
            C.split_sources(self.old,self.bridge,set())

    def test_04_bj_needs_separate_paid_unit_calibration(self):
        with self.assertRaisesRegex(ValueError,"EXPECTED_STOCKDAYS_INVALID"):
            C.split_sources({("2026-11-13","BJ920000")},set(),
                            {("2026-11-13","BJ920000")})

    def test_05_cross_month_rejected(self):
        with self.assertRaisesRegex(ValueError,"EXPECTED_STOCKDAYS_INVALID"):
            C.split_sources({("2026-10-13","SH600000")},set(),set())

    def test_06_exact_native_241_ohlcva_is_accepted(self):
        C.validate_stock_ohlcva(rows())

    def test_07_nonfinite_amount_rejected(self):
        t=rows().to_pylist()
        t[0]["amount"]=math.inf
        import pyarrow as pa
        from qmt_1m_pipeline import PRIVATE_SCHEMA
        with self.assertRaisesRegex(ValueError,"NONFINITE"):
            C.validate_stock_ohlcva(pa.Table.from_pylist(t,schema=PRIVATE_SCHEMA))

    def test_08_invalid_price_high_low_rejected(self):
        t=rows().to_pylist()
        t[0]["high"]=9.
        import pyarrow as pa
        from qmt_1m_pipeline import PRIVATE_SCHEMA
        with self.assertRaisesRegex(ValueError,"GEOMETRY_OR_PAIR"):
            C.validate_stock_ohlcva(pa.Table.from_pylist(t,schema=PRIVATE_SCHEMA))

    def test_09_unpaired_volume_amount_rejected(self):
        t=rows().to_pylist()
        t[0]["volume"]=0.
        import pyarrow as pa
        from qmt_1m_pipeline import PRIVATE_SCHEMA
        with self.assertRaisesRegex(ValueError,"GEOMETRY_OR_PAIR"):
            C.validate_stock_ohlcva(pa.Table.from_pylist(t,schema=PRIVATE_SCHEMA))

    def test_10_signed_bridge_group_index_is_linear_and_exact(self):
        receipt={"groups":[{"symbol":"SH600000","rows":241},
                           {"symbol":"SH600001","rows":241}]}
        group=C._bridge_indices(receipt,self.bridge)
        self.assertEqual(sorted(group),["SH600000"])
        self.assertEqual(group["SH600000"][0][0],0)

    def test_11_stage_one_real_241_overlay_validates_sha_and_grid(self):
        import pyarrow.parquet as pq
        with TemporaryDirectory() as d:
            p=Path(d)/"sample.parquet"
            pq.write_table(rows(),p)
            receipt={"sha256":Q.sha_file(p),
                     "accepted_days":["2026-11-13"],
                     "rows":241,"status":"CALIBRATED_ANCHOR_CATEGORY_ONLY",
                     "calibration_sha256":"c"*64,
                     "native_0930_preserved":True,
                     "volume_factor":100.0,"amount_factor":1.0,
                     "stock":"600000.SH",
                     "market_files_written":False}
            table=C._read_overlay_stockday(p,receipt,"SH600000",
                             "2026-11-13",cal_sha="c"*64)
            self.assertEqual(table.num_rows,241)

    def test_12_overlay_with_240_rows_does_not_pass(self):
        import pyarrow.parquet as pq
        with TemporaryDirectory() as d:
            p=Path(d)/"bad.parquet"
            pq.write_table(rows(count=240),p)
            receipt={"sha256":Q.sha_file(p),
                     "accepted_days":["2026-11-13"],
                     "rows":240,"status":"CALIBRATED_ANCHOR_CATEGORY_ONLY",
                     "calibration_sha256":"c"*64,
                     "native_0930_preserved":True,
                     "volume_factor":100.0,"amount_factor":1.0,
                     "stock":"600000.SH",
                     "market_files_written":False}
            with self.assertRaisesRegex(ValueError,"SHA_OR_PAID_GATE_DRIFT"):
                C._read_overlay_stockday(p,receipt,"SH600000",
                              "2026-11-13",cal_sha="c"*64)

    def test_13_plan_is_readonly_even_with_exact_241_sources(self):
        doc={"old_keys":self.old,"early":self.bridge,"late":self.overlay,
             "old_sha":"a"*64,"bridge_identity":"b"*64,
             "verified_overlay_receipts":3}
        with patch.object(C,"provenance",return_value=doc):
            result=C.run("root","ws","stage","work",action="plan")
        self.assertEqual(result["status"],"NOV_PAID241_PRIVATE_CANDIDATE_PLAN")
        self.assertEqual(result["total_exact_241_stockdays"],3)
        self.assertFalse(result["market_files_written"])
        self.assertFalse(result["can_replace_formal_parquet"])
        self.assertTrue(result["nov_27_and_nov_30_not_yet_claimed_or_included"])

    def test_14_no_apply_task_or_market_write_source_contract(self):
        source=(Path(__file__).resolve().parents[1]/
                "build_paid241_nov_private_candidate.py").read_text(
                    encoding="utf-8")
        self.assertNotIn('action="apply"',source)
        self.assertNotIn("install_month(",source)
        self.assertNotIn("Register-ScheduledTask",source)
        self.assertNotIn("download_history_data(",source)
        self.assertIn('"formal_parquet_written": False',source)
        self.assertIn('I.verified_overlay_sources',source)


if __name__=="__main__":
    unittest.main()
