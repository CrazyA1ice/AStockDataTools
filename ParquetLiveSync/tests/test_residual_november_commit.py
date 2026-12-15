"""Exact November residual commit admission and rebase regression."""
import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_rebase as R
import backtest_exact_gap_transaction_apply as A
import backtest_exact_gap_transaction_prepare as T
from test_residual_november_transaction_stage import NovemberStageTests as _Stage

KEYS={("2026-11-26",f"BJ{i:06d}") for i in
    (920057,920062,920068,920080,920081,920157,920193,920566,920575,920651,920670,920685,920703)}

def proof(keys=KEYS):
    return dict(repair_kind=P.RESIDUAL_OCT_KIND,month=T.MONTH,
        journal_sha256=P.RESIDUAL_NOV_JOURNAL_SHA,patch_receipt_sha256=P.RESIDUAL_NOV_PATCH_SHA,
        old_minute_sha256=P.NARROW_NOV_NEW_SHA,new_minute_sha256=P.RESIDUAL_NOV_NEW_SHA,
        day_sha256=P.NARROW_NOV_DAY_SHA,transaction_folder=P.RESIDUAL_NOV_TX,
        patch_folder=P.RESIDUAL_NOV_PATCH,committed_keys=[list(k) for k in sorted(keys)])

class NovemberCommitTests(unittest.TestCase):
    def test_real_key_digest_and_immutable_pins(self):
        p=proof()
        self.assertTrue(P.residual_nov_proof(p))
        self.assertTrue(P.residual_history_proof(p))
        self.assertFalse(P.residual_oct_proof(p))
        for field in ("journal_sha256","patch_receipt_sha256","old_minute_sha256",
            "new_minute_sha256","day_sha256","transaction_folder","patch_folder","month","repair_kind"):
            with self.subTest(field=field):
                self.assertFalse(P.residual_nov_proof({**p,field:"wrong"}))
        other=KEYS-{min(KEYS)}|{("2026-11-26","BJ999999")}
        self.assertFalse(P.residual_nov_proof(proof(other)))
    def test_strict_rebase_and_retained_evidence(self):
        survivor=("2026-11-26","BJ999999")
        doc=dict(report=dict(format="backtest_targeted_2026_market_status_v1",
            day_sha256={T.MONTH:P.NARROW_NOV_DAY_SHA,T.OCT:T.OCT_DAY_SHA},
            minute_sha256={T.MONTH:P.NARROW_NOV_NEW_SHA,T.OCT:P.RESIDUAL_OCT_NEW_SHA}),
            records=[dict(day=d,symbol=s,classification="ABSENT",rows=0,formal_day_positive=True,
                bj_history_window=True) for d,s in sorted(KEYS|{survivor})])
        p=proof()
        kwargs=dict(month=T.MONTH,journal_sha=p["journal_sha256"],patch_sha=p["patch_receipt_sha256"],
            transaction_folder=p["transaction_folder"],patch_folder=p["patch_folder"],repair_kind=p["repair_kind"])
        out=R.rebase(doc,KEYS,p["old_minute_sha256"],p["new_minute_sha256"],p["day_sha256"],**kwargs)
        self.assertEqual(out["report"]["minute_sha256"][T.OCT],P.RESIDUAL_OCT_NEW_SHA)
        self.assertEqual(out["report"]["bj_history_current_counts"],{"ABSENT":1,"FULL_241_DAY_MATCH":13})
        self.assertTrue(P.committed_probe_evidence(out["report"],T.MONTH,min(KEYS),"UNRESOLVED:QMT_NOT_EXACT_241_GRID"))
        self.assertFalse(P.committed_probe_evidence(out["report"],T.MONTH,survivor,"UNRESOLVED:QMT_NOT_EXACT_241_GRID"))
        for reason in ("QMT_STOCK_DAY_MISMATCH","Independent official DAY materialized OHLC discrepancy: open","extrema exceed official DAY envelope"):
            self.assertFalse(P.committed_probe_evidence(out["report"],T.MONTH,min(KEYS),"UNRESOLVED:"+reason))
        self.assertEqual(R.rebase(out,KEYS,p["old_minute_sha256"],p["new_minute_sha256"],p["day_sha256"],**kwargs),out)
    def test_binding_requires_exact_journal_and_patch(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp);folder=work/P.RESIDUAL_NOV_TX;folder.mkdir()
            pd=work/P.RESIDUAL_NOV_PATCH;pd.mkdir()
            receipt=_Stage().doc();receipt["keys"]=[list(k) for k in sorted(KEYS)]
            doc=dict(format=T.FORMAT,month=T.MONTH,stockdays=13,day_sha256=P.NARROW_NOV_DAY_SHA,
                status="PREPARED_NOT_APPLIED",formal_market_files_written=False,append_authorized=False,
                production_guard_required=False,repair_kind=P.RESIDUAL_OCT_KIND,
                minute_report_sha256=T.RESIDUAL_NOV_REPORT_SHA,
                source_receipt_sha256=receipt["source_receipt_sha256"],
                source_candidate_sha256=receipt["source_candidate_sha256"],
                patch_receipt_sha256=P.RESIDUAL_NOV_PATCH_SHA,run_dir=str(folder),
                entries={p:dict(old=v,new=P.RESIDUAL_NOV_NEW_SHA if p=="1min" else "new")
                    for p,v in receipt["formal_sha256"].items()},
                counts={p:dict(added=13*n,old_rows=100,total_rows=100+13*n) for p,n in T.PERIOD_COUNTS.items()})
            def load(path):return copy.deepcopy(doc if path.name=="journal.json" else receipt)
            with patch.object(A,"sha",side_effect=lambda path:P.RESIDUAL_NOV_JOURNAL_SHA if path.name=="journal.json" else P.RESIDUAL_NOV_PATCH_SHA),patch.object(P,"load",side_effect=load):
                self.assertEqual(A.binding(work,folder,pd,P.RESIDUAL_NOV_JOURNAL_SHA)[2],KEYS)
                for field,value in (("production_guard_required",True),("append_authorized",True),
                    ("minute_report_sha256","wrong"),("source_candidate_sha256","wrong"),("repair_kind","wrong")):
                    original=doc[field];doc[field]=value
                    with self.assertRaisesRegex(ValueError,"RESIDUAL_HISTORY_OWNER_PIN"):
                        A.binding(work,folder,pd,P.RESIDUAL_NOV_JOURNAL_SHA)
                    doc[field]=original
                with self.assertRaisesRegex(ValueError,"OWNER_JOURNAL_SHA"):
                    A.binding(work,folder,pd,"0"*64)
if __name__=="__main__":unittest.main()
