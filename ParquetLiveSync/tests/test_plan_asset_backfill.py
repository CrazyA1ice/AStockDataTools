import sys,tempfile,unittest
from pathlib import Path
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import plan_asset_backfill as P

class PlanTests(unittest.TestCase):
    def test_sample_bounded_and_explicit(self):
        codes=["510300.SH","158000.SZ"]+[f"{159900+i:06d}.SZ" for i in range(20)]
        got=P.sample("etf",codes)
        self.assertEqual(len(got),6)
        self.assertEqual(got,sorted(set(got)))
        self.assertTrue({"510300.SH","158000.SZ"}<=set(got)<=set(codes))
    def test_jobs_distinguish_presence_from_history(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);p=base/"etf"/"day"/"510300.SH"/"2026-12.parquet"
            p.parent.mkdir(parents=True);p.touch()
            a,b=P.jobs(base,"etf",["510300.SH","510500.SH"])
            self.assertEqual(a["classification"],"PARTIAL_PERIOD_PRESENCE")
            self.assertEqual(a["periods_with_files"],["day"])
            self.assertEqual(b["priority"],"DAY_FIRST")
            self.assertEqual(len(b["missing_periods"]),8)
    def test_probe_summary_distinguishes_empty_invalid_and_rows(self):
        def normalize(code,frame,**kw):
            if frame=="bad":raise ValueError("bad private values")
            return frame or []
        codes=["510300.SH","510500.SH","510600.SH"]
        rows=[{"ts":1797292800000}]
        r=P.summarize_frames({codes[0]:rows,codes[1]:"bad"},codes,"1min",date(2026,12,1),P.TARGET,normalize)
        self.assertEqual(r[codes[0]]["observed_rows_per_day"],{"1":1})
        self.assertEqual(r[codes[1]]["status"],"NATIVE_VALIDATION_FAILED")
        self.assertEqual(r[codes[2]]["status"],"NO_OBSERVED_CACHE_ROWS")
        with self.assertRaises(ValueError):P.summarize_frames({"000001.SH":[]},codes,"day",date(2011,1,1),P.TARGET,normalize)
    def test_windows_keep_minute_requests_bounded(self):
        a,b=P.windows("1min");self.assertEqual((b-a).days,9)
        self.assertEqual(P.windows("day")[0],date(2011,1,1))
if __name__=="__main__":unittest.main()
