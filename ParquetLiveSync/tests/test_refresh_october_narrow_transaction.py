import copy
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import refresh_october_narrow_transaction as R

class RefreshTests(unittest.TestCase):
    def ledgers(self):
        old={"format":"test","periods":{"1min":{"2026-10":{"sha":"old"},
            "2026-11":{"sha":"nov"},"2026-12":{"sha":"dec-old"}}}}
        staged=copy.deepcopy(old)
        staged["periods"]["1min"]["2026-10"]={"sha":"new"}
        current=copy.deepcopy(old)
        current["periods"]["1min"]["2026-12"]={"sha":"dec-new"}
        current["periods"]["1min"]["2027-01"]={"sha":"jan"}
        return old,staged,current

    def test_preserve_later_daily_entries(self):
        old,staged,current=self.ledgers()
        before=copy.deepcopy(current)
        result=R.merge_shared(old,staged,current,[("periods","1min","2026-10")])
        self.assertEqual(current,before)
        before["periods"]["1min"]["2026-10"]={"sha":"new"}
        self.assertEqual(result,before)

    def test_target_month_drift_refused(self):
        old,staged,current=self.ledgers()
        current["periods"]["1min"]["2026-10"]={"sha":"external"}
        with self.assertRaisesRegex(ValueError,"OCTOBER_LEDGER_ENTRY_CHANGED"):
            R.merge_shared(old,staged,current,[("periods","1min","2026-10")])

    def test_original_staging_must_not_change_other_months(self):
        old,staged,current=self.ledgers()
        staged["periods"]["1min"]["2026-11"]={"sha":"wrong"}
        with self.assertRaisesRegex(ValueError,"DELTA_OUTSIDE_OCTOBER"):
            R.merge_shared(old,staged,current,[("periods","1min","2026-10")])

    def test_four_derived_month_entries(self):
        periods=("5min","15min","30min","60min")
        old={"months":{p:{"2026-10":"old","2026-12":"old-dec"} for p in periods}}
        staged=copy.deepcopy(old);current=copy.deepcopy(old)
        for p in periods:
            staged["months"][p]["2026-10"]="new"
            current["months"][p]["2026-12"]="new-dec"
        result=R.merge_shared(old,staged,current,[("months",p,"2026-10") for p in periods])
        self.assertTrue(all(result["months"][p]=={"2026-10":"new","2026-12":"new-dec"} for p in periods))

    def test_private_link_requires_matching_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/"a";b=Path(tmp)/"b"
            a.write_bytes(b"private")
            with self.assertRaisesRegex(ValueError,"PRIVATE_SOURCE_SHA"):
                R.link_private(a,b,"wrong")
            self.assertFalse(b.exists())
            R.link_private(a,b,R.A.sha(a))
            self.assertEqual(a.read_bytes(),b.read_bytes())
            self.assertEqual(R.A.sha(a),R.A.sha(b))

if __name__=="__main__":unittest.main()
