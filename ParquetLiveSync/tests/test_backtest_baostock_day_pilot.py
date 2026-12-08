"""Independent historical DAY provider evidence is never inferred from absence."""
from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_baostock_day_pilot as B

class BaoStockPilotTests(unittest.TestCase):
    def row(self,status="0",volume="0",amount="0"):
        return ["2025-01-06","sh.600000","10","10","10","10","10",volume,amount,"3",status,"0"]
    def test_suspension_requires_explicit_status_and_flat_zero_turnover(self):
        d=date(2025,1,6)
        raw=B.parse_rows([self.row()],"SH600000",{d})
        self.assertTrue(B.suspended(raw[d]))
        self.assertEqual(B.evaluate({d},raw,{},lambda r:True)[0]["classification"],"SUSPENSION_STATUS_UNCALIBRATED")
        self.assertEqual(B.evaluate({d},raw,{"anchors":5},lambda r:True)[0]["classification"],"PROVIDER_SUSPENSION_EVIDENCE")
        for row in (self.row("1"),self.row(volume="100"),self.row(amount="100")):
            self.assertFalse(B.suspended(B.parse_rows([row],"SH600000",{d})[d]))
    def test_absent_never_implies_suspension(self):
        d=date(2025,1,6)
        self.assertEqual(B.evaluate({d},{},{"anchors":20},lambda r:True)[0]["classification"],"PROVIDER_DATE_ABSENT_UNKNOWN")
    def test_wrong_code_adjustment_and_duplicate_rejected(self):
        d=date(2025,1,6)
        with self.assertRaisesRegex(ValueError,"BAOSTOCK_ROW_SCOPE"):
            B.parse_rows([self.row()],"SZ000001",{d})
        row=self.row();row[9]="2"
        with self.assertRaisesRegex(ValueError,"BAOSTOCK_ROW_SCOPE"):
            B.parse_rows([row],"SH600000",{d})
        with self.assertRaisesRegex(ValueError,"BAOSTOCK_ROW_SCOPE"):
            B.parse_rows([self.row(),self.row()],"SH600000",{d})
    def test_positive_row_requires_calibration_for_promotion(self):
        d=date(2025,1,6);raw=B.parse_rows([self.row("1","100","1000")],"SH600000",{d})
        self.assertEqual(B.evaluate({d},raw,None,lambda r:True)[0]["classification"],"POSITIVE_TRADED_ROW_UNCALIBRATED")
        self.assertEqual(B.evaluate({d},raw,{"anchors":5},lambda r:True)[0]["classification"],"POSITIVE_TRADED_ROW_CALIBRATED")
    def test_sample_is_bounded_and_includes_old_years(self):
        jobs={k:set() for k in B.CONTROL_JOBS}
        q={"priority_jobs":[{"year":y,"symbol":"SH600000"} for y in ("2025","2015","2016")]}
        self.assertEqual(B.choose(jobs,q),list(B.CONTROL_JOBS)+[(y,"SH600000") for y in ("2025","2015","2016")])

if __name__=="__main__":unittest.main()
