"""Pure contract checks for the read-only legacy-240 migration inventory."""
from __future__ import annotations

from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plan_paid241_legacy_month_readonly as M


class NovemberMigrationPlannerTests(unittest.TestCase):
    def test_01_some_241_source_days_are_insufficient_for_full_month(self):
        result=M.summarize(
            ["2026-11-02","2026-11-03","2026-11-13"],
            [{"code":"600000.SH","days":["2026-11-02","2026-11-03"]},
             {"code":"000001.SZ","days":["2026-11-03"]}],
            "2026-11")
        self.assertEqual(result["old_days_without_pinned_qmt_241_source"],1)
        self.assertEqual(result["old_days_with_any_pinned_qmt_241_source"],2)
        self.assertEqual(result["source_241_verified_stock_days"],3)
        self.assertFalse(result["old_month_full_241_replacement_authorized"])
        self.assertFalse(result["source_complete_for_all_old_stock_days_certified"])

    def test_02_same_dates_do_not_certify_entire_stock_universe(self):
        result=M.summarize(["2026-11-12"],
                           [{"code":"600000.SH","days":["2026-11-12"]}],
                           "2026-11")
        self.assertEqual(result["old_days_without_pinned_qmt_241_source"],0)
        self.assertFalse(result["source_complete_for_all_old_stock_days_certified"])

    def test_03_old_month_absent_rejected(self):
        with self.assertRaisesRegex(ValueError,"OLD_MONTH_DAY_SET_INVALID"):
            M.summarize([],[],"2026-11")

    def test_04_mixed_month_dates_rejected(self):
        with self.assertRaisesRegex(ValueError,"OLD_MONTH_DAY_SET_INVALID"):
            M.summarize(["2026-10-30"],[],"2026-11")

    def test_05_broken_source_entries_rejected(self):
        with self.assertRaisesRegex(ValueError,"SOURCE_ENTRIES_INVALID"):
            M.summarize(["2026-11-12"],[{"code":"600000.SH"}],"2026-11")

    def test_06_refuses_october_until_legacy_240_fragments_proved(self):
        with self.assertRaisesRegex(ValueError,"ONLY_NOVEMBER_PILOT"):
            M.inspect("D:/stock","D:/QMT","2026-10")


    def test_07_known_ledger_error_reports_safe_code_without_private_data(self):
        output=StringIO()
        with patch.object(M,"inspect",side_effect=ValueError(
                "MIGRATION_PRIOR_PHYSICAL_LEDGER_MISSING")):
            with redirect_stdout(output):
                rc=M.main(["--root","D:/stock","--stage","D:/sealed",
                           "--workspace","D:/secret/work","--month","2026-11"])
        self.assertEqual(rc,3)
        report=json.loads(output.getvalue())
        self.assertEqual(report["failed_stage"],"INPUT")
        self.assertEqual(report["failure_code"],
                         "MIGRATION_PRIOR_PHYSICAL_LEDGER_MISSING")
        self.assertFalse(report["market_files_written"])
        self.assertNotIn("D:/secret/work",output.getvalue())

    def test_08_private_path_in_unexpected_error_is_never_printed(self):
        secret="C:/Users/Trader/private/600000.SH-tick-10.23.json"
        output=StringIO()
        with patch.object(M,"inspect",side_effect=ValueError(secret)):
            with redirect_stdout(output):
                rc=M.main(["--root","D:/stock","--stage","D:/qmt",
                           "--workspace","D:/work"])
        report=json.loads(output.getvalue())
        self.assertEqual(rc,3)
        self.assertEqual(report["failure_code"],
                         "MIGRATION_INPUT_READONLY_VALIDATION_FAILED")
        self.assertNotIn(secret,output.getvalue())
        self.assertNotIn("600000.SH",output.getvalue())
        self.assertFalse(report["migration_apply_performed"])

    def test_09_source_proof_stage_is_identified_without_exception_text(self):
        def failed_scan(*args, **kwargs):
            kwargs["trace"]["stage"]="QMT_SEALED_RECEIPTS"
            raise FileNotFoundError("D:/sensitive/receipt/000001.SZ.json")
        output=StringIO()
        with patch.object(M,"inspect",side_effect=failed_scan):
            with redirect_stdout(output):
                rc=M.main(["--root","D:/stock","--stage","D:/qmt",
                           "--workspace","D:/work"])
        self.assertEqual(rc,3)
        report=json.loads(output.getvalue())
        self.assertEqual(report["failed_stage"],"QMT_SEALED_RECEIPTS")
        self.assertEqual(report["failure_code"],
                         "MIGRATION_QMT_SEALED_RECEIPTS_READONLY_VALIDATION_FAILED")
        self.assertNotIn("D:/sensitive",output.getvalue())

    def test_10_known_sha_failure_retains_specific_safe_code(self):
        code="MIGRATION_QMT_NATIVE_241_SOURCE_SHA_CHANGED"
        self.assertEqual(M._safe_failure_code(ValueError(code),"PINNED_QMT_MONTH_SHA"),
                         code)
        self.assertEqual(
            M._safe_failure_code(KeyError("D:/secret"),"CANONICAL_LEDGER"),
            "MIGRATION_CANONICAL_LEDGER_READONLY_VALIDATION_FAILED")


if __name__ == "__main__":
    unittest.main()
