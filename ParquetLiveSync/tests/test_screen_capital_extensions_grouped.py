import json,sys,tempfile,unittest
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import screen_capital_extensions_grouped as G

def raw(*rows):return Counter(json.dumps(r,sort_keys=True) for r in rows)
def row(key=20260930,q=0,qty=100):
    return dict(m_timetag=key,m_anntime=20261201,m_quarter=q,total_capital=qty)
class GroupedTests(unittest.TestCase):
    def state(self):
        pending={}
        i=0
        for table,n in (("Capital",198),("Top10Holder",152),("Top10FlowHolder",48),("HolderNum",7)):
            for j in range(n):
                i+=1
                proof=("REPORT_KEYS_ADDED_OR_REMOVED" if j<189 else
                    "BUSINESS_OR_DATE_FIELD_CHANGED" if j<196 else "HISTORICAL_BUSINESS_FIELD_REVISION")
                pending[f"{i:06d}.SZ"]=dict(reason="SOURCE_HISTORY_CONFLICT",detail="table="+table+
                    (" scoped_m_quarter_proof="+proof if table=="Capital" else ""))
        pending["999999.SZ"]=dict(reason="CACHE_DECODE_ERROR",detail="")
        return dict(format="qmt_financial_cache_import_v1",pending=pending)
    def test_selection_bounded_deterministic_and_no_old_samples(self):
        groups=G.select(self.state())
        self.assertEqual([len(x) for x in groups],[10,10,10,10])
        self.assertEqual(len(set(sum(groups,[]))),40)
        self.assertFalse(set(sum(groups,[]))&set(G.O.PINS))
        self.assertEqual(groups,G.select(self.state()))
        state=self.state();state["pending"].pop("999999.SZ")
        with self.assertRaisesRegex(ValueError,"LEDGER_SCOPE"):G.select(state)
    def test_only_exact_other_tables_and_extension_can_stage(self):
        old=raw(row());fresh=[row(q=1),row(20261130)]
        r={"Capital":dict(removed_or_revised=1,new_or_revised=2),"Income":dict(removed_or_revised=0,new_or_revised=0)}
        self.assertEqual(G.classify(r,old,fresh,G.O.ASOF)["status"],"PRIVATE_EXTENSION_CANDIDATE")
        r["Income"]["new_or_revised"]=1
        self.assertEqual(G.classify(r,old,fresh,G.O.ASOF)["status"],"CAPITAL_EXTENSION_OTHER_ADDITIONS_REVIEW")
        r["Income"]["removed_or_revised"]=1
        self.assertEqual(G.classify(r,old,fresh,G.O.ASOF)["status"],"OTHER_TABLE_CONFLICT_BLOCKED")
    def test_business_revision_not_staged(self):
        r={"Capital":dict(removed_or_revised=1,new_or_revised=2)}
        self.assertEqual(G.classify(r,raw(row()),[row(qty=50),row(20261130)],G.O.ASOF)["status"],
            "BLOCKED_CAPITAL_SEMANTICS")
    def test_source_coverage_and_explicit_table_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"source.json";codes=["000001.SZ","000002.SZ"]
            d=dict(format="qmt_financial_cache_batch_v1",mode="cache",symbols=codes,
                refresh_start="",refresh_end="",missing_symbols=[codes[1]],
                records={codes[0]:{"A":[{"_index":"0"}],"B":[]}},
                row_counts={codes[0]:{"A":1,"B":0},codes[1]:{"A":0,"B":0}})
            def write():p.write_text(json.dumps(d),encoding="utf-8")
            write();self.assertEqual(G.validate_source(p,codes,("A","B"))[1],[codes[1]])
            d["records"][codes[0]].pop("B");write()
            with self.assertRaisesRegex(ValueError,"NINE_TABLES"):G.validate_source(p,codes,("A","B"))
    def test_no_history_loss_not_assumed_extension(self):
        self.assertEqual(G.classify({"Capital":dict(removed_or_revised=0,new_or_revised=1)},
            raw(row()),[row(),row(20261130)],G.O.ASOF)["status"],"STRICT_NO_HISTORY_LOSS_REVIEW_ONLY")
    def test_bad_added_date_stays_blocked(self):
        r={"Capital":dict(removed_or_revised=1,new_or_revised=2)}
        self.assertEqual(G.classify(r,raw(row()),[row(q=1),row(20261231)],G.O.ASOF)["status"],
            "BLOCKED_ADDED_DATE_EVIDENCE")
if __name__=="__main__":unittest.main()
