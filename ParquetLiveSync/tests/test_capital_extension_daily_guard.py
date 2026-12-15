"""Synthetic finite extension and exact mutation mechanics; no QMT."""
import json,sys,tempfile,unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import capital_extension_daily_guard as G
import stage_capital_extension_transaction as S
import apply_capital_extension_transaction as A

def row(i,q=0,qty=100):
    # 109 distinct valid calendar report keys, all earlier than observation.
    from datetime import date,timedelta
    d=(date(2025,1,1)+timedelta(days=i)).isoformat()
    return dict(m_timetag=d,m_anntime=d,m_quarter=q,total_capital=qty)
def raw(rows):return Counter(json.dumps(r,sort_keys=True,ensure_ascii=False,separators=(",",":")) for r in rows)

class GuardTests(unittest.TestCase):
    def fixture(self):
        old=raw([row(i) for i in range(108)])
        fresh=[row(i,1 if i<3 else 0) for i in range(109)]
        return old,fresh,S.prepare_allowance(old,fresh,raw,G.ASOF)
    def test_exact_three_variant_replay(self):
        old,fresh,p=self.fixture()
        saved=old|raw(fresh)
        self.assertEqual(G.exact_replay(p,old,saved,fresh,raw,G.ASOF)["m_quarter_differences"],3)
        self.assertTrue(G.exact_replay(p,old,saved,fresh+[row(109)],raw,"2026-12-16")["finite_extension_verified"])
    def test_no_new_waiver(self):
        old,fresh,p=self.fixture();saved=old|raw(fresh)
        for other in (fresh[1:],[row(0,3)]+fresh[1:],[row(0,1,999)]+fresh[1:],fresh+[row(0,4)]):
            with self.subTest(other=len(other)),self.assertRaises(ValueError):
                G.exact_replay(p,old,saved,other,raw,G.ASOF)
        with self.assertRaises(ValueError):
            G.exact_replay(p,old,saved|raw([row(0,7)]),fresh,raw,G.ASOF)
    def test_missing_marker_inactive(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(G.validate_if_active(Path(d),Path(d),G.CODE,G.ASOF,Counter(),[],raw))
            self.assertIsNone(G.validate_if_active(Path(d),Path(d),"000001.SZ",G.ASOF,Counter(),[],raw))
    def test_atomic_new_and_replace_no_clobber(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x"
            A.atomic_new(p,b"old");A.atomic_new(p,b"old")
            with self.assertRaises(ValueError):A.atomic_new(p,b"bad")
            with self.assertRaises(ValueError):A.replace_exact(p,b"wrong",b"new")
            A.replace_exact(p,b"old",b"new");A.replace_exact(p,b"old",b"new")
            self.assertEqual(p.read_bytes(),b"new")
    def test_exact_policy_digest_and_history(self):
        old,fresh,p=self.fixture()
        with self.assertRaises(ValueError):
            G.exact_replay({**p,"allowed_missing":[]},old,old|raw(fresh),fresh,raw,G.ASOF)
        with self.assertRaises(ValueError):
            G.exact_replay(p,old,raw(fresh),fresh,raw,G.ASOF)
    def test_same_day_version_and_raw_superset_cannot_bypass_guard(self):
        old,fresh,p=self.fixture();saved=old|raw(fresh)
        with self.assertRaisesRegex(ValueError,"SAME_DAY_VERSION"):
            G.exact_replay(p,old,saved,fresh+[row(109)],raw,G.ASOF)
        with self.assertRaisesRegex(ValueError,"DUPLICATE_KEY"):
            G.exact_replay(p,old,saved,fresh+[row(i) for i in range(3)],raw,"2026-12-16")
        import qmt_extra_financial_cache_import as I
        source={name:[] for name in I.E.FIN_TABLES}
        source["Capital"]=[{"_index":"0",**row(0)}]
        def prior(extra,code,table):
            return ("2026-12-14",I._rows(source[table])) if table=="Capital" else (None,None)
        with patch.object(I,"_prior_rows",side_effect=prior),patch.object(G,"validate_if_active",
                side_effect=ValueError("SOURCE_HISTORY_CONFLICT test guard reached")) as validate:
            with self.assertRaisesRegex(ValueError,"guard reached"):
                I._plan_symbol(Path("."),G.CODE,G.ASOF,source,
                    capital_approved_symbol=G.CODE,capital_extension_workspace=Path("."))
            validate.assert_called_once()
if __name__=="__main__":unittest.main()
