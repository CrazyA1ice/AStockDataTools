"""Synthetic-only checkpoint-to-three-stock guarded QMT cache pilot tests."""
from __future__ import annotations

from contextlib import redirect_stdout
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

import qmt_paid241_nov13_checkpoint_batch_guarded as M


class BoundBatchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.root=base/"ledger-old-root"
        self.ws=base/"old-ledger-work"
        self.dat=base/"qmt-dat"
        self.work=base/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_paid241_nov13_api_refetch"
        self.codes=["000008.SZ","000009.SZ","000010.SZ"]
        self.sha=["a"*64,"b"*64,"c"*64]
        self.expected=[{"stock":c,"source_sha256":s}
                       for c,s in zip(self.codes,self.sha)]
        self.reader=object()
        self.receipt="nov13-resume-"+"d"*64+".json"
        self.fresh={
            "status":"PRIVATE_CHECKPOINT_MATCHES_FRESH_READONLY_AUDIT",
            "checkpoint_sha256":"d"*64,
            "verified_recovered_count":12,
            "isolated_for_manual_review_count":0,
            "freshness_is_instantaneous_not_download_authorization":True,
            "next_batch":[{**row,
                 "exact_169_suffix_verified":True,"missing_0930_to_1041":72}
                 for row in self.expected],
        }
        self.plan={"selected":[{**row,
                    "observed_169_suffix":True,"missing_official_bars":72}
                    for row in self.expected]}
        self.completed={"stocks":self.codes[:],
                        "codes_with_exact_241_post_refetch":3}
        self.after={"isolated_for_manual_review_count":0,
                    "verified_recovered_count":15,
                    "verified_recovered":[{"stock":s}
                       for s in self.codes+
                       ["000001.SZ","000002.SZ","000006.SZ","000007.SZ",
                       "000972.SZ","002623.SZ","300237.SZ","600000.SH",
                       "601326.SH","688001.SH","688053.SH","688827.SH"]]}
        self.mocks=[
            patch.object(M.C,"verify_checkpoint_fresh",return_value=self.fresh),
            patch.object(M.B,"plan",return_value=self.plan),
            patch.object(M.B,"run",return_value=self.completed),
            patch.object(M.C,"audit",return_value=self.after),
        ]
        self.spies=[p.start() for p in self.mocks]
        for p in self.mocks:self.addCleanup(p.stop)

    def go(self,**kwargs):
        return M.run(self.root,self.ws,self.dat,self.work,self.receipt,
                     reader=self.reader,emit=lambda _:None,**kwargs)

    def test_01_dry_run_rechecks_checkpoint_and_ledger_without_download(self):
        result=self.go()
        self.assertEqual(result["selected"],self.expected)
        self.assertEqual(result["selected_count"],3)
        self.assertEqual(result["verified_recovered_before"],12)
        self.assertFalse(result["QMT_history_download_called"])
        self.assertFalse(result["market_files_written"])
        self.spies[2].assert_not_called()
        self.spies[3].assert_not_called()

    def test_02_full_same_sha_reverification_receives_private_arguments(self):
        self.go(scan_limit=50)
        args,kwargs=self.spies[0].call_args
        self.assertEqual(args,(self.root,self.ws,self.dat,self.work,self.receipt))
        self.assertIs(kwargs["reader"],self.reader)
        self.assertEqual(kwargs["next_count"],3)
        self.assertEqual(kwargs["scan_limit"],50)
        self.assertEqual(self.spies[1].call_args.kwargs["max_codes"],3)

    def test_03_history_download_needs_double_opt_in(self):
        with self.assertRaisesRegex(ValueError,
                    "BOUND_BATCH_QMT_CACHE_MUTATION_NOT_AUTHORIZED"):
            self.go(download=True)
        self.spies[0].assert_not_called()
        self.spies[2].assert_not_called()

    def test_04_invalid_scan_bound_denies_all(self):
        for n in (0,-1,251,True):
            with self.assertRaisesRegex(ValueError,"BOUND_BATCH_SCAN_LIMIT_INVALID"):
                self.go(scan_limit=n)
        self.spies[0].assert_not_called()

    def test_05_stale_checkpoint_never_reaches_downloader(self):
        self.spies[0].side_effect=ValueError(
            "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN")
        with self.assertRaisesRegex(ValueError,
                   "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN"):
            self.go(download=True,allow_cache_mutation=True)
        self.spies[1].assert_not_called()
        self.spies[2].assert_not_called()

    def test_06_ready_but_not_freshly_reverified_not_accepted(self):
        self.fresh["freshness_is_instantaneous_not_download_authorization"]=False
        with self.assertRaisesRegex(ValueError,
                   "BOUND_BATCH_CHECKPOINT_NOT_FRESHLY_VERIFIED"):
            self.go(download=True,allow_cache_mutation=True)
        self.spies[2].assert_not_called()

    def test_07_changed_source_sha_in_second_preflight_blocks_cache_write(self):
        self.plan["selected"][1]["source_sha256"]="e"*64
        with self.assertRaisesRegex(ValueError,
                   "BOUND_BATCH_FRESH_LEDGER_PLAN_CHANGED"):
            self.go(download=True,allow_cache_mutation=True)
        self.spies[2].assert_not_called()

    def test_08_changed_selected_order_blocks_cache_write(self):
        self.plan["selected"]=self.plan["selected"][::-1]
        with self.assertRaisesRegex(ValueError,
                   "BOUND_BATCH_FRESH_LEDGER_PLAN_CHANGED"):
            self.go(download=True,allow_cache_mutation=True)
        self.spies[2].assert_not_called()

    def test_09_duplicate_checkpoint_stock_is_rejected(self):
        self.fresh["next_batch"][2]["stock"]=self.codes[0]
        with self.assertRaisesRegex(ValueError,"BOUND_BATCH_EXPECTED_THREE_INVALID"):
            self.go(download=True,allow_cache_mutation=True)
        self.spies[2].assert_not_called()

    def test_10_success_downloads_exact_three_once_then_reaudits_15(self):
        completed=self.go(download=True,allow_cache_mutation=True)
        self.assertEqual(completed["status"],
                         "BOUND_THREE_PRIVATE_API_RECOVERY_VERIFIED")
        self.assertTrue(completed["QMT_history_download_called"])
        self.assertTrue(completed["QMT_cache_modified_by_this_process"])
        self.assertEqual(completed["verified_recovered_after"],15)
        self.assertTrue(completed["old_checkpoint_now_stale"])
        self.assertTrue(completed["needs_new_independent_private_checkpoint"])
        self.spies[2].assert_called_once()
        kw=self.spies[2].call_args.kwargs
        self.assertTrue(kw["download"])
        self.assertTrue(kw["allow_cache_mutation"])
        self.assertEqual(kw["max_codes"],3)
        self.spies[3].assert_called_once()

    def test_11_actual_api_returning_only_two_rejects_complete_status(self):
        self.completed["codes_with_exact_241_post_refetch"]=2
        with self.assertRaisesRegex(ValueError,"BOUND_BATCH_API_RESULT_NOT_PINNED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_12_actual_api_returning_different_symbols_rejects(self):
        self.completed["stocks"]=["000888.SZ","000009.SZ","000010.SZ"]
        with self.assertRaisesRegex(ValueError,"BOUND_BATCH_API_RESULT_NOT_PINNED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_13_post_cache_audit_fails_when_original_241_not_verifiable(self):
        self.after["verified_recovered_count"]=14
        with self.assertRaisesRegex(ValueError,
               "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_14_post_cache_audit_isolation_failure_does_not_say_success(self):
        self.after["isolated_for_manual_review_count"]=1
        with self.assertRaisesRegex(ValueError,
               "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_15_post_cache_audit_missing_one_of_three_rejects(self):
        self.after["verified_recovered"]=[{"stock":"000001.SZ"}]*15
        with self.assertRaisesRegex(ValueError,
               "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_19_post_count_overstates_evidence_rows_rejected(self):
        self.after["verified_recovered_count"]=16
        with self.assertRaisesRegex(ValueError,
               "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_20_extra_duplicate_evidence_row_rejected_even_with_15_unique(self):
        self.after["verified_recovered"].append({"stock":"000008.SZ"})
        with self.assertRaisesRegex(ValueError,
               "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_21_post_count_boolean_not_an_accepted_integer(self):
        self.after["verified_recovered_count"]=True
        with self.assertRaisesRegex(ValueError,
               "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED"):
            self.go(download=True,allow_cache_mutation=True)

    def test_16_api_exception_is_not_swallowed_by_checkpoint_gate(self):
        self.spies[2].side_effect=ValueError("REFETCH_API_PARTIAL_REVIEW")
        with self.assertRaisesRegex(ValueError,"REFETCH_API_PARTIAL_REVIEW"):
            self.go(download=True,allow_cache_mutation=True)
        self.spies[3].assert_not_called()

    def test_17_cli_redacts_nonpublic_dat_paths_and_warns_mutation_risk(self):
        out=StringIO()
        with patch.object(M,"run",side_effect=RuntimeError(
                "C:/Users/Private/raw_QMT_prices.dat 135.7")):
            with redirect_stdout(out):
                rc=M.main(["--root",str(self.root),"--workspace",str(self.ws),
                           "--data-dir",str(self.dat),"--work",str(self.work),
                           "--checkpoint-name",self.receipt,
                           "--download","--allow-qmt-cache-mutation"])
        self.assertEqual(rc,3)
        row=json.loads(out.getvalue())
        self.assertNotIn("Private",out.getvalue())
        self.assertTrue(row["QMT_cache_may_have_been_modified"])
        self.assertFalse(row["market_files_written"])

    def test_18_default_cli_dry_run_never_reaches_cache_writer(self):
        # Mock the optional xtquant import: synthetic tests must not connect
        # to the owner's live QMT terminal even if the SDK is installed.
        from types import ModuleType
        fake=ModuleType("xtquant")
        fake.xtdata=self.reader
        out=StringIO()
        with patch.dict(sys.modules,{"xtquant":fake}):
            with redirect_stdout(out):
                rc=M.main(["--root",str(self.root),"--workspace",str(self.ws),
                           "--data-dir",str(self.dat),"--work",str(self.work),
                           "--checkpoint-name",self.receipt])
        self.assertEqual(rc,0)
        self.assertIn("QMT_NOV13_BOUND_BATCH_PLAN=",out.getvalue())
        self.spies[2].assert_not_called()


if __name__ == "__main__":
    unittest.main()
