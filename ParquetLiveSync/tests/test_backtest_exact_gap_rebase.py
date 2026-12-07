"""Rebase only the exact committed stockdays; keep unrelated gaps."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_rebase as R

class RebaseTests(unittest.TestCase):
    def doc(self):
        return {"report":{"format":"backtest_targeted_2026_market_status_v1",
                 "day_sha256":{"2026-11":"day"},"minute_sha256":{"2026-11":"old"}},
                "records":[{"day":"2026-11-25","symbol":"BJ920000",
                            "classification":"ABSENT","rows":0,"formal_day_positive":True,"bj_history_window":True},
                           {"day":"2026-11-26","symbol":"BJ920000",
                            "classification":"ABSENT","rows":0,"formal_day_positive":True,"bj_history_window":True}]}

    def test_exact_keys_and_idempotency(self):
        d=self.doc();keys={("2026-11-25","BJ920000")}
        out=R.rebase(d,keys,"old","new","day")
        self.assertEqual(out["records"][0]["classification"],"FULL_241_DAY_MATCH")
        self.assertEqual(out["records"][1],d["records"][1])
        self.assertEqual(d["records"][0]["classification"],"ABSENT")
        self.assertEqual(out["report"]["bj_history_current_counts"],{"ABSENT":1,"FULL_241_DAY_MATCH":1})
        self.assertEqual(R.rebase(out,keys,"old","new","day"),out)

    def test_reject_unrelated_drift(self):
        with self.assertRaisesRegex(ValueError,"REBASE_SOURCE_DRIFT"):
            R.rebase(self.doc(),{("2026-11-25","BJ920000")},"other","new","day")
        with self.assertRaisesRegex(ValueError,"REBASE_DAY_DRIFT"):
            R.rebase(self.doc(),{("2026-11-25","BJ920000")},"old","new","other")

    def test_refuse_unknown_or_nonabsent_key(self):
        d=self.doc()
        with self.assertRaisesRegex(ValueError,"REBASE_KEY_SCOPE"):
            R.rebase(d,{("2026-11-24","BJ920000")},"old","new","day")
        d["records"][0]["rows"]=1
        with self.assertRaisesRegex(ValueError,"REBASE_NOT_ABSENT"):
            R.rebase(d,{("2026-11-25","BJ920000")},"old","new","day")

if __name__=="__main__":
    unittest.main()
