"""Third exact October contract and immutable journal admission tests."""
import hashlib,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import market_month_storage as S
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_rebase as R
from test_october_narrow_second_append import OctoberTests as _OctoberTests

class ResidualCommitTests(unittest.TestCase):
    def third(self):
        d=_OctoberTests().second()
        d.update(sha256=S.OCT_STRICT_RESIDUAL_NEW_SHA,rows=22729428,native_241_stockdays=94308,
            october_strict_residual_append=dict(format="october_strict_residual_append_v1",
                base_sha256=S.OCT_NARROW_NEW_SHA,new_sha256=S.OCT_STRICT_RESIDUAL_NEW_SHA,
                patch_receipt_sha256=S.OCT_STRICT_RESIDUAL_PATCH_SHA,stockdays=35,backup="third"))
        d["sources"].append("EXACT_GAP_APPEND:"+S.OCT_STRICT_RESIDUAL_PATCH_SHA)
        return d
    def test_three_exact_contracts(self):
        for d in (_OctoberTests().baseline(),_OctoberTests().second(),self.third()):
            self.assertTrue(S.accepted_historical_contract("2026-10",d))
            self.assertFalse(S.accepted_historical_contract("2026-11",d))
    def test_third_preserves_prior_proofs_and_counts(self):
        for field,value in (("sha256","wrong"),("rows",22729429),("native_241_stockdays",94309),
                           ("october_exact_append",{}),("october_narrow_open_append",{}),
                           ("legacy_240_exceptions",[]),("sources",[])):
            with self.subTest(field=field):
                d=self.third();d[field]=value
                self.assertFalse(S.accepted_historical_contract("2026-10",d))
        for field in ("format","base_sha256","new_sha256","patch_receipt_sha256","stockdays","backup"):
            d=self.third();d["october_strict_residual_append"][field]=""
            self.assertFalse(S.accepted_historical_contract("2026-10",d))
        d=_OctoberTests().second();d["october_strict_residual_append"]={}
        self.assertFalse(S.accepted_historical_contract("2026-10",d))
    def proof(self,keys):
        return dict(repair_kind=P.RESIDUAL_OCT_KIND,month="2026-10",
            journal_sha256=P.RESIDUAL_OCT_JOURNAL_SHA,patch_receipt_sha256=P.RESIDUAL_OCT_PATCH_SHA,
            old_minute_sha256=P.NARROW_OCT_NEW_SHA,new_minute_sha256=P.RESIDUAL_OCT_NEW_SHA,
            day_sha256=P.NARROW_OCT_DAY_SHA,transaction_folder=P.RESIDUAL_OCT_TX,
            patch_folder=P.RESIDUAL_OCT_PATCH,committed_keys=[list(k) for k in sorted(keys)])
    def test_exact_key_digest_and_journal_pin(self):
        keys={("2026-10-14",f"BJ{i:06d}") for i in range(920001,920036)}
        proof=self.proof(keys)
        self.assertFalse(P.residual_oct_proof(proof))
        digest=hashlib.sha256(json.dumps(proof["committed_keys"],sort_keys=True,separators=(",",":")).encode()).hexdigest()
        with patch.object(P,"RESIDUAL_OCT_KEYS_SHA",digest):
            self.assertTrue(P.residual_oct_proof(proof))
            for field in ("journal_sha256","patch_receipt_sha256","new_minute_sha256","transaction_folder","patch_folder"):
                self.assertFalse(P.residual_oct_proof({**proof,field:"wrong"}))
            self.assertFalse(P.residual_oct_proof({**proof,"committed_keys":proof["committed_keys"][:-1]}))
    def test_strict_rebase_only_credits_prior_grid_failure(self):
        keys={("2026-10-14",f"BJ{i:06d}") for i in range(920001,920036)}
        survivor=("2026-10-15","BJ920001")
        proof=self.proof(keys)
        digest=hashlib.sha256(json.dumps(proof["committed_keys"],sort_keys=True,separators=(",",":")).encode()).hexdigest()
        doc=dict(report=dict(format="backtest_targeted_2026_market_status_v1",
            day_sha256={"2026-10":P.NARROW_OCT_DAY_SHA},minute_sha256={"2026-10":P.NARROW_OCT_NEW_SHA}),
            records=[dict(day=d,symbol=s,classification="ABSENT",rows=0,formal_day_positive=True,bj_history_window=True)
                for d,s in sorted(keys|{survivor})])
        kwargs=dict(month="2026-10",journal_sha=P.RESIDUAL_OCT_JOURNAL_SHA,patch_sha=P.RESIDUAL_OCT_PATCH_SHA,
            transaction_folder=P.RESIDUAL_OCT_TX,patch_folder=P.RESIDUAL_OCT_PATCH,repair_kind=P.RESIDUAL_OCT_KIND)
        with patch.object(P,"RESIDUAL_OCT_KEYS_SHA",digest):
            out=R.rebase(doc,keys,P.NARROW_OCT_NEW_SHA,P.RESIDUAL_OCT_NEW_SHA,P.NARROW_OCT_DAY_SHA,**kwargs)
            self.assertEqual(out["report"]["bj_history_current_counts"],{"ABSENT":1,"FULL_241_DAY_MATCH":35})
            self.assertTrue(P.committed_probe_evidence(out["report"],"2026-10",min(keys),"UNRESOLVED:QMT_NOT_EXACT_241_GRID"))
            self.assertFalse(P.committed_probe_evidence(out["report"],"2026-10",survivor,"UNRESOLVED:QMT_NOT_EXACT_241_GRID"))
            self.assertFalse(P.committed_probe_evidence(out["report"],"2026-10",min(keys),"UNRESOLVED:QMT_STOCK_DAY_MISMATCH"))
            self.assertFalse(P.committed_probe_evidence(out["report"],"2026-10",min(keys),"UNRESOLVED:Independent official DAY materialized OHLC discrepancy: open"))
            self.assertEqual(R.rebase(out,keys,P.NARROW_OCT_NEW_SHA,P.RESIDUAL_OCT_NEW_SHA,P.NARROW_OCT_DAY_SHA,**kwargs),out)
            self.assertTrue(all(r["day_open_comparison"]=="STRICT_PHYSICAL_241" for r in out["records"] if r["rows"]==241))
if __name__=="__main__":unittest.main()
