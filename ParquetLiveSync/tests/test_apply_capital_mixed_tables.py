import sys,unittest,tempfile,subprocess
from pathlib import Path
from collections import Counter
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import capital_mixed_table_guard as G
import stage_capital_mixed_tables as M
import qmt_extra_financial_cache_import as I
import capital_extension_batch_guard as B

class MixedApplyTests(unittest.TestCase):
    def test_pins_match_stage(self):
        self.assertEqual(G.PINS,M.PINS)
        self.assertEqual(len(G.PINS),14)
    def test_default_strict_and_active_route(self):
        code="002367.SZ"
        source={t:[] for t in I.E.FIN_TABLES}
        source["Capital"]=[{"_index":"0","m_timetag":20260930}]
        def prior(extra,code,table):
            return ("2026-11-18",I._rows(source[table])) if table=="Capital" else (None,None)
        with patch.object(I,"_prior_rows",side_effect=prior),patch.object(B,"validate_if_active",return_value=None),patch.object(G,"validate_if_active",return_value=dict(m_quarter_differences=0,finite_extension_verified=True)) as v:
            I._plan_symbol(Path("."),code,G.ASOF,source,capital_extension_workspace=Path("."))
            v.assert_not_called()
            report,staged=I._plan_symbol(Path("."),code,G.ASOF,source,capital_approved_symbol=code,capital_extension_workspace=Path("."))
            v.assert_called_once()
            self.assertFalse(staged)
            self.assertTrue(report["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"])
    def test_no_other_table_waiver(self):
        code="002367.SZ";source={t:[] for t in I.E.FIN_TABLES}
        def prior(extra,code,table):
            return ("2026-11-18",Counter({'{"x":1}':1})) if table=="Top10Holder" else (None,None)
        with patch.object(I,"_prior_rows",side_effect=prior),patch.object(B,"validate_if_active",return_value=None),patch.object(G,"validate_if_active",return_value=dict(m_quarter_differences=0,finite_extension_verified=True)):
            with self.assertRaisesRegex(ValueError,"table=Top10Holder"):
                I._plan_symbol(Path("."),code,G.ASOF,source,capital_approved_symbol=code,capital_extension_workspace=Path("."))
    def test_inactive_marker_and_bad_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);code="002367.SZ"
            self.assertIsNone(G.validate_if_active(p,p,code,G.ASOF,Counter(),[],I._rows))
            f=G.activation_path(p,code);f.parent.mkdir(parents=True);f.write_text("{}")
            with self.assertRaisesRegex(ValueError,"SOURCE_HISTORY_CONFLICT"):
                G.validate_if_active(p,p,code,G.ASOF,Counter(),[],I._rows)
    def test_driver_import_isolated(self):
        r=subprocess.run([sys.executable,"-B","-c","import sys; import apply_capital_mixed_tables; assert 'qmt_extra_data' not in sys.modules; assert 'qmt_extra_financial_cache_import' not in sys.modules"],
            cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
if __name__=="__main__":unittest.main()
