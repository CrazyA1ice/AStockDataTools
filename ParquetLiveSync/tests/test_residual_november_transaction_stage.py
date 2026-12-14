"""November residual stage: exact owner patch and rebased October evidence."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_transaction_prepare as T
import backtest_exact_gap_source_pilot as P
import prepare_residual_strict_five_period_patch as Q

class NovemberStageTests(unittest.TestCase):
    def doc(self):
        return dict(format=Q.FORMAT,month=T.MONTH,stockdays=13,quote_review_stockdays=35,
            append_authorized=False,formal_market_files_written=False,qmt_download_calls=0,
            minute_report_sha256=T.RESIDUAL_OCT_REPORT_SHA,production_gate_sha256=T.NARROW_GATE_SHA,
            source_receipt_sha256=Q.PINS[T.MONTH][1],source_candidate_sha256=Q.PINS[T.MONTH][2],
            day_sha256=P.NARROW_NOV_DAY_SHA,
            formal_sha256={p:P.NARROW_NOV_NEW_SHA if p=="1min" else "old" for p in T.PERIOD_COUNTS},
            keys=[["2026-11-14",f"BJ{i:06d}"] for i in range(920001,920014)],
            patches={p:dict(rows=13*n) for p,n in T.PERIOD_COUNTS.items()})
    def scope(self,doc,folder=T.RESIDUAL_NOV_PATCH_FOLDER,digest=T.RESIDUAL_NOV_PATCH_SHA):
        return T.validate_residual_november_scope(doc,T.MONTH,folder,digest)
    def test_stage_only_exact_13(self):
        d=self.doc();original=copy.deepcopy(d)
        m,keys=self.scope(d)
        self.assertEqual(len(keys),13)
        self.assertEqual(sum(v["rows"] for v in m["patches"].values()),4121)
        self.assertEqual(d,original)
        with self.assertRaisesRegex(ValueError,"PATCH_NOT_READY"):T.validate_scope(d)
    def test_exact_patch_pin(self):
        for folder,digest in (("wrong",T.RESIDUAL_NOV_PATCH_SHA),(T.RESIDUAL_NOV_PATCH_FOLDER,"wrong")):
            with self.assertRaisesRegex(ValueError,"OWNER_PATCH_PIN"):
                self.scope(self.doc(),folder,digest)
    def test_bad_receipt_and_rows(self):
        for k,v in (("append_authorized",True),("quote_review_stockdays",34),
            ("minute_report_sha256","wrong"),("source_receipt_sha256","wrong"),
            ("source_candidate_sha256","wrong"),("day_sha256","wrong"),("stockdays",12)):
            with self.subTest(k=k),self.assertRaises(ValueError):
                d=self.doc();d[k]=v;self.scope(d)
        d=self.doc();d["patches"]["5min"]["rows"]-=1
        with self.assertRaisesRegex(ValueError,"PATCH_ROW_COUNT"):self.scope(d)
    def test_rebased_report_and_exact_prior_class(self):
        _,keys=self.scope(self.doc())
        r=dict(minute_sha256={T.OCT:P.RESIDUAL_OCT_NEW_SHA,T.MONTH:P.NARROW_NOV_NEW_SHA},
            day_sha256={T.OCT:T.OCT_DAY_SHA,T.MONTH:P.NARROW_NOV_DAY_SHA})
        classes={k:"QMT_INCOMPLETE_GRID" for k in keys}
        classes[("2026-11-15","BJ999999")]="EXTREMA_CONFLICT"
        def check(r=r,classes=classes,sha=T.RESIDUAL_NOV_REPORT_SHA,backup=T.RESIDUAL_OCT_REPORT_SHA):
            return T.validate_residual_november_report(r,classes,keys,sha,backup)
        with patch.object(P,"rebase_chain",return_value=["nov","oct"]), \
             patch.object(P,"narrow_nov_proof",side_effect=lambda p:p=="nov"), \
             patch.object(P,"residual_oct_proof",side_effect=lambda p:p=="oct"):
            check()
            for kwargs in (dict(sha="wrong"),dict(backup="wrong"),
                dict(classes={**classes,min(keys):"EXTREMA_CONFLICT"}),
                dict(classes={**classes,("2026-11-15","BJ999999"):"QMT_INCOMPLETE_GRID"}),
                dict(r={**r,"minute_sha256":{T.OCT:P.NARROW_OCT_NEW_SHA,T.MONTH:P.NARROW_NOV_NEW_SHA}})):
                with self.assertRaises(ValueError):check(**kwargs)
        with patch.object(P,"rebase_chain",return_value=["nov"]), \
             patch.object(P,"narrow_nov_proof",side_effect=lambda p:p=="nov"), \
             patch.object(P,"residual_oct_proof",return_value=False):
            with self.assertRaisesRegex(ValueError,"REPORT_BASE"):check()
if __name__=="__main__":unittest.main()
