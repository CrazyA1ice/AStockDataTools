"""Offline regression tests for exact missing-key scope and restart protection."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import date
import json
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import paid241_oct_bulk_gap_repair as R

D=R.DAYS

class BulkGapTests(unittest.TestCase):
    def test_01_four_days_in_one_request(self):
        keys={(d,"SH600000") for d in D}
        self.assertEqual(R.batches(keys),[{"days":list(D),"stocks":["600000.SH"]}])
    def test_02_nonadjacent_days_never_redownload_covered_middle(self):
        keys={(D[0],"SH600000"),(D[2],"SH600000")}
        jobs=R.batches(keys)
        self.assertEqual(len(jobs),2)
        self.assertEqual(set.union(*(R.keys_for(j) for j in jobs)),keys)
    def test_03_batch_limit_and_key_conservation(self):
        keys={(d,f"SZ{i:06d}") for d in D for i in range(41)}
        jobs=R.batches(keys)
        self.assertEqual([len(j["stocks"]) for j in jobs],[20,20,1])
        self.assertEqual(set.union(*(R.keys_for(j) for j in jobs)),keys)
    def test_04_bj_or_unapproved_day_is_rejected(self):
        for key in ((D[0],"BJ920021"),("2026-10-14","SH600000")):
            with self.assertRaisesRegex(ValueError,"SCOPE_INVALID"):
                R.batches({key})
    def test_05_intent_recovery_exact_scope(self):
        with TemporaryDirectory() as t:
            folder=Path(t)
            keys={(D[0],"SH600000")}
            doc={"format":R.FORMAT,"old_sha":"a","bridge_identity":"b",
                 "formal_parquet_written":False,"job":R.batches(keys)[0]}
            (folder/"one.json").write_text(json.dumps(doc))
            self.assertEqual(R.attempted_keys(folder,"a","b",keys),keys)
            with self.assertRaisesRegex(ValueError,"IDENTITY_DRIFT"):
                R.attempted_keys(folder,"different","b",keys)
            (folder/"two.json").write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError,"KEY_CONFLICT"):
                R.attempted_keys(folder,"a","b",keys)
    def test_06_both_flags_required(self):
        with self.assertRaisesRegex(ValueError,"EXPLICIT_FLAGS"):
            R.run("r","w","s","b",action="resume",download=True)
    def test_07_batch_bound_checked(self):
        with self.assertRaisesRegex(ValueError,"BATCH_BOUND"):
            R.run("r","w","s","b",max_batches=0)
    def test_08_run_and_resume_never_repeat_download(self):
        with TemporaryDirectory() as t:
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            work.mkdir(parents=True)
            pilot={(D[0],"SH600000")}
            missing={(D[0],"SZ000001"),(D[1],"SZ000001")}
            old=pilot|missing
            calls=[]
            class SDK:
                def download_history_data2(self,*args,**kw):
                    calls.append((args,kw))
                    self_outer.assertTrue(list((work/"repair_241_attempts"/"oct_early_bulk").glob("*.json")))
            self_outer=self
            sdk=SDK()
            def fake_cache(root,work,day,stocks,**kw):
                return [{"status":"PRIVATE_241_RECOVERED_AND_CALIBRATED"}
                        for _ in stocks]
            with patch("paid241_repair_inventory_readonly.old_month",return_value=(old,"a")), \
                 patch("paid241_repair_inventory_readonly.pinned_bridge_sources",return_value=(set(),"b")), \
                 patch("paid241_repair_inventory_readonly.verified_overlay_sources",return_value=(pilot,1)), \
                 patch("paid241_oct_guarded_download_pilot.load_existing_intent",return_value=(Path("pilot"),{"old_240_physical_sha256":"a","pinned_bridge_identity_sha256":"b"},["600000.SH"])), \
                 patch("qmt_backtest_calibrated_overlay.load_cal",return_value=({}, "c")), \
                 patch("qmt_backtest_bulk_private.read_calendar_before_download",return_value=[date.fromisoformat(d) for d in D[:2]]), \
                 patch("market_month_storage.target_path",return_value=Path("old")), \
                 patch("local_layout.hash_file",return_value="a"), \
                 patch("paid241_nov_missing_cache_stage.cache_one",side_effect=fake_cache):
                result=R.run("r","w","s",work,action="resume",download=True,
                    allow_cache_mutation=True,reader=sdk,emit=lambda _:None)
                self.assertEqual(result["new_private_241"],2)
                self.assertEqual(result["download_calls"],1)
                result=R.run("r","w","s",work,action="resume",download=True,
                    allow_cache_mutation=True,reader=sdk,emit=lambda _:None)
                self.assertEqual(result["prior_attempt_missing"],2)
                self.assertEqual(result["download_calls"],0)
                self.assertEqual(len(calls),1)

if __name__=="__main__":
    unittest.main()
