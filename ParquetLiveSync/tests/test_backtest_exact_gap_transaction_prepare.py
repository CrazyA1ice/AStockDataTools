"""Pure transaction admission tests; no provider or market IO."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_transaction_prepare as T

class TransactionScopeTests(unittest.TestCase):
    def doc(self):
        return {"format":"backtest_exact_five_period_patch_v1","append_only_ready":True,
                "formal_market_files_written":False,"stockdays":1,
                "months":[{"month":"2026-11","stockdays":1,"keys":[["2026-11-25","BJ920000"]],
                           "append_only_ready":True,"existing_derived_conflicts":{},
                           "patches":{p:{"rows":n} for p,n in T.PERIOD_COUNTS.items()},
                           "formal_sha256":{p:"old" for p in T.PERIOD_COUNTS}}]}

    def test_exact_five_period_scope(self):
        m,keys=T.validate_scope(self.doc())
        self.assertEqual(keys,{("2026-11-25","BJ920000")})
        self.assertEqual(sum(x["rows"] for x in m["patches"].values()),317)

    def test_duplicate_key_refused(self):
        d=self.doc()
        d["months"][0]["keys"]*=2
        with self.assertRaisesRegex(ValueError,"PATCH_KEY_COUNT"):
            T.validate_scope(d)

    def test_missing_or_wrong_period_rows_refused(self):
        d=self.doc()
        d["months"][0]["patches"]["1min"]["rows"]=240
        with self.assertRaisesRegex(ValueError,"PATCH_ROW_COUNT"):
            T.validate_scope(d)
        d=self.doc()
        del d["months"][0]["patches"]["5min"]
        with self.assertRaisesRegex(ValueError,"PATCH_PERIOD_SCOPE"):
            T.validate_scope(d)

    def test_conflict_or_unready_refused(self):
        d=self.doc()
        d["months"][0]["existing_derived_conflicts"]={"5min":[["2026-11-25","BJ920000"]]}
        with self.assertRaisesRegex(ValueError,"DERIVED_CONFLICT"):
            T.validate_scope(d)
        d=self.doc()
        d["append_only_ready"]=False
        with self.assertRaisesRegex(ValueError,"PATCH_NOT_READY"):
            T.validate_scope(d)

    def test_october_not_admitted(self):
        d=self.doc()
        d["months"][0]["month"]="2026-10"
        with self.assertRaisesRegex(ValueError,"NOVEMBER_ONLY"):
            T.validate_scope(d)

if __name__=="__main__":
    unittest.main()
