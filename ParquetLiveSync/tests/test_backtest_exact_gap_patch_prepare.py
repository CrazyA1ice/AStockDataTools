"""Pure receipt admission tests, independent of QMT and PyArrow."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_patch_prepare as P

class PatchPrepareTests(unittest.TestCase):
    def receipt(self):
        return {"summary":{"format":"exact_gap_source_pilot_v1","formal_market_files_written":False,
                           "minute_private_stockdays":1},
                "minute":[{"month":"2026-11","symbol":"BJ920000","formal_day_sha256":"day",
                           "formal_minute_sha256":"minute","records":[
                           {"day":"2026-11-25","classification":"VERIFIED_PRIVATE_241"},
                           {"day":"2026-11-26","classification":"UNRESOLVED:no source"}]}]}

    def test_only_verified_exact_keys(self):
        self.assertEqual(P.receipt_keys(self.receipt()),{("2026-11-25","BJ920000"):("day","minute")})

    def test_duplicate_and_wrong_month_refused(self):
        doc=self.receipt()
        doc["minute"][0]["records"].append(doc["minute"][0]["records"][0].copy())
        with self.assertRaisesRegex(ValueError,"DUPLICATE_OR_WRONG_MONTH"):
            P.receipt_keys(doc)
        doc=self.receipt()
        doc["minute"][0]["records"][0]["day"]="2026-10-25"
        with self.assertRaisesRegex(ValueError,"DUPLICATE_OR_WRONG_MONTH"):
            P.receipt_keys(doc)

    def test_summary_count_and_write_flag(self):
        doc=self.receipt()
        doc["summary"]["minute_private_stockdays"]=2
        with self.assertRaisesRegex(ValueError,"RECEIPT_COUNT_MISMATCH"):
            P.receipt_keys(doc)
        doc=self.receipt()
        doc["summary"]["formal_market_files_written"]=True
        with self.assertRaisesRegex(ValueError,"RECEIPT_IDENTITY"):
            P.receipt_keys(doc)

    def test_actual_key_count_reconciliation(self):
        key=("2026-11-25","BJ920000")
        expected={key:("day","minute")}
        P.reconcile_keys(expected,{key:[None]*241})
        with self.assertRaisesRegex(ValueError,"KEY_MISMATCH"):
            P.reconcile_keys(expected,{})
        with self.assertRaisesRegex(ValueError,"COUNT_NOT_241"):
            P.reconcile_keys(expected,{key:[None]*240})
        with self.assertRaisesRegex(ValueError,"KEY_MISMATCH"):
            P.reconcile_keys(expected,{key:[None]*241,("2026-11-26","BJ920000"):[None]*241})

if __name__=="__main__":
    unittest.main()
