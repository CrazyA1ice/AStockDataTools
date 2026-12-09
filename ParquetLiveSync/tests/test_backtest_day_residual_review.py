from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_day_residual_review as R

class ResidualReviewTests(unittest.TestCase):
    def row(self):
        return {"tradestatus":"0","open":10.,"high":10.,"low":10.,
                "close":10.,"preclose":10.,"volume":"","amount":"",
                "numeric_invalid":True}

    def test_blank_turnover_is_not_strict_zero(self):
        row=self.row()
        self.assertEqual(R.pattern(row,True,False,lambda r:True),
                         "STATUS0_BLANK_TURNOVER_FLAT_CALIBRATED")
        self.assertFalse(R.B.suspended(row))
        row["volume"]=100
        self.assertEqual(R.pattern(row,True,False,lambda r:True),"STATUS0_NONZERO_TURNOVER")
        row["volume"]="nan"
        self.assertEqual(R.pattern(row,True,False,lambda r:True),"STATUS0_INVALID_TURNOVER")

    def test_strict_shape_does_not_bypass_annual_calibration(self):
        row=self.row();row.update(volume=0.,amount=0.)
        row.pop("numeric_invalid")
        self.assertEqual(R.pattern(row,False,False,lambda r:True),"STRICT_SHAPE_UNCALIBRATED")
        self.assertEqual(R.pattern(row,True,True,lambda r:True),"PROVIDER_CONTROL_CONFLICT")

    def test_absence_and_unqueried_remain_distinct(self):
        self.assertEqual(R.classify_residual({"status":"UNREVIEWED_UNKNOWN"},None,lambda r:True),
                         "NO_PROVIDER_QUERY")
        self.assertEqual(R.classify_residual({"status":"PROVIDER_DATE_ABSENT_UNKNOWN"},None,lambda r:True),
                         "DATE_ABSENT_UNKNOWN")

    def test_unreviewed_traded_row_is_candidate_only(self):
        row=self.row();row.update(tradestatus="1",volume=100.,amount=1000.)
        row.pop("numeric_invalid")
        self.assertEqual(R.classify_residual({"status":"UNREVIEWED_UNKNOWN"},row,lambda r:True),
                         "TRADED_ROW_REQUIRES_FORMAL_REVIEW")

if __name__=="__main__":unittest.main()
