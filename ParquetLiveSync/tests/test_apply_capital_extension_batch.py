import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import apply_capital_extension_batch as A
import qmt_extra_financial_cache_import as I
import capital_extension_batch_guard as G
import capital_extension_daily_guard as First

class BatchApplyTests(unittest.TestCase):
    def test_exact_scope_rejects_unlisted_stock_or_changed_counts(self):
        d=dict(format="capital_extension_batch_stage_v1",status="PREPARED_PRIVATE_NOT_APPLIED",
            ledger_sha256=G.LEDGER_SHA,post_ledger_semantic_sha256=A.POST_SEMANTIC_SHA,
            pending_before=406,pending_after_proposed=396,stocks=10,rows=922,added_keys=13,
            allowed_missing_variants=32,plans={c:dict(historical_files=18,
                allowed_missing_variants=4 if n<2 else 3) for n,c in enumerate(G.PINS)},
            **{k:False for k in ("formal_files_written","policy_installed","pending_modified",
                "admission_authorized","consumer_integration_verified")})
        A.journal_scope(d)
        for changes in ({"rows":923},{"pending_after_proposed":395},{"plans":{"000001.SZ":{}}}):
            with self.assertRaises(ValueError):A.journal_scope({**d,**changes})
    def test_hook_runs_even_with_no_missing_raw_rows(self):
        source={t:[] for t in I.E.FIN_TABLES}
        source["Capital"]=[{"_index":"0","m_timetag":20260930}]
        def prior(extra,code,table):
            return ("2026-11-18",I._rows(source[table])) if table=="Capital" else (None,None)
        with patch.object(I,"_prior_rows",side_effect=prior),patch.object(G,"validate_if_active",
            return_value=dict(m_quarter_differences=0,finite_extension_verified=True)) as validate:
            plan,staged=I._plan_symbol(Path("."),"002278.SZ",G.ASOF,source,
                capital_approved_symbol="002278.SZ",capital_extension_workspace=Path("."))
            validate.assert_called_once()
            self.assertFalse(staged)
            self.assertTrue(plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"])
    def test_first_guard_still_separate_and_default_strict(self):
        source={t:[] for t in I.E.FIN_TABLES}
        with patch.object(I,"_prior_rows",return_value=(None,None)),patch.object(G,"validate_if_active") as batch,patch.object(First,"validate_if_active",return_value=None) as first:
            I._plan_symbol(Path("."),"002188.SZ",G.ASOF,source,
                capital_approved_symbol="002188.SZ",capital_extension_workspace=Path("."))
            first.assert_called_once();batch.assert_not_called()
            I._plan_symbol(Path("."),"002278.SZ",G.ASOF,source,capital_extension_workspace=Path("."))
            batch.assert_not_called()
    def test_driver_import_does_not_preload_finance_modules(self):
        import subprocess
        result=subprocess.run([sys.executable,"-B","-c",
            "import sys; import apply_capital_extension_batch; "
            "assert 'qmt_extra_data' not in sys.modules; "
            "assert 'qmt_extra_financial_cache_import' not in sys.modules"],
            cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
if __name__=="__main__":unittest.main()
