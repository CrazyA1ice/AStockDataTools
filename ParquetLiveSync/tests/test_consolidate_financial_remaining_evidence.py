import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import consolidate_financial_remaining_evidence as C
class RemainingEvidenceTests(unittest.TestCase):
    def test_counts_overlap_not_distinct_stock_total(self):
        known={"A":dict(status="X",tables={"Capital":dict(removed_or_revised=4,unique_one_field_pairs=2,changed_field_counts={"m_quarter":2}),"Top10Holder":dict(removed_or_revised=3,unique_one_field_pairs=1,changed_field_counts={"type":1})}),"B":dict(status="Y",tables={"Top10Holder":dict(removed_or_revised=7,unique_one_field_pairs=0,comparison_budget_exceeded=True)})}
        a=C.aggregates(known)
        self.assertEqual(a["conflicting_stock_counts"],{"Capital":1,"Top10Holder":2})
        self.assertEqual(a["unmatched_old_rows"],{"Capital":2,"Top10Holder":9})
        self.assertEqual(a["pair_budget_exceeded_stock_counts"],{"Top10Holder":1})
        self.assertFalse(a["semantic_equivalence_certified"])
    def test_selection_excludes_prior_and_nonholder(self):
        state=dict(format="qmt_financial_cache_import_v1",pending={
            "000001.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Top10Holder"),
            "000002.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Top10Holder"),
            "000003.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Capital"),
            "000004.SZ":dict(reason="CACHE_DECODE_ERROR",detail="")})
        self.assertEqual(C.selection(state,{"000001.SZ":{}}),["000002.SZ"])
    def test_no_production_import(self):
        import subprocess
        r=subprocess.run([sys.executable,"-B","-c","import sys;import consolidate_financial_remaining_evidence;assert 'qmt_extra_data' not in sys.modules;assert 'xtquant' not in sys.modules"],cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
if __name__=="__main__":unittest.main()
