from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_historical_st_evidence as A

class HistoricalSTTests(unittest.TestCase):
    def test_exact_observed_dates_no_fill(self):
        d1,d2,d3,d4=(date(2025,1,x) for x in (2,3,6,7))
        row={"tradestatus":"1","open":10.,"high":10.,"low":10.,"close":10.,"volume":100.,"amount":1000.,"preclose":9.9,"isST":"0"}
        raw={d1:row,d2:{**row,"isST":"1"},d3:{**row,"isST":""},d4:{**row,"isST":"1"}}
        selected,c=A.select_rows(raw,{d4},True,False)
        self.assertEqual(selected,[(d1,False,9.9),(d2,True,9.9)])
        self.assertEqual(dict(c),{"ST_FALSE":1,"ST_TRUE":1,"ST_UNKNOWN":1,"GAP_DATE_EXCLUDED":1})

    def test_conflict_or_uncalibrated_never_promoted(self):
        raw={date(2025,1,2):{"tradestatus":"1","isST":"1"}}
        for gate,conflict in ((False,False),(True,True)):
            rows,c=A.select_rows(raw,set(),gate,conflict)
            self.assertEqual(rows,[])
            self.assertEqual(c["UNCALIBRATED_OR_CONFLICTING_JOB"],1)

    def test_nontraded_not_admitted(self):
        rows,c=A.select_rows({date(2025,1,2):{"tradestatus":"0","isST":"1"}},set(),True,False)
        self.assertEqual(rows,[])
        self.assertEqual(c["NONTRADED_OR_INVALID"],1)

    def test_receipt_digest_scope_conflict(self):
        row={"year":2025,"symbol":"SH600001","provider_receipt_content_sha256":"a"*64,
             "provider_calibrated":True,"provider_control_conflict":False}
        self.assertEqual(A.evidence_index({"records":[row,row]})[("2025","SH600001")],("a"*64,True,False))
        with self.assertRaisesRegex(ValueError,"ST_EVIDENCE_JOB_CONFLICT"):
            A.evidence_index({"records":[row,{**row,"provider_control_conflict":True}]})

if __name__=="__main__":unittest.main()
