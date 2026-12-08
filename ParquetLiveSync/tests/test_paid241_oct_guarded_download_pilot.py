#!/usr/bin/env python3
"""Synthetic 10/08 QMT 241 download attempt guard, no real QMT cache mutation."""
from __future__ import annotations
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys, unittest, json

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import paid241_oct_guarded_download_pilot as P


def fake_source_keys():
    return {("2026-10-08",m+f"{n:06d}")
            for m in ("SH","SZ") for n in range(11)}|{
                ("2026-10-08","BJ920021")}


class FakeSDK:
    def __init__(self):
        self.calls=[]
    def download_history_data2(self,*args,**kwargs):
        self.calls.append((args,kwargs))


class OctPilotTests(unittest.TestCase):
    def test_01_pilot_is_bounded_and_balanced(self):
        codes=P.pilot_select(fake_source_keys(),set(),set())
        self.assertEqual(len(codes),20)
        self.assertEqual(len([x for x in codes if x.endswith(".SH")]),10)
        self.assertEqual(len([x for x in codes if x.endswith(".SZ")]),10)
        self.assertFalse(any(x.endswith(".BJ") for x in codes))

    def test_02_already_calibrated_241_keys_are_not_downloaded(self):
        old=fake_source_keys()
        covered={("2026-10-08","SH000000")}
        codes=P.pilot_select(old,covered,set())
        self.assertNotIn("000000.SH",codes)
        self.assertIn("000010.SH",codes)

    def test_03_one_market_missing_rejected(self):
        with self.assertRaisesRegex(ValueError,"NOT_ENOUGH_MISSING"):
            P.pilot_select({("2026-10-08","SH600000")},set(),set())

    def test_04_stable_attempt_identity_does_not_depend_on_stock_selection(self):
        with TemporaryDirectory() as t:
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            a={"date":"2026-10-08","stocks":["000001.SZ"],
               "old_240_physical_sha256":"a"*64}
            b={"date":"2026-10-08","stocks":["000002.SZ"],
               "old_240_physical_sha256":"a"*64}
            self.assertEqual(P.intent_path(work,a),P.intent_path(work,b))

    def test_05_plan_does_not_call_qmt(self):
        p={"date":"2026-10-08","stocks":["600000.SH"],
           "old_240_physical_sha256":"a"*64,
           "qmt_cache_download_called":False}
        with TemporaryDirectory() as t, patch.object(P,"plan",return_value=p):
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            result=P.run("R","W","S",work)
        self.assertFalse(result["attempt_already_exists"])
        self.assertFalse(result["qmt_cache_download_called"])

    def test_06_both_mutation_flags_required(self):
        for d,a in ((False,False),(True,False),(False,True)):
            with self.assertRaisesRegex(ValueError,"EXPLICIT_BOTH_FLAGS"):
                P.run("R","W","S","B",action="one-download",download=d,
                      allow_cache_mutation=a)

    def test_07_no_flags_permitted_only_for_plan(self):
        with self.assertRaisesRegex(ValueError,"EXPLICIT_BOTH_FLAGS"):
            P.run("R","W","S","B",action="plan",download=True,
                  allow_cache_mutation=True)

    def test_08_bad_action_refused(self):
        with self.assertRaisesRegex(ValueError,"ACTION_INVALID"):
            P.run("R","W","S","B",action="bulk-download")

    def test_09_real_one_attempt_and_private_241_only(self):
        with TemporaryDirectory() as t:
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            work.mkdir(parents=True)
            codes=["600000.SH","000001.SZ"]
            p={"format":P.FORMAT,"date":P.DAY,"stocks":codes,
               "old_240_physical_sha256":"a"*64,
               "qmt_cache_download_called":False}
            sdk=FakeSDK()
            with patch.object(P,"plan",return_value=p), \
                 patch("qmt_backtest_bulk_private.read_calendar_before_download",
                       return_value=[date(2026,10,8)]), \
                 patch("qmt_backtest_calibrated_overlay.load_cal",
                       return_value=({"status":"CAL"},"c"*64)), \
                 patch("local_layout.hash_file",return_value="a"*64), \
                 patch("market_month_storage.target_path",return_value=Path("old")), \
                 patch("paid241_nov_missing_cache_stage.cache_one",
                       return_value=[{"status":"PRIVATE_241_RECOVERED_AND_CALIBRATED"},
                                     {"status":"INCOMPLETE_QMT_CACHE_NOT_WRITTEN"}]):
                r=P.run("R","W","S",work,action="one-download",
                        download=True,allow_cache_mutation=True,reader=sdk,
                        emit=lambda _:None)
                self.assertTrue(P.intent_path(work,p).is_file())
                self.assertEqual(len(sdk.calls),1)
                self.assertEqual(r["private_241_recovered"],1)
                with self.assertRaisesRegex(ValueError,"PRIOR_ATTEMPT"):
                    P.run("R","W","S",work,action="one-download",
                          download=True,allow_cache_mutation=True,reader=sdk,
                          emit=lambda _:None)
                self.assertEqual(len(sdk.calls),1)

    def test_10_one_time_intent_must_precede_external_QMT_cache_call(self):
        with TemporaryDirectory() as t:
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            work.mkdir(parents=True)
            p={"date":P.DAY,"stocks":["600000.SH"],
               "old_240_physical_sha256":"a"*64}
            class BoomSDK(FakeSDK):
                def download_history_data2(self,*args,**kwargs):
                    self.calls.append((args,kwargs))
                    raise RuntimeError("QMT_NET_FAILURE")
            sdk=BoomSDK()
            with patch.object(P,"plan",return_value=p), \
                 patch("qmt_backtest_bulk_private.read_calendar_before_download",
                       return_value=[date(2026,10,8)]), \
                 patch("qmt_backtest_calibrated_overlay.load_cal",
                       return_value=({"status":"CAL"},"c"*64)), \
                 patch("local_layout.hash_file",return_value="a"*64), \
                 patch("market_month_storage.target_path",return_value=Path("old")):
                with self.assertRaisesRegex(RuntimeError,"QMT_NET_FAILURE"):
                    P.run("R","W","S",work,action="one-download",
                          download=True,allow_cache_mutation=True,reader=sdk,
                          emit=lambda _:None)
            self.assertTrue(P.intent_path(work,p).is_file())
            self.assertEqual(len(sdk.calls),1)

    def test_12_recover_existing_refuses_mutation_flags(self):
        with self.assertRaisesRegex(ValueError, "EXPLICIT_BOTH_FLAGS"):
            P.run("R","W","S","B",action="recover-existing",
                  download=True,allow_cache_mutation=True)

    def test_13_recover_original_intent_skips_already_covered_and_never_downloads(self):
        from datetime import date
        codes=P.pilot_select(fake_source_keys(),set(),set())
        old={(P.DAY,c.split(".")[1]+c.split(".")[0]) for c in codes}
        first=codes[0]
        covered={(P.DAY,first.split(".")[1]+first.split(".")[0])}
        intent={"old_240_physical_sha256":"a"*64,
                "pinned_bridge_identity_sha256":"b"*64}
        sdk=FakeSDK()
        outcomes=[{"status":"PRIVATE_241_RECOVERED_AND_CALIBRATED"}]+[
            {"status":"INCOMPLETE_QMT_CACHE_NOT_WRITTEN"} for _ in range(18)]
        with patch.object(P,"load_existing_intent",
                          return_value=(Path("intent.json"),intent,codes)), \
             patch("paid241_repair_inventory_readonly.old_month",return_value=(old,"a"*64)), \
             patch("paid241_repair_inventory_readonly.pinned_bridge_sources",
                   return_value=(set(),"b"*64)), \
             patch("paid241_repair_inventory_readonly.verified_overlay_sources",
                   return_value=(covered,1)), \
             patch("local_layout.hash_file",return_value="a"*64), \
             patch("market_month_storage.target_path",return_value=Path("old")), \
             patch("qmt_backtest_calibrated_overlay.load_cal",return_value=({}, "c"*64)), \
             patch("paid241_nov_missing_cache_stage.cache_one",return_value=outcomes) as cache:
            result=P.run("R","W","S","B",action="recover-existing",reader=sdk)
        self.assertEqual(cache.call_args.args[3],codes[1:])
        self.assertEqual(result["already_covered_stockdays"],1)
        self.assertEqual(result["new_private_241_recovered"],1)
        self.assertEqual(result["incomplete_qmt_241"],18)
        self.assertEqual(result["total_241_pilot_stockdays"],2)
        self.assertFalse(result["qmt_cache_download_called"])
        self.assertEqual(sdk.calls,[])

    def test_14_intent_with_wrong_scope_is_rejected(self):
        with TemporaryDirectory() as t:
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            path=P.intent_path(work,None)
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"format":P.FORMAT,"date":"2026-10-09"}),
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"EXISTING_INTENT_INVALID"):
                P.load_existing_intent(work)

    def test_11_cannot_write_241_formal_month_or_run_schedule(self):
        text=(HERE/"paid241_oct_guarded_download_pilot.py").read_text(
            encoding="utf-8")
        self.assertNotIn("install_month(",text)
        self.assertNotIn("Register-ScheduledTask",text)
        self.assertNotIn('action="apply"',text)
        self.assertIn("manual_review_before_repeat",text)
        self.assertIn('"formal_parquet_written":False',text)


if __name__=="__main__":
    unittest.main()
