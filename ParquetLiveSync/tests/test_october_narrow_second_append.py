"""Exact October second append guard and receipt rebase regressions."""
import copy
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import market_month_storage as S
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_rebase as R

class OctoberTests(unittest.TestCase):
    def baseline(self):
        return dict(minute_grid_contract=S.PAID_241_OCT_EXCEPTION_CONTRACT,
            legacy_240_exceptions=[list(k) for k in S.OCT_LEGACY_EXCEPTIONS],
            previous_sha256=S.OCT_PRE_REPAIR_SHA,sha256=S.OCT_EXACT_APPEND_NEW_SHA,
            sources=["PAID241_REPAIR:"+S.OCT_REPAIR_SOURCE_SHA,
                     "EXACT_GAP_APPEND:"+S.OCT_EXACT_APPEND_PATCH_SHA],
            native_241_stockdays=94138,rows=22688458,
            october_exact_append=dict(format="october_exact_append_v1",
                base_sha256=S.OCT_EXACT_APPEND_BASE_SHA,new_sha256=S.OCT_EXACT_APPEND_NEW_SHA,
                patch_receipt_sha256=S.OCT_EXACT_APPEND_PATCH_SHA,stockdays=4163,backup="first"))

    def second(self):
        d=self.baseline()
        d.update(sha256=S.OCT_NARROW_NEW_SHA,native_241_stockdays=94273,rows=22720993,
            october_narrow_open_append=dict(format="october_narrow_open_append_v1",
                base_sha256=S.OCT_EXACT_APPEND_NEW_SHA,new_sha256=S.OCT_NARROW_NEW_SHA,
                patch_receipt_sha256=S.OCT_NARROW_PATCH_SHA,stockdays=135,backup="second"))
        d["sources"].append("EXACT_GAP_APPEND:"+S.OCT_NARROW_PATCH_SHA)
        return d

    def test_first_and_second_exact_guard(self):
        self.assertTrue(S.accepted_historical_contract("2026-10",self.baseline()))
        self.assertTrue(S.accepted_historical_contract("2026-10",self.second()))
        self.assertFalse(S.accepted_historical_contract("2026-11",self.second()))

    def test_second_requires_original_proof_and_exact_counts(self):
        for field,value in (("sha256","wrong"),("rows",22720994),
                ("native_241_stockdays",94274),("legacy_240_exceptions",[]),
                ("october_exact_append",{}),("sources",[])):
            with self.subTest(field=field):
                d=self.second();d[field]=value
                self.assertFalse(S.accepted_historical_contract("2026-10",d))
        for field in ("base_sha256","new_sha256","patch_receipt_sha256","backup","stockdays"):
            d=self.second();d["october_narrow_open_append"][field]="wrong" if field!="backup" else ""
            self.assertFalse(S.accepted_historical_contract("2026-10",d))

    def test_second_rebase_keeps_open_semantics_and_other_gaps(self):
        keys={("2026-10-14","BJ"+str(i)) for i in range(920001,920136)}
        survivor=("2026-10-15","BJ920001")
        doc=dict(report=dict(format="backtest_targeted_2026_market_status_v1",
            day_sha256={"2026-10":P.NARROW_OCT_DAY_SHA},
            minute_sha256={"2026-10":P.NARROW_OCT_OLD_SHA}),
            records=[dict(day=d,symbol=s,classification="ABSENT",rows=0,
                formal_day_positive=True,bj_history_window=True) for d,s in sorted(keys|{survivor})])
        kwargs=dict(month="2026-10",journal_sha=P.NARROW_OCT_REFRESH_JOURNAL_SHA,
            patch_sha=P.NARROW_OCT_PATCH_SHA,transaction_folder=P.NARROW_OCT_REFRESH_TX,
            patch_folder=P.NARROW_OCT_PATCH,repair_kind=P.NARROW_KIND)
        out=R.rebase(doc,keys,P.NARROW_OCT_OLD_SHA,P.NARROW_OCT_NEW_SHA,P.NARROW_OCT_DAY_SHA,**kwargs)
        proof=out["report"]["exact_append_rebases"][0]
        self.assertTrue(P.narrow_oct_proof(proof))
        self.assertEqual(out["report"]["bj_history_current_counts"],{"ABSENT":1,"FULL_241_DAY_MATCH":135})
        self.assertTrue(P.committed_probe_evidence(out["report"],"2026-10",min(keys),
            "UNRESOLVED:Independent official DAY materialized OHLC discrepancy: open"))
        self.assertFalse(P.committed_probe_evidence(out["report"],"2026-10",survivor,
            "UNRESOLVED:Independent official DAY materialized OHLC discrepancy: open"))
        self.assertEqual(R.rebase(out,keys,P.NARROW_OCT_OLD_SHA,P.NARROW_OCT_NEW_SHA,P.NARROW_OCT_DAY_SHA,**kwargs),out)
        kwargs["journal_sha"]="wrong"
        with self.assertRaisesRegex(ValueError,"REBASE_NARROW_EXACT_PIN"):
            R.rebase(doc,keys,P.NARROW_OCT_OLD_SHA,P.NARROW_OCT_NEW_SHA,P.NARROW_OCT_DAY_SHA,**kwargs)

if __name__=="__main__":unittest.main()
