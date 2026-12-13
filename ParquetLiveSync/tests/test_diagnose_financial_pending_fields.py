from collections import Counter
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import diagnose_financial_pending_fields as D

def rows(*values):
    return Counter(json.dumps(v,sort_keys=True) for v in values)

class DiagnosticTests(unittest.TestCase):
    def test_pending_first_table_counts(self):
        report,groups=D.summarize(dict(format="qmt_financial_cache_import_v1",pending={
            "002131.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Top10Holder removed_or_revised=1"),
            "002146.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Top10FlowHolder removed_or_revised=1"),
            "688259.SH":dict(reason="CACHE_DECODE_ERROR",detail="utf8")}))
        self.assertEqual(report["pending_total"],3)
        self.assertEqual(report["first_reported_conflict_table_counts"],{"Top10Holder":1,"Top10FlowHolder":1})
        self.assertEqual(groups["Top10Holder"],["002131.SZ"])
        self.assertTrue(report["first_conflict_not_all_tables"])

    def test_single_field_only_not_equivalence(self):
        a=dict(name="A",qty=10,ratio=1)
        b=dict(name="A",qty=10,ratio=2)
        r=D.difference(rows(a),rows(b))
        self.assertEqual(r["changed_field_counts"],{"ratio":1})
        self.assertEqual(r["removed_or_revised"],1)
        self.assertFalse(r["semantic_equivalence_certified"])

    def test_ambiguous_pairs_not_admitted(self):
        r=D.difference(rows(dict(name="A",qty=10)),
                       rows(dict(name="B",qty=10),dict(name="A",qty=11)))
        self.assertEqual(r["unique_one_field_pairs"],0)

    def test_missing_field_distinct_from_null(self):
        r=D.difference(rows(dict(name="A")),rows(dict(name="A",qty=None)))
        self.assertEqual(r["changed_field_counts"],{"qty":1})
        self.assertFalse(r["examples"][0]["old_field_present"])

    def test_removed_without_replacement_and_duplicate_counts(self):
        a=dict(name="A",qty=10)
        r=D.difference(rows(a,a),rows(a))
        self.assertEqual(r["removed_or_revised"],1)
        self.assertEqual(r["unique_one_field_pairs"],0)

    def test_comparison_budget(self):
        a=rows(*(dict(qty=i) for i in range(101)))
        b=rows(*(dict(qty=i) for i in range(101,201)))
        r=D.difference(a,b)
        self.assertTrue(r["comparison_budget_exceeded"])

if __name__=="__main__":unittest.main()
