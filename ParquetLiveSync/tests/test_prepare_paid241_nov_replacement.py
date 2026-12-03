"""Local backup and DAY acceptance regressions; never writes market data."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
from collections import Counter
from unittest.mock import patch
import hashlib,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import prepare_paid241_nov_replacement as P
import qmt_backtest_bulk_private as B

def rows():
    return [{"ts":int(datetime(2026,11,2,h,m,tzinfo=B.CN).timestamp()*1000),
             "symbol":"SH600000","open":10.,"high":10.,"low":10.,"close":10.,
             "volume":100.,"amount":1000.} for h,m in sorted(B.GRID)]

class NovPreparationTests(unittest.TestCase):
    def test_01_backup_identical_and_reused(self):
        with TemporaryDirectory() as t:
            src=Path(t)/"src"; src.write_bytes(b"old")
            dst=Path(t)/"backup"/"old"
            sha=hashlib.sha256(b"old").hexdigest()
            self.assertEqual(P.backup_once(src,dst,sha),str(dst))
            self.assertEqual(P.backup_once(src,dst,sha),str(dst))
            self.assertEqual(dst.read_bytes(),b"old")
    def test_02_different_backup_is_not_overwritten(self):
        with TemporaryDirectory() as t:
            src=Path(t)/"src"; src.write_bytes(b"old")
            dst=Path(t)/"backup"; dst.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError,"BACKUP_SHA_MISMATCH"):
                P.backup_once(src,dst,hashlib.sha256(b"old").hexdigest())
            self.assertEqual(dst.read_bytes(),b"other")
    def test_03_changed_source_fails_before_backup(self):
        with TemporaryDirectory() as t:
            src=Path(t)/"src"; src.write_bytes(b"old")
            dst=Path(t)/"backup"
            with self.assertRaisesRegex(ValueError,"BACKUP_SOURCE_SHA"):
                P.backup_once(src,dst,"wrong")
            self.assertFalse(dst.exists())
    def test_04_real_241_daily_sum_matches(self):
        r=rows(); daily={**r[0],"volume":24100.,"amount":241000.}
        refs=P.day_reference([daily]); seen=set(); counts=Counter(); samples=[]
        P.compare_group(r,refs,seen,counts,samples)
        self.assertEqual(counts,{"PASS":1}); self.assertEqual(samples,[])
        self.assertEqual(seen,{("2026-11-02","SH600000")})
    def test_05_no_day_reference_is_visible_not_pass(self):
        counts=Counter(); samples=[]
        P.compare_group(rows(),{},set(),counts,samples)
        self.assertEqual(counts,{"DAY_REFERENCE_MISSING":1})
        self.assertEqual(samples[0]["symbol"],"SH600000")
    def test_06_daily_amount_difference_is_reported(self):
        r=rows(); daily={**r[0],"volume":24100.,"amount":1000.}
        counts=Counter()
        P.compare_group(r,P.day_reference([daily]),set(),counts,[])
        self.assertEqual(counts["Independent official DAY amount discrepancy"],1)
    def test_07_duplicate_day_or_candidate_key_rejected(self):
        r=rows()
        with self.assertRaisesRegex(ValueError,"DAY_REFERENCE_DUPLICATE"):
            P.day_reference([r[0],r[1]])
        with self.assertRaisesRegex(ValueError,"DUPLICATE_STOCKDAY"):
            P.compare_group(r,{}, {("2026-11-02","SH600000")},Counter(),[])
    def test_08_candidate_never_swapped_by_prepare(self):
        s=(Path(P.__file__)).read_text(encoding="utf-8")
        self.assertNotIn("os.replace(",s)
        self.assertNotIn("install_month(",s)
        self.assertNotIn("Register-ScheduledTask",s)

if __name__=="__main__":
    unittest.main()
