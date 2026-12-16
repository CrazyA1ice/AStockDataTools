import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import screen_unprobed_financial_278 as S

class SelectionTests(unittest.TestCase):
    def test_no_repeat_repaired_or_previously_captured(self):
        r={"reason":"SOURCE_HISTORY_CONFLICT","attempts":1}
        old={c:r for c in ("known","holder","unprobed","repaired")}
        frozen={c:r for c in ("known","holder","unprobed")}
        committed=dict(old,new=r)
        selected,stats=S.select(old,frozen,{"known":{}},{"holder"},committed,committed,[])
        self.assertEqual(selected,["new","unprobed"])
        self.assertEqual(stats["previously_probed_or_repaired_pending"],3)
    def test_changed_removed_attempted_and_decode_block(self):
        r={"reason":"SOURCE_HISTORY_CONFLICT","attempts":1}
        original={"a":r};frozen={"a":r}
        committed=dict(a=r,b=r,c=r,d=r,e={"reason":"CACHE_DECODE_ERROR"})
        live=dict(a=r,b=dict(r,attempts=2),d=r,e=committed["e"])
        selected,stats=S.select(original,frozen,{},set(),committed,live,["d"])
        self.assertEqual(selected,["a"])
        self.assertEqual(stats["changed_pending_entries"],1)
        self.assertEqual(stats["prior_attempted"],1)
        self.assertEqual(stats["non_history_conflicts"],1)
if __name__=="__main__":unittest.main()
