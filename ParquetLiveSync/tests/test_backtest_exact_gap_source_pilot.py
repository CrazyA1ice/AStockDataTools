"""Pure planning regressions: no QMT, PyArrow or market access."""
import sys
from pathlib import Path
from datetime import date
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_source_pilot as P

class ExactGapPilotTests(unittest.TestCase):
    def test_only_unrepaired_daily_keys(self):
        rows=[{"day":"2025-01-02","symbol":"SH600000","classification":"UNKNOWN_NO_TRADED_SOURCE"},
              {"day":"2025-01-03","symbol":"SH600000","classification":"REPAIRED_REAL_TRADED_DAY"}]
        self.assertEqual(P.groups(rows,day=True),{("2025","SH600000"):{date(2025,1,2)}})
    def test_minute_only_absent_positive_reference(self):
        def r(s,d,c,p,bj=False,nine=False):
            return dict(symbol=s,day=d,classification=c,formal_day_positive=p,bj_history_window=bj,prior_nine=nine)
        rows=[r("BJ920088","2026-10-14","ABSENT",True,True),
              r("BJ920088","2026-10-15","ABSENT",False,True),
              r("BJ920088","2026-10-16","LEGACY_240",True,True),
              r("SH605336","2026-11-25","ABSENT",True,nine=True),
              r("SH600000","2026-11-25","ABSENT",True)]
        self.assertEqual(P.groups(rows,day=False),{
            ("2026-10","BJ920088"):{date(2026,10,14)},
            ("2026-11","SH605336"):{date(2026,11,25)}})
    def test_newest_then_unattempted_then_coverage(self):
        jobs={("2011","SH600000"):{1,2,3},("2025","SH600001"):{1},
              ("2025","SH600002"):{1,2},("2025","SH600003"):{1,2,3}}
        self.assertEqual(P.rank(jobs,{("2025","SH600003")}),
            [("2025","SH600002"),("2025","SH600001"),("2025","SH600003"),("2011","SH600000")])
    def test_invalid_symbol_fails(self):
        with self.assertRaisesRegex(ValueError,"BAD_SYMBOL"):
            P.groups([dict(symbol="bad",day="2025-01-02",classification="UNKNOWN")],day=True)
    def test_attempt_receipts_separate_day_and_minute(self):
        p=Path("work")
        self.assertEqual(P.attempt_path(p,"day","2025","SH600000"),
                         p/"download_attempts"/"2025-SH600000.json")
        self.assertEqual(P.attempt_path(p,"minute","2026-10","BJ920088"),
                         p/"exact_gap_minute_download_attempts"/"2026-10-BJ920088.json")

if __name__=="__main__":
    unittest.main()
