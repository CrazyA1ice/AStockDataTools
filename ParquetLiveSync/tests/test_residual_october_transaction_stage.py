"""Stage-only admission regressions, no QMT or formal market IO."""
import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_transaction_prepare as T
import backtest_exact_gap_source_pilot as P
import prepare_residual_strict_five_period_patch as Q

class StageTests(unittest.TestCase):
    def doc(self):
        return dict(format=Q.FORMAT,month=T.OCT,stockdays=35,quote_review_stockdays=56,
            append_authorized=False,formal_market_files_written=False,qmt_download_calls=0,
            minute_report_sha256=T.RESIDUAL_OCT_REPORT_SHA,production_gate_sha256=T.NARROW_GATE_SHA,
            source_receipt_sha256=Q.PINS[T.OCT][1],source_candidate_sha256=Q.PINS[T.OCT][2],
            day_sha256=T.OCT_DAY_SHA,formal_sha256={p:P.NARROW_OCT_NEW_SHA if p=="1min" else "old" for p in T.PERIOD_COUNTS},
            keys=[["2026-10-14",f"BJ{i:06d}"] for i in range(920001,920036)],
            patches={p:dict(rows=35*n) for p,n in T.PERIOD_COUNTS.items()})
    def scope(self,doc,folder=T.RESIDUAL_OCT_PATCH_FOLDER,digest=T.RESIDUAL_OCT_PATCH_SHA):
        return T.validate_residual_october_scope(doc,T.OCT,folder,digest)
    def test_stage_scope_only_not_legacy_apply(self):
        d=self.doc();original=copy.deepcopy(d)
        m,keys=self.scope(d)
        self.assertEqual(len(keys),35)
        self.assertEqual(sum(v["rows"] for v in m["patches"].values()),11095)
        self.assertEqual(d,original)
        with self.assertRaisesRegex(ValueError,"PATCH_NOT_READY"):
            T.validate_scope(d,T.OCT)
    def test_owner_pin_required(self):
        for folder,digest in (("wrong",T.RESIDUAL_OCT_PATCH_SHA),(T.RESIDUAL_OCT_PATCH_FOLDER,"wrong")):
            with self.assertRaisesRegex(ValueError,"OWNER_PATCH_PIN"):
                self.scope(self.doc(),folder,digest)
    def test_private_receipt_flags_and_evidence_required(self):
        for k,v in (("append_authorized",True),("quote_review_stockdays",55),
                    ("minute_report_sha256","wrong"),("source_candidate_sha256","wrong"),
                    ("source_receipt_sha256","wrong"),("stockdays",34)):
            with self.subTest(k=k),self.assertRaises(ValueError):
                d=self.doc();d[k]=v;self.scope(d)
    def test_reject_bad_keys_and_count(self):
        d=self.doc();d["keys"][0]=["2026-10-08","BJ920001"]
        with self.assertRaisesRegex(ValueError,"KEY_SCOPE"):self.scope(d)
        d=self.doc();d["patches"]["1min"]["rows"]-=1
        with self.assertRaisesRegex(ValueError,"PATCH_ROW_COUNT"):self.scope(d)
    def test_only_second_append_base(self):
        S=SimpleNamespace(accepted_historical_contract=lambda *args:True,PAID_241_OCT_EXCEPTION_CONTRACT="oct")
        e=dict(minute_grid_contract="oct",sha256=P.NARROW_OCT_NEW_SHA,
               rows=22720993,native_241_stockdays=94273,october_exact_append={},october_narrow_open_append={})
        T.validate_residual_october_base(e,S)
        for k,v in (("sha256","wrong"),("rows",22729428),("native_241_stockdays",94308),
                    (T.RESIDUAL_OCT_PROOF_FIELD,{})):
            with self.subTest(k=k),self.assertRaisesRegex(ValueError,"BASE_CONTRACT"):
                T.validate_residual_october_base({**e,k:v},S)
if __name__=="__main__":unittest.main()
