"""Pure contract checks for the read-only legacy-240 migration inventory."""
from __future__ import annotations

from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
import json
import sys
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq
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


    def test_11_missing_241_source_dates_are_exact_and_sorted(self):
        result=M.summarize(
            ["2026-11-13", "2026-11-02", "2026-11-12"],
            [{"code":"600000.SH","days":["2026-11-02","2026-11-12"]},
             {"code":"000001.SZ","days":["2026-11-12"]}],
            "2026-11")
        self.assertEqual(result["old_days_without_pinned_qmt_241_source_dates"],
                         ["2026-11-13"])
        self.assertEqual([item["day"] for item in
                          result["old_day_pinned_241_source_inventory"]],
                         ["2026-11-02", "2026-11-12", "2026-11-13"])
        self.assertEqual([item["pinned_qmt_241_source_stock_days"] for item in
                          result["old_day_pinned_241_source_inventory"]],
                         [1, 2, 0])
        self.assertFalse(result["old_month_full_241_replacement_authorized"])

    def test_12_no_daily_ledger_source_never_claims_native_241(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=M.inspect_existing_daily_stages(
                tmp,"2026-11",["2026-11-13"],["BOOTSTRAP:old"])
        self.assertEqual(output["daily_stage_dates"][0]["status"],
                         "NO_LEDGER_DAILY_SOURCE_241_NOT_CERTIFIED")
        self.assertEqual(output["daily_stage_241_certified_stock_days"],0)

    def test_13_missing_daily_staged_file_is_not_a_241_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=M.inspect_existing_daily_stages(
                tmp,"2026-11",["2026-11-13"],
                ["DAILY:2026-11-13:"+"a"*64])
        self.assertEqual(output["daily_stage_dates"][0]["status"],
                         "LEGACY_LEDGER_PRESENT_DAILY_STAGE_MISSING")

    def _synthetic_daily(self, folder, *, bars=240, contract=None):
        root=Path(folder)
        daily=root/"daily"
        daily.mkdir(exist_ok=True)
        day="2026-11-13"
        rows=[{"ts":1794514200000+i*60000,"symbol":"SH600000",
               "open":10.,"high":10.,"low":10.,"close":10.,
               "volume":2.,"amount":200.} for i in range(bars)]
        target=daily/(day+".parquet")
        pq.write_table(pa.Table.from_pylist(rows,schema=M.S.SCHEMA),target)
        sha=M.L.hash_file(target)
        receipt={"format":M.LEGACY_DAILY_FORMAT,"date":day,
                 "sha256":sha,"rows":bars,"stock_days_accepted":1}
        if contract is not None:
            receipt["minute_grid_contract"]=contract
        (daily/(day+".json")).write_text(json.dumps(receipt),encoding="utf-8")
        return day,sha,target,receipt

    def test_14_old_daily_240_sha_matches_but_is_never_native_241_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            day,sha,target,receipt=self._synthetic_daily(tmp)
            output=M.inspect_existing_daily_stages(
                tmp,"2026-11",[day],["DAILY:"+day+":"+sha])
            record=output["daily_stage_dates"][0]
            self.assertEqual(record["status"],
                             "LEGACY_240_DAILY_STAGE_SHA_VERIFIED_NO_0930_PROOF")
            self.assertEqual(record["physical_rows"],240)
            self.assertEqual(record["receipt_stock_days_accepted"],1)
            self.assertFalse(record["separate_0930_certified"])
            self.assertFalse(output["full_241_migration_authorized"])
            self.assertEqual(M.L.hash_file(target),sha)

    def test_15_changed_existing_daily_source_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            day,sha,target,receipt=self._synthetic_daily(tmp)
            target.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError,
                    "MIGRATION_LEGACY_DAILY_STAGE_RECEIPT_SHA_MISMATCH"):
                M.inspect_existing_daily_stages(
                    tmp,"2026-11",[day],["DAILY:"+day+":"+sha])

    def test_16_unsupported_239_row_receipt_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            day,sha,target,receipt=self._synthetic_daily(tmp,bars=239)
            with self.assertRaisesRegex(ValueError,
                    "MIGRATION_LEGACY_DAILY_STAGE_ROW_COUNT_INVALID"):
                M.inspect_existing_daily_stages(
                    tmp,"2026-11",[day],["DAILY:"+day+":"+sha])

    def test_17_new_daily_241_still_lacks_grid_and_stockday_certification(self):
        with tempfile.TemporaryDirectory() as tmp:
            day,sha,target,receipt=self._synthetic_daily(
                tmp,bars=241,contract=M.S.PAID_241_CONTRACT)
            out=M.inspect_existing_daily_stages(
                tmp,"2026-11",[day],["DAILY:"+day+":"+sha])
            item=out["daily_stage_dates"][0]
            self.assertEqual(item["status"],
                             "NEW_241_DAILY_STAGE_SHA_VERIFIED_GRID_NOT_CERTIFIED")
            self.assertFalse(item["separate_0930_certified"])
            self.assertEqual(out["daily_stage_241_certified_stock_days"],0)

    def test_18_duplicate_daily_ledger_source_identity_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            sid="DAILY:2026-11-13:"+"a"*64
            with self.assertRaisesRegex(ValueError,
                    "MIGRATION_LEGACY_DAILY_LEDGER_ID_INVALID"):
                M.inspect_existing_daily_stages(
                    tmp,"2026-11",["2026-11-13"],[sid,sid])

    def test_19_daily_stage_symlink_rejected_before_receipt_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            daily=root/"daily"
            daily.mkdir()
            original=Path.is_symlink
            with patch.object(Path,"is_symlink",
                    lambda p: p==daily or original(p)):
                with self.assertRaisesRegex(ValueError,
                        "MIGRATION_LEGACY_DAILY_STAGE_LINKED"):
                    M.inspect_existing_daily_stages(
                        root,"2026-11",["2026-11-13"],[])

    def test_20_unrelated_daily_file_is_never_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            day,sha,target,receipt=self._synthetic_daily(tmp)
            (Path(tmp)/"daily"/"2026-11-25.json").write_bytes(b"invalid json")
            out=M.inspect_existing_daily_stages(
                tmp,"2026-11",[day],["DAILY:"+day+":"+sha])
            self.assertEqual(len(out["daily_stage_dates"]),1)


if __name__ == "__main__":
    unittest.main()
