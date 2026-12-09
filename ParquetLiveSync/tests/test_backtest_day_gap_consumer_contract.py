from collections import Counter
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_day_gap_consumer_contract as C

class ConsumerContractTests(unittest.TestCase):
    def fixture(self):
        tiers=list(C.BASE_TIERS)+["RESIDUAL_REVIEW"]*len(C.RESIDUAL_TIERS)
        base=[];res=[]
        for i,tier in enumerate(tiers):
            row={"year":2015,"symbol":"SZ%06d"%i,"day":"2015-06-11",
                 "evidence_tier":tier,"status":"original-"+str(i),
                 "allow_synthetic_bar":False,"authorize_trade_from_gap":False}
            base.append(row)
            if tier=="RESIDUAL_REVIEW":
                diag=list(C.RESIDUAL_TIERS)[len(res)]
                res.append({"year":row["year"],"symbol":row["symbol"],"day":row["day"],
                            "prior_status":row["status"],"diagnostic":diag,
                            "allow_synthetic_bar":False,"authorize_trade_from_gap":False})
        return ({"records":base,"gap_keys":len(base),"counts":dict(Counter(tiers)),
                 "historical_pit_master_certified":False,"formal_market_files_written":False},
                {"records":res,"residual_keys":len(res),
                 "counts":dict(Counter(r["diagnostic"] for r in res)),
                 "historical_pit_master_certified":False,"formal_market_files_written":False,
                 "strict_gate_changed":False})

    def test_exact_tiers_and_execution_guard(self):
        a,b=self.fixture();out=C.build(a,b)
        self.assertEqual(out["gap_keys"],10)
        self.assertEqual(set(out["counts"]),set(C.BASE_TIERS.values())|set(C.RESIDUAL_TIERS.values()))
        self.assertEqual(out["unmapped_key_policy"],"UNKNOWN_NOT_TRADE_AUTHORIZATION")
        self.assertTrue(all(not r["allow_synthetic_bar"] and not r["authorize_trade_from_gap"]
                            for r in out["records"]))
        self.assertFalse(out["actual_tradeability_certified"])

    def test_missing_or_duplicate_residual_rejected(self):
        a,b=self.fixture();b["records"].pop()
        with self.assertRaisesRegex(ValueError,"CONSUMER_RESIDUAL_SCOPE"):C.build(a,b)
        a,b=self.fixture();b["records"].append(dict(b["records"][0]))
        with self.assertRaisesRegex(ValueError,"CLOSEOUT_DUPLICATE_KEY"):C.build(a,b)

    def test_prior_status_and_policy_cannot_be_changed(self):
        a,b=self.fixture();b["records"][0]["prior_status"]="altered"
        with self.assertRaisesRegex(ValueError,"CONSUMER_RESIDUAL_POLICY"):C.build(a,b)
        a,b=self.fixture();a["records"][0]["authorize_trade_from_gap"]=True
        with self.assertRaisesRegex(ValueError,"CONSUMER_KEY_POLICY"):C.build(a,b)
        a,b=self.fixture();b["strict_gate_changed"]=True
        with self.assertRaisesRegex(ValueError,"CONSUMER_SOURCE_POLICY"):C.build(a,b)

    def test_new_diagnostic_stays_unknown(self):
        a,b=self.fixture();r=b["records"][0];r["diagnostic"]="NEW_UNRECOGNIZED"
        b["counts"]=dict(Counter(r["diagnostic"] for r in b["records"]))
        out=C.build(a,b)
        self.assertEqual(out["counts"]["UNKNOWN_RESIDUAL_REVIEW"],1)
        self.assertNotIn(C.RESIDUAL_TIERS["STATUS0_BLANK_TURNOVER_FLAT_CALIBRATED"],out["counts"])

if __name__=="__main__":unittest.main()
