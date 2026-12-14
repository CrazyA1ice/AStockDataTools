from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_day_evidence_closeout as C

class CloseoutTests(unittest.TestCase):
    def fixture(self):
        from collections import Counter
        statuses=["DELISTED_EXCHANGE_NOTICE",C.D.STRICT,
                  "UNREVIEWED_UNKNOWN","UNREVIEWED_UNKNOWN",C.D.MISSING]
        day={"records":[{"year":2025,"symbol":s,"day":"2025-09-01","status":status}
             for s,status in zip(("SH600001","SH600002","SZ000003","SH600004","SH600005"),statuses)],
             "gap_keys":5,"counts":dict(Counter(statuses))}
        exchange={"records":[{"year":r["year"],"symbol":r["symbol"],"day":r["day"],
                             "previous_status":r["status"],"exchange_review":status}
                     for r,status in zip(day["records"][2:],
                        (C.X.MATCH,C.X.SH_MATCH,"WITHIN_METADATA_LIFETIME_OR_BOUNDARY"))]}
        exchange["counts"]=dict(Counter(r["exchange_review"] for r in exchange["records"]))
        return day,exchange

    def test_separate_tiers_and_conservation(self):
        day,exchange=self.fixture()
        result=C.combine(day,exchange)
        self.assertEqual(result["counts"],{"NOTICE_NONTRADING":1,"STRICT_PROVIDER_NONTRADING":1,
                     "SZ_TERMINATION_CORROBORATION":1,"SH_DELIST_FIELD_CORROBORATION_NOT_CERTIFIED":1,
                     "RESIDUAL_REVIEW":1})
        self.assertEqual(result["residual_by_prior_status"],{C.D.MISSING:1})
        self.assertEqual(result["residual_jobs"][0]["dates"],["2025-09-01"])
        self.assertTrue(all(not r["allow_synthetic_bar"] and not r["authorize_trade_from_gap"]
                            for r in result["records"]))
        self.assertFalse(result["historical_pit_master_certified"])

    def test_missing_duplicate_and_prior_status_rejected(self):
        day,exchange=self.fixture()
        exchange["records"].pop()
        with self.assertRaisesRegex(ValueError,"CLOSEOUT_CROSS_SCOPE"):
            C.combine(day,exchange)
        day,exchange=self.fixture()
        exchange["records"].append(dict(exchange["records"][0]))
        with self.assertRaisesRegex(ValueError,"CLOSEOUT_DUPLICATE_KEY"):
            C.combine(day,exchange)
        day,exchange=self.fixture()
        exchange["records"][0]["previous_status"]="wrong"
        with self.assertRaisesRegex(ValueError,"CLOSEOUT_PRIOR_STATUS"):
            C.combine(day,exchange)

if __name__=="__main__":unittest.main()
