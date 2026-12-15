from datetime import date
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import benchmark_daily_qmt_cache as B

DAY=date(2026,12,15)
CODES=[f"{i:06d}.SZ" for i in range(60)]
def normalize(frame,code,start,end):
    return [{"symbol":code,"slot":i,"value":frame} for i in range(241)]
def validate(rows,days,code):
    if len(rows)!=241:raise ValueError("bad grid")

class CacheBenchmarkTests(unittest.TestCase):
    def test_midpoint_sample_bounded_and_distinct(self):
        x=B.sample_indexes(5574,60)
        self.assertEqual(len(set(x)),60);self.assertTrue(all(0<=i<5574 for i in x))
        self.assertEqual(B.sample_indexes(2,60),[0,1])
    def test_exact_equal_with_bounded_group_calls(self):
        calls=[]
        def read(codes,day):
            calls.append(list(codes));return {c:1 for c in codes}
        d=B.compare(CODES,DAY,read,normalize,validate)
        self.assertEqual(d["status"],"EXACT_CACHE_PARITY")
        self.assertEqual(d["matched"],60)
        self.assertEqual(d["single"]["requests"],60)
        self.assertEqual(d["batch"]["requests"],4)
        self.assertTrue(all(len(g)<=20 for g in calls))
        self.assertEqual(d["qmt_download_calls"],0)
        self.assertFalse(d["formal_files_written"])
    def test_equal_counts_different_values_block_speed_claim(self):
        def read(codes,day):return {c:len(codes) for c in codes}
        d=B.compare(CODES,DAY,read,normalize,validate)
        self.assertEqual(d["status"],"CACHE_PARITY_NOT_PROVEN")
        self.assertEqual(len(d["mismatches"]),60)
        self.assertIsNone(d["cache_read_speedup"])
    def test_missing_and_unrequested_codes_fail_closed(self):
        def read(codes,day):
            if len(codes)>1:return {**{c:1 for c in codes},"999999.SH":1}
            return {}
        d=B.compare(CODES,DAY,read,normalize,validate)
        self.assertEqual(d["matched"],0);self.assertEqual(len(d["neither_complete"]),60)
        self.assertEqual(d["batch"]["failures"],60)
        self.assertIsNone(d["total_sample_speedup"])
    def test_offline_import_has_no_provider_or_production_module(self):
        import subprocess
        p=subprocess.run([sys.executable,"-B","-c","import sys;import benchmark_daily_qmt_cache;assert 'xtquant' not in sys.modules;assert 'live_sync' not in sys.modules"],cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stderr)

if __name__=="__main__":unittest.main()
