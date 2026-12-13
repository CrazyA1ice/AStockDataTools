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

    def test_capital_reported_proofs_not_assumed_current(self):
        state=dict(format="qmt_financial_cache_import_v1",pending={
            "000001.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Capital scoped_m_quarter_proof=REPORT_KEYS_ADDED_OR_REMOVED"),
            "000002.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Capital scoped_m_quarter_proof=BUSINESS_OR_DATE_FIELD_CHANGED"),
            "000003.SZ":dict(reason="SOURCE_HISTORY_CONFLICT",detail="table=Capital removed_or_revised=1")})
        report,_=D.summarize(state)
        self.assertEqual(report["capital_reported_proof_counts"],{
            "REPORT_KEYS_ADDED_OR_REMOVED":1,"BUSINESS_OR_DATE_FIELD_CHANGED":1,
            "NO_RECORDED_SCOPED_PROOF":1})

    def test_sample_each_table_and_distinct_capital_proofs(self):
        state=dict(format="qmt_financial_cache_import_v1",pending={})
        for code,table,detail in [
            ("000001.SZ","Capital","scoped_m_quarter_proof=REPORT_KEYS_ADDED_OR_REMOVED"),
            ("000002.SZ","Capital","scoped_m_quarter_proof=REPORT_KEYS_ADDED_OR_REMOVED"),
            ("000003.SZ","Capital","scoped_m_quarter_proof=BUSINESS_OR_DATE_FIELD_CHANGED"),
            ("000004.SZ","Top10Holder","removed_or_revised=1"),
            ("000005.SZ","Top10FlowHolder","removed_or_revised=1"),
            ("000006.SZ","HolderNum","removed_or_revised=1")]:
            state["pending"][code]=dict(reason="SOURCE_HISTORY_CONFLICT",detail="table="+table+" "+detail)
        _,groups=D.summarize(state)
        self.assertEqual(D.select_samples(groups,state,2),[
            "000001.SZ","000003.SZ","000004.SZ","000005.SZ","000006.SZ"])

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
