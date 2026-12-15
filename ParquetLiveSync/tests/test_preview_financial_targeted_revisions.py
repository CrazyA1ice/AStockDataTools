import sys,json,unittest
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import preview_financial_targeted_revisions as T

def raw(rows):
    return Counter(json.dumps({k:v for k,v in r.items() if k!="_index"},sort_keys=True,ensure_ascii=False,separators=(",",":")) for r in rows)
def cap(day,ann,q=0,qty=100):
    return dict(m_timetag=day,m_anntime=ann,m_quarter=q,total_capital=qty)
class RevisionTests(unittest.TestCase):
    def test_announced_before_change_is_not_automatically_bad(self):
        old=[cap(20260930,20261001)]
        fresh=[cap(20260930,20261001,1),cap(20261210,20261201)]
        r,p=T.date_policy(raw(old),fresh,raw,T.ASOF)
        self.assertEqual(r["status"],"PRIVATE_CAPITAL_DATE_VERSION")
        self.assertEqual(r["added_date_counts"],{"ANNOUNCED_BEFORE_CHANGE":1})
        self.assertEqual(len(p["allowed_missing"]),1)
        self.assertFalse(p["admission_authorized"])
    def test_future_and_invalid_date_remain_blocked(self):
        old=[cap(20260930,20261001)]
        for day,ann in ((20261220,20261201),(20261210,20261220),(20261210,0)):
            r,p=T.date_policy(raw(old),[cap(20260930,20261001,1),cap(day,ann)],raw,T.ASOF)
            self.assertEqual(r["status"],"CAPITAL_DATE_STILL_BLOCKED");self.assertIsNone(p)
    def test_changed_business_not_waived(self):
        old=[cap(20260930,20261001)]
        r,p=T.date_policy(raw(old),[cap(20260930,20261001,1,200),cap(20261210,20261201)],raw,T.ASOF)
        self.assertEqual(r["status"],"CAPITAL_BUSINESS_CONFLICT");self.assertIsNone(p)
    def test_date_fence_and_alias(self):
        r=cap(20261220,20261201)
        self.assertEqual(T.capital_available_date(r,T.ASOF),"2026-12-21")
        self.assertEqual(T.capital_visible([r],T.ASOF,"2026-12-20")[0],[])
        self.assertEqual(T.capital_visible([r],T.ASOF,"2026-12-21")[0],[r])
        self.assertEqual(T.capital_visible([r,cap("20261220",20261201)],T.ASOF,"2026-12-21")[1],{"AMBIGUOUS_CHANGE_DATE":2})
    def test_type_revision_requires_exact_unique_pairs(self):
        a=dict(name="A",type="old",quantity=10,declareDate=20261201,endDate=20260930)
        b=dict(a,type="new");p=T.holder_type_pairs(raw([a]),raw([b]))
        self.assertEqual(p["pair_count"],1);self.assertFalse(p["semantic_equivalence_certified"])
        self.assertIsNone(T.holder_type_pairs(raw([a]),raw([dict(b,quantity=11)])))
        self.assertIsNone(T.holder_type_pairs(raw([a]),raw([b,dict(b,type="another")])))
        self.assertIsNone(T.holder_type_pairs(raw([a,a]),raw([b,b])))
        self.assertFalse(T.holder_visible(b,T.ASOF,T.ASOF))
        self.assertTrue(T.holder_visible(b,T.ASOF,"2026-12-16"))
if __name__=="__main__":unittest.main()
