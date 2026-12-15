import json,sys,unittest,tempfile
from collections import Counter
from pathlib import Path
from datetime import date,timedelta
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import capital_extension_batch_guard as G
import stage_capital_extension_transaction as S

def row(i,q=0,qty=100):
    d=(date(2025,1,1)+timedelta(days=i)).isoformat()
    return dict(m_timetag=d,m_anntime=d,m_quarter=q,total_capital=qty)
def raw(rows):return Counter(json.dumps(r,sort_keys=True,separators=(",",":")) for r in rows)
class BatchTests(unittest.TestCase):
    def fixture(self,n,added):
        old=raw([row(i) for i in range(n-added)])
        fresh=[row(i,1 if i<2 else 0) for i in range(n)]
        return old,fresh,S.prepare_allowance(old,fresh,raw,G.ASOF)
    def test_pins_and_totals(self):
        self.assertEqual(len(G.PINS),10)
        self.assertEqual(sum(v[3] for v in G.PINS.values()),922)
        self.assertEqual(sum(v[4] for v in G.PINS.values()),13)
        self.assertNotIn("002188.SZ",G.PINS)
    def test_generalized_replay_for_all_sizes(self):
        for code,(_,_,_,n,k) in G.PINS.items():
            old,fresh,p=self.fixture(n,k)
            with self.subTest(code=code):
                self.assertEqual(G.exact_replay(p,old,old|raw(fresh),fresh,raw,G.ASOF,n,k)["m_quarter_differences"],2)
                self.assertTrue(G.exact_replay(p,old,old|raw(fresh),fresh+[row(n)],raw,"2026-12-16",n,k)["finite_extension_verified"])
    def test_same_day_and_unapproved_history_loss(self):
        old,fresh,p=self.fixture(35,1);saved=old|raw(fresh)
        for other,day in ((fresh+[row(35)],G.ASOF),(fresh[1:],"2026-12-16"),
            ([row(0,3)]+fresh[1:],"2026-12-16"),([row(0,1,999)]+fresh[1:],"2026-12-16")):
            with self.assertRaises(ValueError):G.exact_replay(p,old,saved,other,raw,day,35,1)
        with self.assertRaises(ValueError):
            G.exact_replay(p,old,saved|raw([row(0,7)]),fresh,raw,"2026-12-16",35,1)
    def test_policy_and_history_hash(self):
        old,fresh,p=self.fixture(50,2)
        for bad in ({**p,"old_union_sha256":"bad"},{**p,"allowed_missing":[]}):
            with self.assertRaises(ValueError):G.exact_replay(bad,old,old|raw(fresh),fresh,raw,G.ASOF,50,2)
    def test_inactive_and_unrelated_stocks(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            self.assertIsNone(G.validate_if_active(p,p,"002188.SZ",G.ASOF,Counter(),[],raw))
            self.assertIsNone(G.validate_if_active(p,p,"002278.SZ",G.ASOF,Counter(),[],raw))
    def test_invalid_marker_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);m=G.activation_path(p,"002278.SZ");m.parent.mkdir(parents=True)
            m.write_text("{}",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"SOURCE_HISTORY_CONFLICT"):
                G.validate_if_active(p,p,"002278.SZ",G.ASOF,Counter(),[],raw)
if __name__=="__main__":unittest.main()
