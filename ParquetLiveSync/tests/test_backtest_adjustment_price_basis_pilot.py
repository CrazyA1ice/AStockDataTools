from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_adjustment_price_basis_pilot as A

class PriceBasisPilotTests(unittest.TestCase):
    def test_bj_alias_is_factor_only_and_exact(self):
        self.assertEqual(A.factor_symbol("920445.XBSE"),"BJ920445")
        self.assertEqual(A.factor_symbol("920445"),"920445")
        self.assertEqual(A.factor_symbol("830001.XBSE"),"830001.XBSE")
        self.assertEqual(A.L.normal_symbol("920445.XBSE"),"920445.XBSE")

    def test_inventory_collision_and_old_date(self):
        row={"symbol":"920445.XBSE","d":date(2024,6,1),"hfq_factor":1.2}
        r=A.inventory([row])
        self.assertEqual(r["counts"]["new_xbse_before_unified_switch"],1)
        self.assertFalse(r["historical_identity_certified"])
        with self.assertRaisesRegex(ValueError,"NORMALIZED_COLLISION"):
            A.inventory([row,{**row,"symbol":"BJ920445"}])

    def test_cash_only_formula(self):
        p={"dr":1.25,"interest":2.,"allotNum":0.,"allotPrice":0.,"stockBonus":0.,"stockGift":0.,"gugai":0.}
        self.assertAlmostEqual(A.implied_close(p),10.)
        self.assertIsNone(A.implied_close({**p,"stockBonus":.1}))
        self.assertIsNone(A.implied_close({**p,"dr":1.00001}))

    def test_observed_basis_hypotheses_and_missing_window(self):
        p={"dr":1.25,"interest":2.,"allotNum":0.,"allotPrice":0.,"stockBonus":0.,"stockGift":0.,"gugai":0.}
        e={"day":"2025-06-10","previous_factor":3.,"qmt_event":{"event_payload":p}}
        d0,d1=date(2025,6,9),date(2025,6,10)
        bar=lambda x:{"open":x,"high":x,"low":x,"close":x,"volume":100.,"amount":1000.}
        self.assertEqual(A.diagnose(e,{d0:bar(10.),d1:bar(8.)})["classification"],"RAW_CLOSE_COMPATIBLE_ONLY")
        self.assertEqual(A.diagnose(e,{d0:bar(30.),d1:bar(24.)})["classification"],"HFQ_CLOSE_COMPATIBLE_ONLY")
        self.assertEqual(A.diagnose(e,{d0:bar(17.),d1:bar(8.)})["classification"],"NEITHER_HYPOTHESIS_COMPATIBLE")
        self.assertEqual(A.diagnose(e,{d0:bar(10.)})["classification"],"MISSING_OR_NONTRADED_EVENT_WINDOW")

if __name__=="__main__":unittest.main()
