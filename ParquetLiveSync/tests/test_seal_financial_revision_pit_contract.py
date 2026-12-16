import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import seal_financial_revision_pit_contract as C

class PitFenceTests(unittest.TestCase):
    def test_capital_never_visible_before_verified_next_day(self):
        row={"m_timetag":20261201,"m_anntime":"2026-11-30"}
        self.assertEqual(C.row_visibility("Capital",[row],"2026-12-16","2026-12-16"),([],{"BEFORE_CONSUMER_FENCE":1}))
        self.assertEqual(C.row_visibility("Capital",[row],"2026-12-16","2026-12-17"),([row],{"VISIBLE_RAW_OBSERVATION":1}))
    def test_capital_future_change_and_ambiguous_date(self):
        rows=[{"m_timetag":20261220,"m_anntime":20261201},
              {"m_timetag":20261201,"m_anntime":20261130},
              {"m_timetag":"2026-12-01","m_anntime":20261201},
              {"m_timetag":True,"m_anntime":20261201}]
        result,counts=C.row_visibility("Capital",rows,"2026-12-16","2026-12-17")
        self.assertFalse(result)
        self.assertEqual(counts,{"NOT_YET_VISIBLE":1,"AMBIGUOUS_CHANGE_DATE":2,"INVALID_OR_UNVERIFIED_DATE":1})
    def test_holder_dates_and_raw_archive_only(self):
        good={"endDate":20260930,"declareDate":20261001,"type":1}
        late={"endDate":20260930,"declareDate":20261218}
        reversed_dates={"endDate":20261201,"declareDate":20261130}
        rows=[good,late,reversed_dates,{}]
        for table in ("Top10Holder","Top10FlowHolder"):
            visible,counts=C.row_visibility(table,rows,"2026-12-16","2026-12-17")
            self.assertEqual(visible,[good])
            self.assertEqual(counts,{"VISIBLE_RAW_OBSERVATION":1,"NOT_YET_VISIBLE":1,"INVALID_OR_UNVERIFIED_DATE":2})
        self.assertEqual(C.row_visibility("HolderNum",rows,"2026-12-16","2026-12-17"),([],{"RAW_ARCHIVE_ONLY":4}))
    def test_fence_rejects_pre_observation_and_unverified_date_encoding(self):
        for value in ("2026-12-14","20261216","2026-02-30"):
            with self.assertRaises(ValueError):C.row_visibility("Capital",[],value,"2026-12-17")
        self.assertIsNone(C.day(1797350400000))
        self.assertIsNone(C.day(20261216.0))
        self.assertIsNone(C.day(True))
if __name__=="__main__":unittest.main()
