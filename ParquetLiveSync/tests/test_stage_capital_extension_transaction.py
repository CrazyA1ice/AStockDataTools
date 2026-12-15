import json,sys,unittest
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stage_capital_extension_transaction as S

def row(key=20260930,ann=20261028,q=0,qty=100):
    return dict(m_timetag=key,m_anntime=ann,m_quarter=q,total_capital=qty)
def raw(rows):return Counter(json.dumps({k:v for k,v in r.items() if k!="_index"},
    sort_keys=True,separators=(",",":"),ensure_ascii=False) for r in rows)
class StageTests(unittest.TestCase):
    def fixture(self):
        old=raw([row()]);fresh=[row(q=2),row(20261130,20261210)]
        return old,fresh,S.prepare_allowance(old,fresh,raw,S.O.ASOF)
    def test_exact_finite_allowance_replay(self):
        old,fresh,p=self.fixture()
        r=S.replay_allowance(p,old,fresh,raw,S.O.ASOF)
        self.assertEqual(r["missing_old_variants"],1)
        self.assertFalse(r["admission_authorized"])
        future=fresh+[row(20261231,20270120)]
        self.assertEqual(S.replay_allowance(p,old|raw(fresh),future,raw,"2027-01-21")["strict_new_rows"],1)
    def test_future_unapproved_quarter_or_business_change_blocks(self):
        old,fresh,p=self.fixture()
        for other in ([row(q=3),fresh[1]], [row(q=2,qty=99),fresh[1]],fresh[:1],
            fresh+[row(20260930,20261028,q=4)],fresh+[row("20260930",20261028)]):
            with self.subTest(other=other),self.assertRaises(ValueError):
                S.replay_allowance(p,old|raw(fresh),other,raw,S.O.ASOF)
    def test_extra_historical_variant_cannot_disappear(self):
        old,fresh,p=self.fixture()
        with self.assertRaisesRegex(ValueError,"UNAPPROVED_RAW_HISTORY_LOSS"):
            S.replay_allowance(p,old|raw([row(q=8)]),fresh,raw,S.O.ASOF)
    def test_policy_tamper_and_future_announcement(self):
        old,fresh,p=self.fixture()
        with self.assertRaisesRegex(ValueError,"POLICY_DIGEST"):
            S.replay_allowance({**p,"allowed_missing":[]},old,fresh,raw,S.O.ASOF)
        with self.assertRaisesRegex(ValueError,"NEW_DATE_UNVERIFIED"):
            S.replay_allowance(p,old|raw(fresh),fresh+[row(20261231,20270120)],raw,S.O.ASOF)
    def test_pit_observation_cutoff_and_no_backfill(self):
        versions=[dict(asof="2026-12-10",kind="HISTORICAL"),dict(asof="2026-12-15",kind="PRIVATE_CANDIDATE")]
        self.assertIsNone(S.select_version(versions,"2026-12-10"))
        self.assertEqual(S.select_version(versions,"2026-12-15")["kind"],"HISTORICAL")
        self.assertEqual(S.select_version(versions,"2026-12-16")["kind"],"PRIVATE_CANDIDATE")
        with self.assertRaisesRegex(ValueError,"DUPLICATE_OBSERVATION"):
            S.select_version(versions+versions[:1],"2026-12-16")
    def test_uncertain_dates_and_duplicate_calendar_keys_excluded(self):
        rows=[row(),row("20260930"),row(20261130,20261216),row(20261031,None),row(20260831,20260910)]
        usable,counts=S.consumer_rows(rows,S.O.ASOF)
        self.assertEqual(usable,[rows[-1]])
        self.assertEqual(counts,dict(raw_rows=5,visible_rows=1,date_unverified_or_future_rows=2,ambiguous_report_rows=2))
if __name__=="__main__":unittest.main()
