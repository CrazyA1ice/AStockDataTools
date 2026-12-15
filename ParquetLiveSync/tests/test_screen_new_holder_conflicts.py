import sys,unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import screen_new_holder_conflicts as H
class HolderTests(unittest.TestCase):
    def test_selection_live_intersection_and_no_repeat(self):
        def row(t):return dict(reason="SOURCE_HISTORY_CONFLICT",detail="table="+t)
        def state(p):return dict(format="qmt_financial_cache_import_v1",pending=p)
        frozen=state({"000001.SZ":row("Top10Holder"),"000002.SZ":row("HolderNum"),
            "000003.SZ":row("Top10FlowHolder"),"000004.SZ":row("Top10Holder")})
        live=state({"000001.SZ":row("Top10Holder"),"000002.SZ":row("HolderNum"),
            "000003.SZ":row("Top10FlowHolder"),"000005.SZ":row("Top10Holder")})
        self.assertEqual(H.select(frozen,live,{"000001.SZ":{}},{"000002.SZ"}),[["000003.SZ"]])
    def test_field_pairs_not_waiver(self):
        def check(n,a,fields,day="2026-11-18"):
            return dict(removed_or_revised=n,new_or_revised=a,changed_field_counts=fields,latest_saved_asof=day)
        self.assertEqual(H.classify({"Top10Holder":check(2,3,{"type":2})},"2026-12-16")["status"],"TYPE_ONLY_PAIR_REVIEW")
        self.assertEqual(H.classify({"HolderNum":check(1,2,{"declareDate":1})},"2026-12-16")["status"],"DECLARE_DATE_PAIR_REVIEW")
        self.assertEqual(H.classify({"Top10Holder":check(2,3,{"type":1})},"2026-12-16")["status"],"OTHER_HISTORY_CONFLICT")
        self.assertEqual(H.classify({"Top10Holder":check(0,2,{})},"2026-12-16")["status"],"STRICT_ADDITION_CANDIDATE")
        self.assertEqual(H.classify({"Top10Holder":check(0,2,{},"2026-12-16")},"2026-12-16")["status"],"SAME_DAY_VERSION_BLOCKED")
    def test_time_buffer(self):
        z=timezone(timedelta(hours=8))
        self.assertTrue(H.time_ok(datetime(2026,12,16,19,19,tzinfo=z)))
        self.assertFalse(H.time_ok(datetime(2026,12,16,19,20,tzinfo=z)))
        self.assertFalse(H.time_ok(datetime(2026,12,16,23,57,tzinfo=z)))
    def test_no_production_import(self):
        import subprocess
        p=subprocess.run([sys.executable,"-B","-c","import sys;import screen_new_holder_conflicts;assert 'qmt_extra_data' not in sys.modules;assert 'xtquant' not in sys.modules"],cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stderr)
if __name__=="__main__":unittest.main()
