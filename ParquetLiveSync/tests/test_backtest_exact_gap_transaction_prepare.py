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

    def october(self):
        d=self.doc()
        keys=[["2026-10-14","BJ"+str(i).zfill(6)] for i in range(T.OCT_STOCKDAYS)]
        m=d["months"][0]
        m.update(month=T.OCT,stockdays=len(keys),keys=keys,day_sha256=T.OCT_DAY_SHA,
                 formal_sha256=dict(T.OCT_FORMAL_SHA),
                 patches={p:{"rows":n*len(keys),"sha256":T.OCT_PATCH_SHA[p]}
                          for p,n in T.PERIOD_COUNTS.items()})
        d["stockdays"]=len(keys)
        return d

    def test_october_explicit_pinned_scope(self):
        m,keys=T.validate_scope(self.october(),T.OCT)
        T.validate_october(m,keys)
        self.assertEqual(T.OCT_BASE_ROWS+241*len(keys),22688458)
        self.assertEqual(T.OCT_BASE_NATIVE+len(keys),94138)

    def test_october_source_and_patch_drift_refused(self):
        m,keys=T.validate_scope(self.october(),T.OCT)
        m["day_sha256"]="unrelated"
        with self.assertRaisesRegex(ValueError,"OCTOBER_PINNED_BASE"):
            T.validate_october(m,keys)
        m,keys=T.validate_scope(self.october(),T.OCT)
        m["patches"]["1min"]["sha256"]="unrelated"
        with self.assertRaisesRegex(ValueError,"OCTOBER_PINNED_PATCH"):
            T.validate_october(m,keys)

    def test_october_legacy_or_other_market_refused(self):
        for bad in (("2026-10-08","BJ920088"),("2026-10-14","SZ301139")):
            m,keys=T.validate_scope(self.october(),T.OCT)
            keys.pop();keys.add(bad)
            with self.assertRaisesRegex(ValueError,"OCTOBER_EXACT_SCOPE"):
                T.validate_october(m,keys)

    def test_october_not_admitted(self):
        d=self.doc()
        d["months"][0]["month"]="2026-10"
        with self.assertRaisesRegex(ValueError,"NOVEMBER_ONLY"):
            T.validate_scope(d)

    def test_second_october_scope_only_explicit_narrow_kind(self):
        d=self.doc()
        keys=[["2026-10-14","BJ"+str(i).zfill(6)] for i in range(920001,920136)]
        d.update(repair_kind=T.NARROW_HISTORY_KIND,production_gate_sha256=T.NARROW_GATE_SHA,
                 qmt_download_calls=0,stockdays=len(keys))
        d["months"][0].update(month=T.OCT,keys=keys,stockdays=len(keys),
            patches={p:{"rows":n*len(keys)} for p,n in T.PERIOD_COUNTS.items()})
        self.assertEqual(len(T.validate_scope(d,T.OCT)[1]),135)
        d["production_gate_sha256"]="other"
        with self.assertRaisesRegex(ValueError,"NARROW_HISTORY_MONTH_SCOPE"):
            T.validate_scope(d,T.OCT)

if __name__=="__main__":
    unittest.main()
