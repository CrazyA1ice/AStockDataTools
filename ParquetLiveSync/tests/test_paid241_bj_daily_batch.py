"""Test targeted BJ daily acquisition and pre-SH/SZ coverage protection."""
from datetime import date
from pathlib import Path
from unittest.mock import patch
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import update_market as U

DAY=date(2026,11,27)
GATE={"offset_ms":0,"volume_factor":1.,"amount_factor":1.}
RAW=[{"volume":100.,"amount":1000.} for _ in range(241)]
REF={"volume":24100.,"amount":241000.}

class SDK:
    def __init__(self):
        self.calls=[]
        self.cache=set()
    def download_history_data2(self,codes,**kwargs):
        self.calls.append((list(codes),kwargs))
        self.cache.update(codes)

class BjDailyTests(unittest.TestCase):
    def run_bj(self,sdk,ref,frac=.02,logs=None):
        return U._bj_daily_candidates(sdk,DAY,ref,{},GATE,frac,[],
                    (logs if logs is not None else []).append)
    def test_01_full_cache_never_downloads(self):
        sdk=SDK();ref={"BJ920021":REF,"SH600000":REF}
        with patch.object(U,"_native_cache_day",return_value=RAW), \
             patch.object(U,"normal_qmt_day",return_value="real-241") as admit:
            ready,bad=self.run_bj(sdk,ref)
        self.assertEqual(ready,{"BJ920021":"real-241"})
        self.assertFalse(bad)
        self.assertFalse(sdk.calls)
        self.assertEqual(admit.call_count,1)
    def test_02_only_missing_BJ_keys_in_bounded_batches(self):
        sdk=SDK();sdk.cache.add("920000.BJ")
        ref={f"BJ{920000+i:06d}":REF for i in range(42)}
        ref["SZ000001"]=REF
        def cache(reader,code,day):
            if code not in reader.cache: raise ValueError("missing native")
            return RAW
        with patch.object(U,"_native_cache_day",side_effect=cache), \
             patch.object(U,"normal_qmt_day",return_value="real-241"):
            ready,bad=self.run_bj(sdk,ref)
        self.assertEqual(len(ready),42)
        self.assertFalse(bad)
        self.assertEqual([len(c) for c,_ in sdk.calls],[20,20,1])
        all_codes=[c for codes,_ in sdk.calls for c in codes]
        self.assertEqual(len(set(all_codes)),41)
        self.assertNotIn("920000.BJ",all_codes)
        self.assertTrue(all(c.endswith(".BJ") for c in all_codes))
        for _,kw in sdk.calls:
            self.assertEqual(kw["start_time"],"20261127")
            self.assertEqual(kw["end_time"],"20261127")
    def test_03_complete_native_day_mismatch_does_not_redownload(self):
        sdk=SDK();logs=[]
        with patch.object(U,"_native_cache_day",return_value=RAW), \
             patch.object(U,"normal_qmt_day",side_effect=ValueError("Independent official DAY volume discrepancy")):
            with self.assertRaisesRegex(ValueError,"BJ_DAILY_COVERAGE_BLOCK"):
                self.run_bj(sdk,{"BJ920021":REF},logs=logs)
        self.assertFalse(sdk.calls)
        self.assertTrue(any("native_volume" in s and "volume discrepancy" in s for s in logs))
    def test_04_delayed_cache_read_recovers_without_redownload(self):
        sdk=SDK();counts={}
        def cache(reader,code,day):
            counts[code]=counts.get(code,0)+1
            if counts[code]<3: raise ValueError("not yet visible")
            return RAW
        with patch.object(U,"_native_cache_day",side_effect=cache), \
             patch.object(U,"normal_qmt_day",return_value="real-241"):
            ready,bad=self.run_bj(sdk,{"BJ920021":REF})
        self.assertEqual(len(ready),1)
        self.assertFalse(bad)
        self.assertEqual(len(sdk.calls),1)
    def test_05_all_BJ_missing_cannot_pass_global_SH_SZ_coverage(self):
        sdk=SDK();logs=[]
        ref={"BJ920021":REF,**{f"SH{600000+i:06d}":REF for i in range(100)}}
        with patch.object(U,"_native_cache_day",side_effect=ValueError("QMT native missing")):
            with self.assertRaisesRegex(ValueError,"BJ_DAILY_COVERAGE_BLOCK"):
                self.run_bj(sdk,ref,logs=logs)
        self.assertEqual(len(sdk.calls),1)
        self.assertTrue(any("QMT native missing" in s for s in logs))

if __name__=="__main__":
    unittest.main()
