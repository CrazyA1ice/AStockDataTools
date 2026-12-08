"""Classify actual quote versus trade differences, without any price correction."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import reconcile_paid241_nov_day_exceptions as R

def bar(ts,p,v=100.,a=1000.):
    return {"ts":ts,"symbol":"SH600000","open":p,"high":p,"low":p,
            "close":p,"volume":v,"amount":a}

class ExceptionTests(unittest.TestCase):
    def test_01_zero_turnover_opening_quote_is_distinguished(self):
        rows=[bar(0,9.,0.,0.),bar(1,10.),bar(2,10.)]
        ref=R.aggregate(rows[1:])
        result=R.exception_detail(rows,ref,"open")
        self.assertEqual(result["classification"],"ZERO_TURNOVER_QUOTE_ONLY")
        self.assertEqual(result["opening_0930"]["open"],9.)
        self.assertEqual(result["traded_field_differences"],[])
        self.assertEqual(rows[0]["open"],9.)
    def test_02_real_traded_extreme_is_not_quote_only(self):
        rows=[bar(0,9.),bar(1,10.),bar(2,10.)]
        ref=R.aggregate(rows[1:]);ref["volume"]=300.;ref["amount"]=3000.
        result=R.exception_detail(rows,ref,"low")
        self.assertEqual(result["classification"],"UNRESOLVED_DAY_DIFFERENCE")
        self.assertIn("low_envelope",result["traded_field_differences"])
    def test_03_turnover_mismatch_is_checked_even_after_open_fail(self):
        rows=[bar(0,9.,0.,0.),bar(1,10.),bar(2,10.)]
        ref=R.aggregate(rows[1:]);ref["amount"]=100000.
        result=R.exception_detail(rows,ref,"open")
        self.assertIn("amount",result["all_field_differences"])
        self.assertEqual(result["classification"],"UNRESOLVED_DAY_DIFFERENCE")
    def test_04_missing_reference_never_accepted(self):
        result=R.exception_detail([bar(0,10.)],None,"missing")
        self.assertEqual(result["classification"],"UNRESOLVED_DAY_DIFFERENCE")
    def test_05_terminal_zero_quote_discrepancy_not_accepted_as_opening_only(self):
        rows=[bar(0,10.),bar(1,9.,0.,0.)]
        ref=R.aggregate(rows[:1])
        self.assertEqual(R.exception_detail(rows,ref,"close")["classification"],
                         "UNRESOLVED_DAY_DIFFERENCE")

if __name__=="__main__":
    unittest.main()
