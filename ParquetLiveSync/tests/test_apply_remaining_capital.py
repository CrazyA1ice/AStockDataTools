import sys,unittest,tempfile,subprocess
from pathlib import Path
from collections import Counter
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import capital_remaining_manifest_guard as G
import qmt_extra_financial_cache_import as I
import capital_extension_batch_guard as B
import capital_mixed_table_guard as M
class RemainingApplyTests(unittest.TestCase):
    def test_expected_scope(self):
        self.assertEqual(sum(G.COUNTS.values()),149)
        self.assertEqual(sum(G.COUNTS[k] for k in G.CANDIDATE),85)
        self.assertEqual(sum(G.TABLE_COUNTS.values()),178)
    def test_absent_marker_and_corrupt_marker(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);code="300910.SZ"
            self.assertIsNone(G.validate_if_active(p,p,code,G.ASOF,Counter(),[],I._rows))
            m=G.activation_path(p,code);m.parent.mkdir(parents=True);m.write_text("{}")
            with self.assertRaisesRegex(ValueError,"SOURCE_HISTORY_CONFLICT"):
                G.validate_if_active(p,p,code,G.ASOF,Counter(),[],I._rows)
    def test_hook_strict_default_and_superset(self):
        code="300910.SZ";source={t:[] for t in I.E.FIN_TABLES}
        source["Capital"]=[{"_index":"0","m_timetag":20260930}]
        def prior(extra,code,table):
            return ("2026-11-18",I._rows(source[table])) if table=="Capital" else (None,None)
        with patch.object(I,"_prior_rows",side_effect=prior),patch.object(B,"validate_if_active",return_value=None),patch.object(M,"validate_if_active",return_value=None),patch.object(G,"validate_if_active",return_value=dict(m_quarter_differences=0,finite_extension_verified=True)) as v:
            I._plan_symbol(Path("."),code,G.ASOF,source,capital_extension_workspace=Path("."))
            v.assert_not_called()
            plan,staged=I._plan_symbol(Path("."),code,G.ASOF,source,capital_approved_symbol=code,capital_extension_workspace=Path("."))
            v.assert_called_once();self.assertFalse(staged)
            self.assertTrue(plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"])
    def test_guard_does_not_waive_other_tables(self):
        code="300910.SZ";source={t:[] for t in I.E.FIN_TABLES}
        def prior(extra,code,table):
            return ("2026-11-18",Counter({'{"x":1}':1})) if table=="Top10Holder" else (None,None)
        with patch.object(I,"_prior_rows",side_effect=prior),patch.object(B,"validate_if_active",return_value=None),patch.object(M,"validate_if_active",return_value=None),patch.object(G,"validate_if_active",return_value=dict(m_quarter_differences=0,finite_extension_verified=True)):
            with self.assertRaisesRegex(ValueError,"table=Top10Holder"):
                I._plan_symbol(Path("."),code,G.ASOF,source,capital_approved_symbol=code,capital_extension_workspace=Path("."))
    def test_driver_import_isolated(self):
        r=subprocess.run([sys.executable,"-B","-c","import sys;import apply_remaining_capital;assert 'qmt_extra_data' not in sys.modules;assert 'qmt_extra_financial_cache_import' not in sys.modules"],cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
if __name__=="__main__":unittest.main()
