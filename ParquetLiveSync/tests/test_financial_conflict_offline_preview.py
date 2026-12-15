import json,sys,unittest
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import financial_conflict_offline_preview as P

def row(key=20260930,ann=20261028,q=0,qty=100):
    return dict(m_timetag=key,m_anntime=ann,m_quarter=q,total_capital=qty)
def saved(*rows):return Counter(json.dumps(r,sort_keys=True) for r in rows)
class OfflineTests(unittest.TestCase):
    def test_observation_fence(self):
        result=P.extension_preview(saved(row()),[row(q=2),row(20261130,20261210)],P.ASOF)
        self.assertEqual(result["status"],"PRIVATE_VERSION_PREVIEW_ELIGIBLE")
        self.assertFalse(result["admission_authorized"])
        self.assertFalse(P.visible(result,"2026-12-14"))
        self.assertFalse(P.visible(result,"2026-12-15"))
        self.assertTrue(P.visible(result,"2026-12-16"))
    def test_future_or_unverified_date_block(self):
        for candidate in (row(20261130,20261216),row(20261210,20261201),
                          row(1764547200000,20261201),row(20261130,None)):
            r=P.extension_preview(saved(row()),[row(q=2),candidate],P.ASOF)
            self.assertEqual(r["status"],"BLOCKED_ADDED_DATE_EVIDENCE")
            self.assertFalse(P.visible(r,"2026-12-31"))
    def test_business_changes_never_waived(self):
        r=P.extension_preview(saved(row()),[row(qty=99),row(20261130,20261210)],P.ASOF)
        self.assertEqual(r["status"],"BLOCKED_CAPITAL_SEMANTICS")
    def test_date_parser_no_guessing(self):
        self.assertEqual(str(P.provider_date(20261215)),"2026-12-15")
        self.assertEqual(str(P.provider_date("2026-12-15")),"2026-12-15")
        for v in (True,20261215.0,"20261301","2026-12-15T00:00:00",0,None):
            self.assertIsNone(P.provider_date(v))
    def test_exact_sample_pins(self):
        self.assertEqual(len(P.PINS),12)
        self.assertTrue(all(len(v)==64 for v in P.PINS.values()))
        self.assertEqual(P.TARGET,"002188.SZ")
if __name__=="__main__":unittest.main()
