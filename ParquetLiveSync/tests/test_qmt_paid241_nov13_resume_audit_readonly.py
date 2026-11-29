"""Synthetic regression suite for no-download resumable Nov13 QMT recovery audit."""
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

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0,str(HERE))

import qmt_paid241_nov13_resume_audit_readonly as M


class ResumeAuditTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.market=root/"legacy"
        self.ws=root/"market_update"
        self.dat=root/"qmt_dat"
        self.work=root/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_paid241_nov13_api_refetch"
        for p in (self.market,self.ws,self.dat,self.work,self.work/"candidates"):
            p.mkdir(parents=True,exist_ok=True)
        self.recovered="000002.SZ"
        # The production checkpoint format is tied to EXACTLY 5,215
        # entries in the frozen legacy month ledger. Keep the 7 foreground
        # symbols used by the original synthetic flow, then add unique
        # synthetic tail symbols: all default/50-row bounded scans still
        # select the same first three, but receipt validation tests now
        # exercise the REAL pinned 5,215-entry contract.
        foreground=("000001.SZ","000002.SZ","000006.SZ",
                    "000007.SZ","000008.SZ","000009.SZ",
                    "600000.SH")
        synthetic_tail=tuple(f"{num:06d}.SH"
                             for num in range(600001,605209))
        self.codes=foreground+synthetic_tail
        self.assertEqual(len(self.codes),5215)
        self.assertEqual(len(set(self.codes)),5215)
        self.stock_folder=self.work/"000002_SZ"
        self.stock_folder.mkdir()
        self.candidate=self.work/"candidates"/(
            "000002_SZ-20261113-20261113-" + "a"*16 + ".jsonl")
        self.candidate.write_text("only synthetic content")
        self.reader=object()
        self.source_calls=[]
        self.verified_calls=[]
        self.patches=[
            patch.object(M.F,"validate",return_value=(self.dat,self.work)),
            patch.object(M.B,"legacy_allowlist",return_value=self.codes),
            patch.object(M.I,"inventory",return_value={self.recovered:self.stock_folder}),
            patch.object(M.I,"one_stock",side_effect=self.fake_verified),
            patch.object(M.B,"_source_full_or_suffix",side_effect=self.fake_source),
            patch.object(M.R,"verify_legacy_snapshot_unchanged",return_value=True),
        ]
        for obj in self.patches:
            obj.start()
            self.addCleanup(obj.stop)

    def fake_verified(self,datadir,work,code,folder,reader):
        self.verified_calls.append(code)
        return {"stock":code,"native_241_bars_verified":241,
                "private_241_candidate_sha256":"a"*64}

    def fake_source(self,datadir,code,reader):
        self.source_calls.append(code)
        return (self.dat/(code+".DAT"),{"sha256":"c"*64},
                {"bars":169},False)

    def audit(self,**kwargs):
        return M.audit(self.market,self.ws,self.dat,self.work,
                       reader=self.reader,emit=lambda _:None,**kwargs)

    def test_01_rechecks_recovered_and_selects_next_three_deterministically(self):
        report=self.audit()
        self.assertEqual(report["verified_recovered_count"],1)
        self.assertEqual([x["stock"] for x in report["next_batch"]],
                         ["000006.SZ","000007.SZ","000008.SZ"])
        self.assertEqual(report["new_stockdays_inspected"],3)
        self.assertEqual(self.verified_calls,[self.recovered])
        self.assertNotIn(self.recovered,self.source_calls)
        self.assertTrue(report["next_batch_ready_for_separate_authorization"])
        self.assertFalse(report["QMT_history_download_called"])
        self.assertFalse(report["market_files_written"])
        self.assertFalse(report["legacy_month_replacement_authorized"])

    def test_02_default_does_not_create_any_private_receipt_or_mutate(self):
        before=set(str(p.relative_to(self.work)) for p in self.work.rglob("*"))
        self.audit()
        self.assertEqual(before,set(str(p.relative_to(self.work))
                                    for p in self.work.rglob("*")))
        self.assertFalse((self.work/"batch-plans").exists())

    def test_03_interrupted_original_backup_is_quarantined_without_retry(self):
        with patch.object(M.I,"one_stock",side_effect=ValueError(
                "RECOVERY_INDEX_CANDIDATE_NOT_UNIQUE")):
            report=self.audit()
        self.assertEqual(report["verified_recovered_count"],0)
        self.assertEqual(report["isolated_for_manual_review_count"],1)
        self.assertEqual(report["isolated_for_manual_review"][0]["stock"],
                         self.recovered)
        self.assertEqual(report["isolated_for_manual_review"][0]["reason"],
                         "RECOVERY_INDEX_CANDIDATE_NOT_UNIQUE")
        self.assertFalse(report["next_batch_ready_for_separate_authorization"])
        self.assertNotIn(self.recovered,self.source_calls)

    def test_04_arbitrary_sdk_exception_is_redacted_and_isolated(self):
        with patch.object(M.I,"one_stock",side_effect=RuntimeError(
                "C:/user/private/OHLC=15")):
            report=self.audit()
        self.assertEqual(report["isolated_for_manual_review"][0]["reason"],
                         "RESUME_SOURCE_OR_SDK_REVIEW_REQUIRED")
        self.assertNotIn("C:/user",json.dumps(report))

    def test_05_invalid_next_limit_fail_closed(self):
        for value in (0,4,-1,True):
            with self.assertRaisesRegex(ValueError,"RESUME_NEXT_COUNT_INVALID"):
                self.audit(next_count=value)

    def test_06_invalid_scan_limit_fail_closed(self):
        for value in (0,251,-1,False):
            with self.assertRaisesRegex(ValueError,"RESUME_SCAN_LIMIT_INVALID"):
                self.audit(scan_limit=value)

    def test_07_bounded_scan_never_fetches_more_than_limit(self):
        report=self.audit(scan_limit=2)
        self.assertEqual(report["next_batch_count"],2)
        self.assertEqual(self.source_calls,["000006.SZ","000007.SZ"])
        self.assertFalse(report["next_batch_ready_for_separate_authorization"])

    def test_08_unexpected_extra_backup_stock_is_rejected_by_old_ledger(self):
        with patch.object(M.I,"inventory",return_value={
                self.recovered:self.stock_folder,
                "999999.SH":self.work/"999999_SH"}):
            with self.assertRaisesRegex(ValueError,
                    "RESUME_PREIMAGE_OUTSIDE_FROZEN_LEDGER"):
                self.audit()

    def test_09_orphan_candidate_cannot_be_silently_accepted(self):
        (self.work/"candidates"/(
          "000008_SZ-20261113-20261113-"+"f"*16+".jsonl")).write_text("orphan")
        with self.assertRaisesRegex(ValueError,
                                     "RESUME_CANDIDATE_WITHOUT_PREIMAGE"):
            self.audit()

    def test_10_unrecognized_candidate_filename_stops_plan(self):
        (self.work/"candidates"/"unknown-market-file.jsonl").write_text("orphan")
        with self.assertRaisesRegex(ValueError,
                                     "RESUME_CANDIDATE_NAME_UNEXPECTED"):
            self.audit()

    def test_11_next_dat_unreadable_is_isolated_without_source_retry(self):
        def blocked(datadir,code,reader):
            if code=="000006.SZ":
                raise ValueError("LEDGER_BATCH_UNEXPECTED_NATIVE_GRID")
            return self.fake_source(datadir,code,reader)
        with patch.object(M.B,"_source_full_or_suffix",side_effect=blocked):
            report=self.audit()
        self.assertEqual(report["isolated_for_manual_review_count"],1)
        self.assertEqual(report["isolated_for_manual_review"][0]["stock"],
                         "000006.SZ")
        self.assertEqual(report["next_batch_count"],3)
        self.assertFalse(report["next_batch_ready_for_separate_authorization"])

    def test_12_complete_without_original_private_backup_skipped_not_certified(self):
        def exact(datadir,code,reader):
            if code=="000006.SZ":
                return (self.dat/"fake.DAT",{"sha256":"c"*64},{"bars":241},True)
            return self.fake_source(datadir,code,reader)
        with patch.object(M.B,"_source_full_or_suffix",side_effect=exact):
            report=self.audit()
        self.assertEqual(report["already_exact_241_no_private_provenance_skipped"],1)
        self.assertEqual([x["stock"] for x in report["next_batch"]],
                         ["000007.SZ","000008.SZ","000009.SZ"])
        self.assertEqual(report["verified_recovered_count"],1)

    def test_13_immutable_checkpoint_sha_is_reproducible(self):
        report=self.audit()
        receipt=M.save_checkpoint(self.work,report)
        path=Path(receipt["checkpoint_file"])
        self.assertTrue(path.is_file())
        self.assertEqual(receipt["checkpoint_sha256"],
                         hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(json.loads(path.read_text()),report)

    def test_14_second_checkpoint_write_refuses_overwrite(self):
        report=self.audit()
        first=M.save_checkpoint(self.work,report)
        with self.assertRaisesRegex(ValueError,"RESUME_CHECKPOINT_ALREADY_EXISTS"):
            M.save_checkpoint(self.work,report)
        self.assertEqual(hashlib.sha256(
            Path(first["checkpoint_file"]).read_bytes()).hexdigest(),
            first["checkpoint_sha256"])

    def test_15_saved_checkpoint_reports_staleness_not_download_auth(self):
        report=self.audit()
        receipt=M.save_checkpoint(self.work,report)
        check=M.check_checkpoint(self.work,Path(receipt["checkpoint_file"]).name)
        self.assertEqual(check["status"],
                         "PRIVATE_CHECKPOINT_BYTES_VERIFIED_NOT_CURRENT_PLAN")
        self.assertTrue(check["original_DAT_plan_freshness_recheck_required"])
        self.assertFalse(check["QMT_history_download_called"])

    def test_16_saved_checkpoint_byte_tamper_detected(self):
        receipt=M.save_checkpoint(self.work,self.audit())
        path=Path(receipt["checkpoint_file"])
        path.write_bytes(path.read_bytes()+b"x")
        with self.assertRaisesRegex(ValueError,"RESUME_CHECKPOINT_SHA_DRIFT"):
            M.check_checkpoint(self.work,path.name)

    def test_17_standalone_checkpoint_path_traversal_rejected(self):
        with self.assertRaisesRegex(ValueError,"RESUME_CHECKPOINT_NAME_UNSAFE"):
            M.check_checkpoint(self.work,"../../manual-or-live-market.json")

    def test_18_checkpoint_symlink_rejected_if_supported(self):
        report=self.audit()
        with tempfile.TemporaryDirectory() as outside:
            link=self.work/"batch-plans"
            try:
                link.symlink_to(Path(outside),target_is_directory=True)
            except (OSError,NotImplementedError):
                self.skipTest("OS denies symlink creation")
            with self.assertRaises(ValueError):
                M.save_checkpoint(self.work,report)
            self.assertEqual(list(Path(outside).iterdir()),[])

    def test_19_report_not_explicitly_nonwriting_denied_for_save(self):
        report=self.audit()
        report["market_files_written"]=True
        with self.assertRaisesRegex(ValueError,"RESUME_CHECKPOINT_REPORT_INVALID"):
            M.save_checkpoint(self.work,report)

    def test_20_cli_vendor_exception_redacted(self):
        stream=StringIO()
        with patch.object(M,"audit",side_effect=RuntimeError(
                  "C:/User/Private/QMT/RAW_DAT.dat")):
            with redirect_stdout(stream):
                code=M.main(["--root",str(self.market),"--workspace",str(self.ws),
                             "--data-dir",str(self.dat),"--work",str(self.work)])
        self.assertEqual(code,3)
        self.assertNotIn("RAW_DAT",stream.getvalue())
        self.assertFalse(json.loads(stream.getvalue())["market_files_written"])


    def test_21_checkpoint_rejects_root_level_or_cross_project_private_path(self):
        result=self.audit()
        with tempfile.TemporaryDirectory() as folder:
            different=Path(folder)/"qmt_paid241_nov13_api_refetch"
            different.mkdir()
            with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_NOT_PROJECT_LOCAL"):
                M.save_checkpoint(different,result)
            self.assertFalse((different/"batch-plans").exists())

    def test_22_checkpoint_cannot_claim_qmt_download_or_market_replacement(self):
        record=self.audit()
        record["QMT_history_download_called"]=True
        with self.assertRaisesRegex(ValueError,
                                     "RESUME_CHECKPOINT_REPORT_INVALID"):
            M.save_checkpoint(self.work,record)
        self.assertFalse((self.work/"batch-plans").exists())


    def fresh(self, filename, **kwargs):
        return M.verify_checkpoint_fresh(
            self.market, self.ws, self.dat, self.work, filename,
            reader=self.reader, **kwargs)

    def saved(self, **kwargs):
        result=self.audit(**kwargs)
        return M.save_checkpoint(self.work,result)["checkpoint_file"]

    def test_23_fresh_reaudit_compares_complete_original_checkpoint_and_current(self):
        filename=Path(self.saved(scan_limit=50)).name
        result=self.fresh(filename,scan_limit=50)
        self.assertEqual(result["status"],
            "PRIVATE_CHECKPOINT_MATCHES_FRESH_READONLY_AUDIT")
        self.assertEqual(result["verified_recovered_count"],1)
        self.assertEqual([x["stock"] for x in result["next_batch"]],
                         ["000006.SZ","000007.SZ","000008.SZ"])
        self.assertTrue(result["source_DAT_sha_rechecked"])
        self.assertTrue(result["freshness_is_instantaneous_not_download_authorization"])
        self.assertFalse(result["QMT_history_download_called"])
        self.assertFalse(result["market_files_written"])

    def test_24_old_saved_checkpoint_stale_when_new_dat_sha_changes(self):
        filename=Path(self.saved()).name
        def changed(datadir,code,reader):
            _, fp, grid, exact=self.fake_source(datadir,code,reader)
            fp={"sha256":"d"*64}
            return self.dat/(code+".DAT"),fp,grid,exact
        with patch.object(M.B,"_source_full_or_suffix",side_effect=changed):
            with self.assertRaisesRegex(ValueError,
                "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN"):
                self.fresh(filename)

    def test_25_private_candidate_digest_drift_invalidates_snapshot(self):
        filename=Path(self.saved()).name
        with patch.object(M.I,"one_stock",return_value={
                "stock":self.recovered,"native_241_bars_verified":241,
                "private_241_candidate_sha256":"d"*64}):
            with self.assertRaisesRegex(ValueError,
                "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN"):
                self.fresh(filename)

    def test_26_private_backup_interruption_blocks_stale_plan_reuse(self):
        filename=Path(self.saved()).name
        with patch.object(M.I,"one_stock",side_effect=ValueError(
                "RECOVERY_INDEX_CANDIDATE_NOT_UNIQUE")):
            with self.assertRaisesRegex(ValueError,
                "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN"):
                self.fresh(filename)

    def test_27_ledger_sha_preflight_must_recheck_every_fresh_run(self):
        filename=Path(self.saved()).name
        with patch.object(M.B,"legacy_allowlist",side_effect=ValueError(
                "LEDGER_BATCH_ORIGINAL_MONTH_SHA_UNEXPECTED")):
            with self.assertRaisesRegex(ValueError,
                "LEDGER_BATCH_ORIGINAL_MONTH_SHA_UNEXPECTED"):
                self.fresh(filename)

    def test_28_mismatched_scan_limit_makes_checkpoint_plan_stale(self):
        filename=Path(self.saved(scan_limit=2)).name
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN"):
            self.fresh(filename,scan_limit=50)

    def test_29_even_matching_partial_checkpoint_cannot_be_ready(self):
        filename=Path(self.saved(scan_limit=2)).name
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_NEXT_BATCH_NOT_READY"):
            self.fresh(filename,scan_limit=2)

    def test_30_tampered_immutable_receipt_fails_before_fresh_qmt_probe(self):
        path=Path(self.saved())
        path.write_bytes(path.read_bytes()+b"x")
        self.source_calls.clear()
        with self.assertRaisesRegex(ValueError,"RESUME_CHECKPOINT_SHA_DRIFT"):
            self.fresh(path.name)
        self.assertEqual(self.source_calls,[])

    def test_31_fresh_check_default_never_modifies_private_files(self):
        filename=Path(self.saved()).name
        before={str(p.relative_to(self.work)):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.work.rglob("*") if p.is_file()}
        self.fresh(filename)
        after={str(p.relative_to(self.work)):hashlib.sha256(p.read_bytes()).hexdigest()
               for p in self.work.rglob("*") if p.is_file()}
        self.assertEqual(before,after)

    def test_32_cli_freshness_flag_routes_only_into_reverification(self):
        summary={"status":"PRIVATE_CHECKPOINT_MATCHES_FRESH_READONLY_AUDIT",
                 "QMT_history_download_called":False,
                 "market_files_written":False}
        out=StringIO()
        with patch.object(M,"verify_checkpoint_fresh",return_value=summary) as gate:
            with redirect_stdout(out):
                rc=M.main(["--root",str(self.market),
                   "--workspace",str(self.ws),
                   "--data-dir",str(self.dat),"--work",str(self.work),
                   "--scan-limit","50","--verify-checkpoint-fresh",
                   "nov13-resume-"+"a"*64+".json"])
        self.assertEqual(rc,0)
        self.assertEqual(gate.call_count,1)
        self.assertEqual(gate.call_args.kwargs["scan_limit"],50)
        self.assertIn("QMT_NOV13_FRESH_CHECKPOINT=",out.getvalue())
        self.assertNotIn("QMT_NOV13_CHECKPOINT_SAVED=",out.getvalue())

    def test_33_fresh_check_never_invokes_qmt_refetch_core(self):
        filename=Path(self.saved()).name
        with patch.object(M.F,"run",side_effect=AssertionError(
                "QMT refetch must never be reachable")) as downloader:
            self.fresh(filename)
        downloader.assert_not_called()


    def test_34_saved_checkpoint_reports_actual_evidence_rows_not_just_claim(self):
        filename=Path(self.saved()).name
        checked=M.check_checkpoint(self.work,filename)
        self.assertEqual(checked["verified_recovered_count"],1)
        self.assertEqual(checked["verified_recovered_detail_rows"],1)
        self.assertEqual(checked["verified_unique_stock_count"],1)
        self.assertEqual(checked["isolated_detail_rows"],0)
        self.assertEqual(checked["next_batch_detail_rows"],3)

    def test_35_cannot_save_checkpoint_claiming_15_with_13_rows(self):
        record=self.audit()
        record["verified_recovered_count"]=15
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            M.save_checkpoint(self.work,record)
        self.assertFalse((self.work/"batch-plans").exists())

    def test_36_cannot_save_checkpoint_with_underreported_recovered_rows(self):
        record=self.audit()
        record["verified_recovered_count"]=0
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            M.save_checkpoint(self.work,record)

    def test_37_saves_never_accept_duplicate_private_241_stock_ids(self):
        record=self.audit()
        record["verified_recovered"].append(dict(record["verified_recovered"][0]))
        record["verified_recovered_count"]=2
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            M.save_checkpoint(self.work,record)

    def test_38_next_batch_count_and_unique_stock_symbols_are_verified(self):
        report=self.audit()
        report["next_batch_count"]=2
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            M.save_checkpoint(self.work,report)
        report=self.audit()
        report["next_batch"][2]["stock"]=report["next_batch"][0]["stock"]
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            M.save_checkpoint(self.work,report)

    def test_39_sha_filename_recomputed_for_inconsistent_record_still_rejected(self):
        name=Path(self.saved())
        old=json.loads(name.read_text(encoding="utf-8"))
        old["verified_recovered_count"]=15
        body=(json.dumps(old,sort_keys=True,ensure_ascii=False,
                         separators=(",",":"))+"\n").encode("utf-8")
        altered_sha=hashlib.sha256(body).hexdigest()
        altered=name.with_name("nov13-resume-"+altered_sha+".json")
        altered.write_bytes(body)
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            M.check_checkpoint(self.work,altered.name)

    def test_40_fresh_checkpoint_gate_rejects_consistent_sha_but_false_count(self):
        name=Path(self.saved())
        record=json.loads(name.read_text(encoding="utf-8"))
        record["verified_recovered_count"]=15
        body=(json.dumps(record,sort_keys=True,ensure_ascii=False,
                         separators=(",",":"))+"\n").encode("utf-8")
        forged=name.with_name("nov13-resume-"+hashlib.sha256(body).hexdigest()+".json")
        forged.write_bytes(body)
        self.source_calls.clear()
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            self.fresh(forged.name)
        self.assertEqual(self.source_calls,[])

    def test_41_saved_checkpoint_cannot_invent_241_rows_in_evidence(self):
        record=self.audit()
        record["verified_recovered"][0]["native_241_bars_verified"]=169
        with self.assertRaisesRegex(ValueError,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH"):
            M.save_checkpoint(self.work,record)


if __name__=="__main__":
    unittest.main()
