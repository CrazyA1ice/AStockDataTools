from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_adjustment_increment_candidate as A

class AdjustmentIncrementTests(unittest.TestCase):
    def test_append_only_after_cutoff(self):
        initial=date(1900,1,1)
        d0,d1,d2,d3=(date(2023,12,1),date(2026,9,30),date(2026,10,8),date(2026,11,10))
        factors={initial:1.,d0:2.,d1:2.2}
        events={d0:{"dr":2.},d1:{"dr":1.1},d2:{"dr":1.05},d3:{"dr":1.02}}
        r=A.review(factors,events,d3)
        self.assertEqual(r["status"],A.READY)
        self.assertEqual([x["day"] for x in r["candidates"]],[str(d2),str(d3)])
        self.assertAlmostEqual(r["candidates"][-1]["candidate_hfq_factor"],2.2*1.05*1.02)
        self.assertEqual(factors,{initial:1.,d0:2.,d1:2.2})
        self.assertTrue(all(x["formal_admission"] is False for x in r["candidates"]))

    def test_unresolved_recent_initial_factor_still_blocks(self):
        d0,d1,d2=date(2026,9,1),date(2026,9,30),date(2026,10,8)
        r=A.review({d0:2.,d1:2.2},{d1:{"dr":1.1},d2:{"dr":1.05}},d2)
        self.assertEqual(r["status"],"RECENT_OVERLAP_CONFLICT")
        self.assertEqual(r["recent_factor_conflicts"],[str(d0)])
        self.assertEqual(r["recent_matched_events"],1)
        self.assertEqual(r["candidates"],[])

    def test_recent_conflict_and_missing_control(self):
        d0,d1,d2=date(2023,12,1),date(2026,6,1),date(2026,10,8)
        factors={d0:2.,d1:2.2}
        r=A.review(factors,{d1:{"dr":1.2},d2:{"dr":1.05}},d2)
        self.assertEqual(r["status"],"RECENT_OVERLAP_CONFLICT")
        self.assertEqual(r["candidates"],[])
        r=A.review({d0:1.},{d2:{"dr":1.05}},d2)
        self.assertEqual(r["status"],"NO_RECENT_MATCHED_EVENT_CONTROL")

    def test_missing_recent_event_blocks(self):
        d0,d1,d2,d3=date(2023,12,1),date(2025,6,1),date(2026,9,1),date(2026,10,8)
        r=A.review({d0:1.,d1:1.1},{d1:{"dr":1.1},d2:{"dr":1.01},d3:{"dr":1.05}},d3)
        self.assertEqual(r["status"],"RECENT_OVERLAP_CONFLICT")
        self.assertEqual(r["recent_qmt_only_dates"],[str(d2)])

    def test_no_event_is_not_coverage_certification(self):
        r=A.review({date(2026,6,1):1.},{},date(2026,11,1))
        self.assertEqual(r["status"],"NO_POST_CUTOFF_EVENT_IN_SNAPSHOT")
        self.assertEqual(r["candidates"],[])

    def test_latest_snapshot_ambiguity_and_staleness(self):
        p=Path("2026-11-19-123456.parquet")
        old=Path("2026-08-01-123456.parquet")
        self.assertEqual(A.select_snapshot([old,p]),(p,None))
        self.assertEqual(A.select_snapshot([p,Path("2026-11-19-abcdef.parquet")])[1],"AMBIGUOUS_LATEST_SNAPSHOT")
        self.assertEqual(A.select_snapshot([old])[1],"SNAPSHOT_BEFORE_CUTOFF")
        self.assertEqual(A.select_snapshot([Path("unknown.parquet")])[1],"UNRECOGNIZED_SNAPSHOT_NAME")

if __name__=="__main__":unittest.main()
