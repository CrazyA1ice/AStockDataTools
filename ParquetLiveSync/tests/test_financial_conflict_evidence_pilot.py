import json,sys,unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import financial_conflict_evidence_pilot as P

def row(key=20260930,ann=20261028,qty=100,q=0):
    return dict(m_timetag=key,m_anntime=ann,total_capital=qty,m_quarter=q)
def saved(*rows):return Counter(json.dumps(r,sort_keys=True) for r in rows)
class PilotTests(unittest.TestCase):
    def test_new_key_with_all_old_business_preserved(self):
        r=P.capital_extension(saved(row()),[row(q=2),row(20261231,20270120)])
        self.assertEqual(r["classification"],"ADDED_KEYS_OLD_BUSINESS_PRESERVED_REVIEW_ONLY")
        self.assertFalse(r["admission_authorized"])
    def test_new_key_not_waiver_for_revision_or_removed(self):
        for fresh,expected in (([row(qty=99),row(20261231)],"OLD_BUSINESS_OR_DATE_VARIANTS_CHANGED"),
            ([row(20261231)],"OLD_REPORT_KEYS_MISSING"),([row(ann=20261029),row(20261231)],"OLD_BUSINESS_OR_DATE_VARIANTS_CHANGED"),
            ([row("20260930")],"OLD_REPORT_KEYS_MISSING")):
            self.assertEqual(P.capital_extension(saved(row()),fresh)["classification"],expected)
    def test_preserve_historical_business_variants(self):
        r=P.capital_extension(saved(row(),row(qty=101)),[row(qty=101)])
        self.assertEqual(r["classification"],"OLD_BUSINESS_OR_DATE_VARIANTS_CHANGED")
    def test_duplicates_and_bad_layout(self):
        self.assertEqual(P.capital_extension(saved(row(),row()),[row()])["classification"],"HISTORICAL_DUPLICATE_RAW")
        self.assertEqual(P.capital_extension(saved(row()),[row(),row(q=2)])["classification"],"FRESH_DUPLICATE_REPORT_KEY")
        self.assertEqual(P.capital_extension(saved(row()),[{}])["classification"],"MALFORMED_KEY_OR_LAYOUT")
    def test_explicit_table_gate(self):
        frame=SimpleNamespace(to_dict=lambda **kw:[])
        for group in ({"A":frame},{"A":frame,"B":None}):
            x=SimpleNamespace(get_financial_data=lambda *a,**kw:{"s":group})
            with self.assertRaisesRegex(ValueError,"OMITTED_OR_NULL"):
                P.ExplicitTables(x,["A","B"]).get_financial_data(["s"],["A","B"])
        x=SimpleNamespace(get_financial_data=lambda *a,**kw:{"s":{"A":frame,"B":frame}})
        self.assertEqual(set(P.ExplicitTables(x,["A","B"]).get_financial_data(["s"],["A","B"])["s"]),{"A","B"})
    def test_selection_exact_ledger_strata(self):
        state=dict(format="qmt_financial_cache_import_v1",pending={})
        i=0
        for table,n in P.EXPECTED.items():
            for j in range(n):
                i+=1
                proof=("REPORT_KEYS_ADDED_OR_REMOVED" if j<190 else "BUSINESS_OR_DATE_FIELD_CHANGED" if j<197 else "HISTORICAL_BUSINESS_FIELD_REVISION")
                state["pending"][f"{i:06d}.SZ"]=dict(reason="SOURCE_HISTORY_CONFLICT",detail="table="+table+(" scoped_m_quarter_proof="+proof if table=="Capital" else ""))
        state["pending"]["999999.SZ"]=dict(reason="CACHE_DECODE_ERROR",detail="")
        keys=P.selection(state)
        self.assertEqual(len(keys),12)
        self.assertEqual(len({P.D.capital_reason(state["pending"][k]) for k in keys[:3]}),3)
        state["pending"].pop("999999.SZ")
        with self.assertRaisesRegex(ValueError,"PILOT_LEDGER_SCOPE"):P.selection(state)
if __name__=="__main__":unittest.main()
