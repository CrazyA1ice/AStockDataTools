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

    def test_second_append_chain_and_old_receipt_removals(self):
        first={("2026-11-25","BJ920000")};second={("2026-11-26","BJ920000")}
        out=R.rebase(self.doc(),first,"old","middle","day")
        # Simulate the original on-disk v1 report produced by first release.
        del out["report"]["exact_append_rebases"]
        out=R.rebase(out,second,"middle","new","day",journal_sha="second-journal",
                     patch_sha="second-patch",transaction_folder="tx2",patch_folder="patch2")
        report=out["report"]
        self.assertEqual(len(R.P.rebase_chain(report)),2)
        self.assertEqual(R.P.rebase_removed_keys(report,"2026-11","old"),first|second)
        self.assertEqual(R.P.rebase_removed_keys(report,"2026-11","middle"),second)
        self.assertIsNone(R.P.rebase_removed_keys(report,"2026-11","unknown"))
        self.assertEqual(report["bj_history_current_counts"],{"FULL_241_DAY_MATCH":2})
        self.assertEqual(out,R.rebase(out,second,"middle","new","day",journal_sha="second-journal",
                                      patch_sha="second-patch",transaction_folder="tx2",patch_folder="patch2"))

    def test_discontinuous_and_duplicate_chain_refused(self):
        out=R.rebase(self.doc(),{("2026-11-25","BJ920000")},"old","middle","day")
        out=R.rebase(out,{("2026-11-26","BJ920000")},"middle","new","day",journal_sha="second")
        chain=out["report"]["exact_append_rebases"]
        chain[1]["old_minute_sha256"]="unrelated"
        with self.assertRaisesRegex(ValueError,"REBASE_CHAIN_DISCONTINUITY"):R.P.rebase_chain(out["report"])
        chain[1]["old_minute_sha256"]="middle"
        chain[1]["committed_keys"]=chain[0]["committed_keys"]
        with self.assertRaisesRegex(ValueError,"REBASE_CHAIN_KEYS"):R.P.rebase_chain(out["report"])

    def test_independent_october_and_november_chains(self):
        d=self.doc()
        d["report"]["day_sha256"]["2026-10"]="oct-day"
        d["report"]["minute_sha256"]["2026-10"]="oct-old"
        d["records"].append({"day":"2026-10-14","symbol":"BJ920000",
                             "classification":"ABSENT","rows":0,
                             "formal_day_positive":True,"bj_history_window":True})
        nov={("2026-11-25","BJ920000")}
        octkeys={("2026-10-14","BJ920000")}
        first=R.rebase(d,nov,"old","new","day")
        out=R.rebase(first,octkeys,"oct-old","oct-new","oct-day",
                     month="2026-10",journal_sha="oct-journal",patch_sha="oct-patch",
                     transaction_folder="oct-tx",patch_folder="oct-patch-dir")
        self.assertEqual(out["report"]["minute_sha256"],{"2026-11":"new","2026-10":"oct-new"})
        self.assertEqual(R.P.rebase_removed_keys(out["report"],"2026-11","old"),nov)
        self.assertEqual(R.P.rebase_removed_keys(out["report"],"2026-10","oct-old"),octkeys)
        self.assertEqual(R.rebase(out,octkeys,"oct-old","oct-new","oct-day",
                     month="2026-10",journal_sha="oct-journal",patch_sha="oct-patch",
                     transaction_folder="oct-tx",patch_folder="oct-patch-dir"),out)
        self.assertEqual(R.rebase(out,nov,"old","new","day"),out)
        self.assertEqual(out["records"][1]["classification"],"ABSENT")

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

    def test_narrow_rebase_exact_pin_and_advisory(self):
        P=R.P
        keys={("2026-11-25","BJ"+str(i).zfill(6)) for i in range(920001,920144)}
        d=self.doc()
        d["report"]["day_sha256"]["2026-11"]=P.NARROW_NOV_DAY_SHA
        d["report"]["minute_sha256"]["2026-11"]=P.NARROW_NOV_OLD_SHA
        d["records"]=[dict(day=k[0],symbol=k[1],classification="ABSENT",rows=0,
                           formal_day_positive=True,bj_history_window=True) for k in sorted(keys)]
        kwargs=dict(journal_sha=P.NARROW_NOV_JOURNAL_SHA,patch_sha=P.NARROW_NOV_PATCH_SHA,
                    transaction_folder=P.NARROW_NOV_TX,patch_folder=P.NARROW_NOV_PATCH,
                    repair_kind=P.NARROW_KIND)
        out=R.rebase(d,keys,P.NARROW_NOV_OLD_SHA,P.NARROW_NOV_NEW_SHA,P.NARROW_NOV_DAY_SHA,**kwargs)
        self.assertTrue(P.narrow_nov_proof(out["report"]["exact_append_rebases"][0]))
        self.assertTrue(all(r["day_open_comparison"]=="FIRST_TRADED_MINUTE_WITHIN_OFFICIAL_DAY_ENVELOPE"
                            for r in out["records"]))
        self.assertEqual(R.rebase(out,keys,P.NARROW_NOV_OLD_SHA,P.NARROW_NOV_NEW_SHA,P.NARROW_NOV_DAY_SHA,**kwargs),out)
        kwargs["patch_sha"]="wrong"
        with self.assertRaisesRegex(ValueError,"REBASE_NARROW_EXACT_PIN"):
            R.rebase(d,keys,P.NARROW_NOV_OLD_SHA,P.NARROW_NOV_NEW_SHA,P.NARROW_NOV_DAY_SHA,**kwargs)

if __name__=="__main__":
    unittest.main()
