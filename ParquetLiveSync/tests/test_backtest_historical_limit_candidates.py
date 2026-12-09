from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_historical_limit_candidates as A

class HistoricalLimitTests(unittest.TestCase):
    def test_main_st_effective_date(self):
        for s in ("SH600001","SZ000001","SZ002001"):
            self.assertEqual(A.ordinary_rule(s,date(2026,7,3),True)[0],5)
            self.assertEqual(A.ordinary_rule(s,date(2026,7,6),True)[0],10)
            self.assertEqual(A.ordinary_rule(s,date(2015,1,2),False)[0],10)

    def test_growth_board_dates(self):
        self.assertEqual(A.ordinary_rule("SZ300001",date(2020,8,21),False)[0],10)
        self.assertEqual(A.ordinary_rule("SZ300001",date(2020,8,24),True)[0],20)
        self.assertIsNone(A.ordinary_rule("SZ300001",date(2020,8,21),True))
        self.assertIsNone(A.ordinary_rule("SH688001",date(2019,7,19),False))
        self.assertEqual(A.ordinary_rule("SH688001",date(2019,7,22),True)[0],20)

    def test_half_up_and_min_tick(self):
        self.assertEqual(A.nominal_prices(10.05,10),(11.06,9.05))
        self.assertEqual(A.nominal_prices(.04,5),(.05,.03))
        self.assertIsNone(A.nominal_prices(.01,10))
        self.assertIsNone(A.nominal_prices(10.005,10))
        self.assertIsNone(A.nominal_prices(float("nan"),10))

    def test_nominal_only_and_unknown(self):
        row={"symbol":"SH600001","d":date(2025,6,3),"is_st":True,"provider_preclose":10.}
        r=A.derive(row)
        self.assertEqual((r["ordinary_limit_up"],r["ordinary_limit_down"]),(10.5,9.5))
        self.assertFalse(r["authorize_execution"])
        self.assertFalse(r["actual_limit_certified"])
        self.assertEqual(r["special_session_status"],"NOT_VERIFIED")
        self.assertEqual(A.derive({**row,"symbol":"BJ920001"})["status"],"RULE_UNKNOWN")
        self.assertEqual(A.derive({**row,"provider_preclose":None})["status"],"REFERENCE_PRICE_UNKNOWN_OR_OFF_TICK")

if __name__=="__main__":unittest.main()
