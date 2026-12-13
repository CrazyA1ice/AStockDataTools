import sys,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import prepare_open_conflict_five_period_patch as B
import backtest_exact_gap_transaction_prepare as T

KEY=("2026-11-03","BJ920055")
def doc():
    return dict(format="open_conflict_recheck_v1",month="2026-11",
        day_sha256="day",minute_sha256="min",minute_report_sha256="report",
        gate_sha256=B.GATE_SHA,formal_market_files_written=False,append_authorized=False,
        qmt_download_calls=0,private_candidates=1,candidate_sha256="hash",
        records=[dict(day=KEY[0],symbol=KEY[1],status=B.READY,
            advisory=dict(classification=B.ADVISORY,reason=B.OPEN_ERROR,symbol=KEY[1]))])

class PatchTests(unittest.TestCase):
    def check(self,d,classes=None):
        return B.receipt_keys(d,"2026-11","day","min","report",
            {KEY:"OPEN_PRICE_CONFLICT"} if classes is None else classes)
    def test_exact_source_bound_keys(self):
        self.assertEqual(self.check(doc()),({KEY},{KEY}))
    def test_stale_receipt_rejected(self):
        d=doc();d["minute_report_sha256"]="different"
        with self.assertRaisesRegex(ValueError,"BINDING"):self.check(d)
    def test_non_open_key_rejected(self):
        with self.assertRaisesRegex(ValueError,"KEY_SCOPE"):self.check(doc(),{KEY:"EXTREMA_CONFLICT"})
    def test_no_broader_advisory_or_duplicate(self):
        d=doc();d["records"][0]["advisory"]["classification"]="ZERO_TURNOVER_QUOTE_ONLY"
        with self.assertRaisesRegex(ValueError,"ADVISORY"):self.check(d)
        d=doc();d["records"]*=2
        with self.assertRaisesRegex(ValueError,"KEY_SCOPE"):self.check(d)
    def test_unresolved_not_promoted(self):
        d=doc();d["records"][0]["status"]="STILL_UNRESOLVED"
        d["private_candidates"]=0;d["candidate_sha256"]=None
        self.assertEqual(self.check(d),({KEY},set()))
    def test_independent_narrow_gate(self):
        calls=[]
        def verify(rows,ref,*,first_traded_open=False):
            calls.append(first_traded_open)
            if not first_traded_open:raise ValueError(B.OPEN_ERROR)
        m=SimpleNamespace(grid_type=lambda rows:"NATIVE_241",key=lambda row:KEY)
        u=SimpleNamespace(verify_materialized_ohlc=verify)
        B.verify_rows(u,m,KEY,[{}]*241,{})
        self.assertEqual(calls,[False,True])
    def test_narrow_gate_requires_old_error(self):
        m=SimpleNamespace(grid_type=lambda rows:"NATIVE_241",key=lambda row:KEY)
        u=SimpleNamespace(verify_materialized_ohlc=lambda *a,**k:None)
        with self.assertRaisesRegex(ValueError,"STRICT_NOW_PASSES"):
            B.verify_rows(u,m,KEY,[{}]*241,{})
    def test_november_narrow_scope_preserves_october_gate(self):
        d=dict(format="backtest_exact_five_period_patch_v1",append_only_ready=True,
            formal_market_files_written=False,stockdays=1,repair_kind=B.KIND,
            production_gate_sha256=B.GATE_SHA,qmt_download_calls=0,
            months=[dict(month="2026-11",stockdays=1,keys=[list(KEY)],
                append_only_ready=True,existing_derived_conflicts={},
                patches={p:dict(rows=n) for p,n in T.PERIOD_COUNTS.items()},
                formal_sha256={p:"old" for p in T.PERIOD_COUNTS})])
        self.assertEqual(T.validate_scope(d)[1],{KEY})
        d["production_gate_sha256"]="other"
        with self.assertRaisesRegex(ValueError,"NARROW_HISTORY"):T.validate_scope(d)

if __name__=="__main__":unittest.main()
