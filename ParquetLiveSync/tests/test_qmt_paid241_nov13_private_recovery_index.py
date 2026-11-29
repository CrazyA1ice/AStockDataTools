"""Synthetic-only private Nov13 recovery index: no live QMT SDK or market writes."""
from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0,str(HERE))

import qmt_paid241_nov13_private_recovery_index as M


class PrivateRecoveryIndexTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"legacy-market"
        self.ledger=Path(tmp.name)/"ledger"
        self.dat=Path(tmp.name)/"qmt-dat"
        self.work=Path(tmp.name)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_paid241_nov13_api_refetch"
        for path in (self.root,self.ledger,self.dat,self.work,self.work/"candidates"):
            path.mkdir(parents=True,exist_ok=True)
        self.code="000002.SZ"
        self.data_bytes=b"PRIVATE-SYNTHETIC-241-BAR-CANDIDATE"
        self.old_bytes=b"before-original-QMT-DAT"
        self.pre_sha=hashlib.sha256(self.old_bytes).hexdigest()
        self.cur_sha="b"*64
        self.candidate_sha=hashlib.sha256(self.data_bytes).hexdigest()
        self.folder=self.work/"000002_SZ"
        self.folder.mkdir()
        self.backup=self.folder/("preimage-"+self.pre_sha+".DAT")
        self.backup.write_bytes(self.old_bytes)
        self.candidate=self.work/"candidates"/(
            "000002_SZ-20261113-20261113-"+self.candidate_sha[:16]+".jsonl")
        self.candidate.write_bytes(self.data_bytes)
        self.sdk=object()
        self.allowed=(self.code,)
        self.calls=[]
        patches=[
            patch.object(M.F,"validate",return_value=(self.dat,self.work)),
            patch.object(M.B,"legacy_allowlist",side_effect=lambda *_:self.allowed),
            patch.object(M.R,"verify_legacy_snapshot_unchanged",
                         return_value=True),
            patch.object(M.F,"source_path",return_value=self.dat/"fake.dat"),
            patch.object(M.N,"fingerprint",return_value={"sha256":self.cur_sha}),
            patch.object(M.V,"verify",side_effect=self.verify),
        ]
        for obj in patches:
            obj.start()
            self.addCleanup(obj.stop)

    def verify(self,*args,**kwargs):
        self.calls.append((args,kwargs))
        return {
            "native_241_bar_count":241,
            "physical_DAT_241_clock_verified":True,
            "all_241_private_candidate_vs_local_DAT_OHLCVA_verified":True,
            "QMT_history_download_called":False,
        }

    def build(self):
        return M.build(self.root,self.ledger,self.dat,self.work,
                       reader=self.sdk,emit=lambda _:None)

    def test_01_default_build_validates_exact_stock_and_ledger(self):
        item=self.build()
        self.assertEqual(item["status"],"PRIVATE_NOV13_RECOVERED_241_INDEX_READONLY")
        self.assertEqual(item["recovered_private_stockdays"],1)
        self.assertEqual(item["remaining_original_stockdays_by_count_only"],5214)
        self.assertEqual(item["recovered"][0]["stock"],self.code)
        self.assertEqual(item["recovered"][0]["original_dat_preimage_sha256"],self.pre_sha)
        self.assertEqual(item["recovered"][0]["private_241_candidate_sha256"],self.candidate_sha)
        self.assertFalse(item["market_files_written"])
        self.assertFalse(item["QMT_history_download_called"])
        self.assertFalse(item["purchased_241_semantics_verified"])
        self.assertEqual(self.calls[0][1]["allowlist"],(self.code,))
        self.assertEqual(self.calls[0][1]["reader"],self.sdk)

    def test_02_default_build_is_read_only(self):
        before=set(str(f.relative_to(self.work)) for f in self.work.rglob("*"))
        self.build()
        after=set(str(f.relative_to(self.work)) for f in self.work.rglob("*"))
        self.assertEqual(before,after)
        self.assertFalse((self.work/"recovery-index").exists())

    def test_03_private_index_exclusive_create_persists_sha(self):
        status=self.build()
        receipt=M.save_new_private_receipt(self.work,status)
        path=Path(receipt["receipt_file"])
        self.assertEqual(path.parent,self.work/"recovery-index")
        self.assertTrue(path.exists())
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                         receipt["receipt_sha256"])
        self.assertEqual(json.loads(path.read_text()),status)

    def test_04_existing_receipt_blocks_immutable_overwrite(self):
        record=self.build()
        first=M.save_new_private_receipt(self.work,record)
        original=Path(first["receipt_file"]).read_bytes()
        with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_RECEIPT_ALREADY_EXISTS"):
            M.save_new_private_receipt(self.work,record)
        self.assertEqual(Path(first["receipt_file"]).read_bytes(),original)

    def test_05_unknown_symbol_in_private_work_denied(self):
        self.allowed=("600000.SH",)
        with self.assertRaisesRegex(ValueError,
                    "RECOVERY_INDEX_STOCK_OUTSIDE_PINNED_LEGACY_LEDGER"):
            self.build()
        self.assertEqual(len(self.calls),0)

    def test_06_missing_candidate_denied_without_new_receipt(self):
        self.candidate.unlink()
        with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_CANDIDATE_NOT_UNIQUE"):
            self.build()
        self.assertFalse((self.work/"recovery-index").exists())

    def test_07_changed_filename_sha_denied(self):
        self.candidate.rename(self.candidate.with_name(
            self.candidate.name.replace(self.candidate_sha[:16],"f"*16)))
        with self.assertRaisesRegex(ValueError,
                    "RECOVERY_INDEX_CANDIDATE_FILENAME_SHA_MISMATCH"):
            self.build()

    def test_08_duplicate_preimages_force_manual_review(self):
        (self.folder/("preimage-"+"e"*64+".DAT")).write_bytes(b"another")
        with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_PREIMAGE_NOT_UNIQUE"):
            self.build()

    def test_09_no_changed_live_qmt_dat_denied(self):
        with patch.object(M.N,"fingerprint",return_value={"sha256":self.pre_sha}):
            with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_QMT_DAT_NOT_CHANGED"):
                self.build()
        self.assertEqual(self.calls,[])

    def test_10_private_candidate_corruption_denied_by_triple_sha_verifier(self):
        with patch.object(M.V,"verify",side_effect=ValueError(
                     "REVERIFY_PRIVATE_CANDIDATE_SHA_INVALID")):
            with self.assertRaisesRegex(ValueError,"REVERIFY_PRIVATE_CANDIDATE_SHA_INVALID"):
                self.build()

    def test_11_169_row_candidate_never_certifies_241(self):
        with patch.object(M.V,"verify",return_value={
                "native_241_bar_count":169,
                "physical_DAT_241_clock_verified":False,
                "all_241_private_candidate_vs_local_DAT_OHLCVA_verified":False}):
            with self.assertRaisesRegex(ValueError,
                                         "RECOVERY_INDEX_PRIVATE_241_NOT_REVERIFIED"):
                self.build()

    def test_12_missing_private_work_cannot_create_anything(self):
        with tempfile.TemporaryDirectory() as directory:
            absent=Path(directory)/"not-created"
            with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_PRIVATE_ROOT_INVALID"):
                M.inventory(absent)
            self.assertFalse(absent.exists())

    def test_13_source_folder_symlink_not_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            genuine=Path(directory)/"outside"
            self.folder.rename(genuine)
            try:
                self.folder.symlink_to(genuine,target_is_directory=True)
            except (OSError,NotImplementedError):
                self.skipTest("This test host disallows symlink creation")
            with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_STOCK_FOLDER_UNSAFE"):
                self.build()

    def test_14_extraneous_unrelated_private_file_not_imported(self):
        (self.work/"README_UNRELATED.txt").write_text("not a candidate")
        result=self.build()
        self.assertEqual(result["recovered_private_stockdays"],1)

    def test_15_second_legitimate_stock_is_included_with_full_ledger_membership(self):
        second="000006.SZ"
        self.allowed=(self.code,second)
        folder=self.work/"000006_SZ"
        folder.mkdir()
        (folder/("preimage-"+"c"*64+".DAT")).write_bytes(b"second stock mock original")
        (self.work/"candidates"/(
             "000006_SZ-20261113-20261113-"+self.candidate_sha[:16]+".jsonl")
         ).write_bytes(self.data_bytes)
        report=self.build()
        self.assertEqual(report["recovered_private_stockdays"],2)
        self.assertEqual([i["stock"] for i in report["recovered"]],
                         [self.code,second])
        self.assertEqual(len(self.calls),2)

    def test_16_duplicate_candidate_names_for_one_code_denied(self):
        (self.work/"candidates"/(
            "000002_SZ-20261113-20261113-"+"d"*16+".jsonl")).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_CANDIDATE_NOT_UNIQUE"):
            self.build()

    def test_17_diagnostic_failure_redacts_private_vendor_exception(self):
        msg=StringIO()
        with patch.object(M,"build",side_effect=RuntimeError(
                    "D:/Users/Private/stock/raw_price.csv OHLC=10")):
            with redirect_stdout(msg):
                code=M.main(["--root",str(self.root),
                    "--workspace",str(self.ledger),
                    "--data-dir",str(self.dat),"--work",str(self.work)])
        self.assertEqual(code,3)
        self.assertNotIn("D:/Users",msg.getvalue())
        self.assertEqual(json.loads(msg.getvalue())["failure_code"],
                         "RECOVERY_INDEX_UNKNOWN_REVIEW_REQUIRED")

    def test_18_nonexistent_backup_after_external_error_denied(self):
        self.backup.unlink()
        with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_PREIMAGE_NOT_UNIQUE"):
            self.build()

    def test_19_invalid_backup_name_denied(self):
        self.backup.rename(self.folder/"unrelated.DAT")
        with self.assertRaisesRegex(ValueError,"RECOVERY_INDEX_PREIMAGE_NAME_INVALID"):
            self.build()

    def test_20_non_private_receipt_folder_symlink_denied(self):
        result=self.build()
        with tempfile.TemporaryDirectory() as other:
            linked=self.work/"recovery-index"
            try:
                linked.symlink_to(other,target_is_directory=True)
            except (OSError,NotImplementedError):
                self.skipTest("Test OS disallows creating symlink")
            with self.assertRaises(ValueError):
                M.save_new_private_receipt(self.work,result)
            self.assertEqual(list(Path(other).iterdir()),[])


if __name__=="__main__":
    unittest.main()
