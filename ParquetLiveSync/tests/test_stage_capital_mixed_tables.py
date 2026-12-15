import json,sys,unittest
from collections import Counter
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import stage_capital_mixed_tables as M

class MixedTests(unittest.TestCase):
    def test_exact_scope(self):
        self.assertEqual(len(M.PINS),14)
        self.assertEqual(len(M.DATE_PINS),9)
        self.assertFalse(set(M.PINS)&set(M.DATE_PINS))
        self.assertEqual(sum(p[2] for p in M.PINS.values()),1476)
        self.assertEqual(sum(p[3] for p in M.PINS.values()),16)
        c=Counter()
        for p in M.PINS.values():c.update(p[4])
        self.assertEqual(c,{"Top10Holder":90,"HolderNum":9,"Top10FlowHolder":30})
        self.assertEqual(sum(1+len(p[4]) for p in M.PINS.values()),32)
    def test_strict_multiset_addition(self):
        old=Counter(a=2,b=1);new=Counter(a=2,b=1,c=2)
        x=M.strict_delta(old,new,"2026-11-18",2)
        self.assertEqual(x["added_rows"],2)
        self.assertEqual(x["current_rows"],5)
        self.assertFalse(x["publication_semantics_certified"])
    def test_missing_duplicate_or_wrong_added_count_rejected(self):
        with self.assertRaisesRegex(ValueError,"HISTORY_LOSS"):
            M.strict_delta(Counter(a=2),Counter(a=1,b=2),"2026-11-18",2)
        with self.assertRaisesRegex(ValueError,"ADDITION_COUNT"):
            M.strict_delta(Counter(a=1),Counter(a=1,b=1),"2026-11-18",2)
    def test_no_same_day_replacement_or_future_baseline(self):
        for day in (M.ASOF,"2026-12-16"):
            with self.assertRaises(ValueError):
                M.strict_delta(Counter(a=1),Counter(a=1,b=1),day,1)
        self.assertEqual(M.strict_delta(Counter(a=1),Counter(a=1),M.ASOF,0)["added_rows"],0)
    def test_date_profile_does_not_guess_or_emit_raw_values(self):
        def row(r,a):return dict(m_timetag=r,m_anntime=a)
        old=Counter([json.dumps(row(20260930,20261031),sort_keys=True)])
        fresh=[row(20260930,20261031),row(20261130,0),row(20261201,20261130),
            row(20261201,20261216),row(20261101,20261201)]
        p=M.date_profile(old,fresh,M.ASOF)
        self.assertEqual(sum(x["rows"] for x in p),4)
        self.assertEqual({x["reason"] for x in p},{"UNVERIFIED_DATE_ENCODING","REPORT_AFTER_ANNOUNCEMENT",
            "ANNOUNCEMENT_AFTER_OBSERVATION","CALENDAR_DATES_VALID"})
        self.assertIn("ZERO_INTEGER",{x["announcement_shape"] for x in p})
        self.assertNotIn("20261130",json.dumps(p))
    def test_import_does_not_preload_production_modules(self):
        import subprocess
        r=subprocess.run([sys.executable,"-B","-c","import sys;import stage_capital_mixed_tables;assert 'qmt_extra_data' not in sys.modules;assert 'qmt_extra_financial_cache_import' not in sys.modules"],
            cwd=str(Path(__file__).resolve().parents[1]),capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
if __name__=="__main__":unittest.main()
