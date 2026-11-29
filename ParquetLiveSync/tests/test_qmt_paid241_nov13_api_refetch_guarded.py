"""Synthetic QMT SDK history re-fetch: 241 candidates only after SHA proofs."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import qmt_paid241_nov13_api_refetch_guarded as M
import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N


def bars(*, count=241):
    clocks = sorted(A.P.GRID)
    return [{
        "time": int(datetime(2026,11,13,h,m,tzinfo=N.CN).timestamp()*1000),
        "open": 10., "high": 10.2, "low": 9.8, "close": 10.,
        "volume": 2., "amount": 200.,
    } for h,m in clocks[-count:]]


class Frame:
    def __init__(self, data):
        self.data = data
        self.columns = ("time", *N.FIELDS)

    def iterrows(self):
        for i, row in enumerate(self.data):
            yield i, row.copy()


class FakeSDK:
    def __init__(self, test, *, after_local=241, api_after=241,
                 change_source=True, before_local=169, api_price_shift=0.):
        self.test = test
        self.after_local = after_local
        self.api_after = api_after
        self.change_source = change_source
        self.before_local = before_local
        self.api_price_shift = api_price_shift
        self.current_local_by_code = {}
        self.download_calls = []
        self.local_calls = []
        self.api_calls = []

    def download_history_data(self, code, *, period, start_time, end_time,
                              incrementally):
        self.test.assertEqual((period, start_time,end_time,incrementally),
                              ("1m","20261113","20261113",False))
        self.download_calls.append(code)
        if self.change_source:
            self.test.dat_file(code).write_bytes(b"new QMT-owned physical cache bytes")
        if self.after_local is not None:
            self.current_local_by_code[code] = self.after_local

    def get_local_data(self, **kwargs):
        self.local_calls.append(kwargs)
        self.test.assertFalse(kwargs["fill_data"])
        self.test.assertEqual(kwargs["period"],"1m")
        self.test.assertEqual(kwargs["data_dir"],str(self.test.dat))
        code = kwargs["stock_list"][0]
        return {code:Frame(bars(count=self.current_local_by_code.get(
            code, self.before_local)))}

    def get_market_data_ex(self, **kwargs):
        self.api_calls.append(kwargs)
        self.test.assertEqual(kwargs["period"],"1m")
        self.test.assertFalse(kwargs["fill_data"])
        code = kwargs["stock_list"][0]
        frame_rows=bars(count=self.api_after)
        if self.api_price_shift:
            for row in frame_rows:
                row["open"] += self.api_price_shift
                row["high"] += self.api_price_shift
                row["low"] += self.api_price_shift
                row["close"] += self.api_price_shift
        return {code:Frame(frame_rows)}


class QMTNov13RefetchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.dat = self.parent / "datadir"
        self.work = self.parent / "private-recovery"
        self.original = b"original native dat source only"
        for code in (*A.ANCHORS, *M.SPECIAL):
            p = self.dat_file(code)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(self.original)

    def dat_file(self, code):
        number, market = code.split(".")
        return self.dat / market / "60" / (number + ".DAT")

    def run_checked(self, *, download=False, allow_cache_mutation=False,
               sdk=None, codes=(A.ANCHORS[0],), expected_source_shas=None):
        output = []
        result = M.run(self.dat, self.work, tuple(codes),
                       download=download,
                       allow_cache_mutation=allow_cache_mutation,
                       xtdata=sdk, emit=output.append,
                       expected_source_shas=expected_source_shas)
        self.assertTrue(output[-1].startswith("QMT_NOV13_API_REFETCH_SUMMARY="))
        self.assertEqual(json.loads(output[-1].split("=",1)[1]),result)
        self.assertFalse(result["legacy_month_replacement_authorized"])
        self.assertFalse(result["market_files_written"])
        return result

    def test_01_default_preflight_never_imports_or_calls_sdk(self):
        report = self.run_checked()
        self.assertEqual(report["status"],"REFETCH_PREFLIGHT_ONLY")
        self.assertFalse(report["QMT_download_called"])
        self.assertEqual(self.dat_file(A.ANCHORS[0]).read_bytes(),self.original)
        self.assertFalse(self.work.exists())

    def test_02_cache_mutation_permission_required_for_api_download(self):
        sdk=FakeSDK(self)
        with self.assertRaisesRegex(ValueError,"REFETCH_CACHE_MUTATION_NOT_AUTHORIZED"):
            self.run_checked(download=True,sdk=sdk)
        self.assertEqual(sdk.download_calls,[])
        self.assertFalse(self.work.exists())

    def test_03_exact_241_from_api_and_changed_DAT_yields_private_candidate(self):
        sdk=FakeSDK(self)
        report=self.run_checked(download=True,allow_cache_mutation=True,sdk=sdk)
        self.assertEqual(sdk.download_calls,[A.ANCHORS[0]])
        self.assertEqual(len(sdk.local_calls),2)
        self.assertEqual(len(sdk.api_calls),1)
        self.assertEqual(report["codes_with_exact_241_post_refetch"],1)
        self.assertTrue(report["QMT_download_called"])
        self.assertTrue(report["qmt_cache_may_be_modified"])
        item=report["results"][0]
        self.assertEqual(item["before_explicit_dat_grid_status"],
                         "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED")
        self.assertEqual(item["post_download_explicit_dat_bars"],241)
        self.assertEqual(item["api_bars"],241)
        self.assertIsNotNone(item["candidate_private_sha256"])
        self.assertTrue(item["two_qmt_api_paths_all_241_values_consistent"])
        self.assertTrue(item["qmt_dat_changed_by_api"])
        self.assertNotEqual(item["before_dat_sha256"],item["after_dat_sha256"])
        candidate=list((self.work/"candidates").glob("*.jsonl"))
        self.assertEqual(len(candidate),1)
        self.assertEqual(len(candidate[0].read_text().splitlines()),241)
        backups=list(self.work.glob("600000_SH/*.DAT"))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),self.original)

    def test_04_api_remains_truncated_has_no_candidate(self):
        sdk=FakeSDK(self,after_local=169,api_after=169)
        report=self.run_checked(download=True,allow_cache_mutation=True,sdk=sdk)
        self.assertEqual(report["codes_with_exact_241_post_refetch"],0)
        self.assertIsNone(report["results"][0]["candidate_private_sha256"])
        self.assertFalse((self.work/"candidates").exists())

    def test_05_api_full_but_explicit_dat_still_169_not_accepted(self):
        sdk=FakeSDK(self,after_local=169,api_after=241)
        report=self.run_checked(download=True,allow_cache_mutation=True,sdk=sdk)
        self.assertEqual(report["codes_with_exact_241_post_refetch"],0)
        self.assertEqual(report["results"][0]["api_bars"],241)
        self.assertEqual(report["results"][0]["post_download_explicit_dat_bars"],169)

    def test_06_unchanged_dat_but_grid_claims_full_hard_fails(self):
        sdk=FakeSDK(self,change_source=False,api_after=241,after_local=241)
        with self.assertRaisesRegex(ValueError,"REFETCH_GRID_CHANGED_WITHOUT_DAT_PROVENANCE"):
            self.run_checked(download=True,allow_cache_mutation=True,sdk=sdk)
        self.assertEqual(sdk.download_calls,[A.ANCHORS[0]])
        self.assertFalse((self.work/"candidates").exists())

    def test_07_existing_backup_blocks_repeat_download(self):
        first=FakeSDK(self)
        self.run_checked(download=True,allow_cache_mutation=True,sdk=first)
        second=FakeSDK(self)
        with self.assertRaisesRegex(ValueError,"REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED"):
            self.run_checked(download=True,allow_cache_mutation=True,sdk=second)
        self.assertEqual(second.download_calls,[])

    def test_08_unallowlisted_code_blocked_before_any_file_operation(self):
        with self.assertRaisesRegex(ValueError,"REFETCH_CODES_NOT_ALLOWLISTED"):
            self.run_checked(codes=("000001.SH",))
        self.assertFalse(self.work.exists())

    def test_09_workspace_must_not_be_below_source_DAT(self):
        with self.assertRaisesRegex(ValueError,"REFETCH_WORKSPACE_INSIDE_DATADIR"):
            M.run(self.dat,self.dat/"work",(A.ANCHORS[0],))
        
    def test_10_missing_dat_source_refused(self):
        self.dat_file(A.ANCHORS[0]).unlink()
        with self.assertRaisesRegex(ValueError,"REFETCH_SOURCE_DAT_MISSING_OR_AMBIGUOUS"):
            self.run_checked()

    def test_11_user_requested_three_anchor_bound(self):
        sdk=FakeSDK(self)
        report=self.run_checked(download=True,allow_cache_mutation=True,
                           sdk=sdk,codes=A.ANCHORS)
        self.assertEqual(report["completed_codes"],3)
        self.assertEqual(len(sdk.download_calls),3)
        self.assertEqual(len(list(self.work.glob("*/preimage-*.DAT"))),3)

    def test_12_four_codes_not_admitted_into_one_api_download_batch(self):
        with self.assertRaisesRegex(ValueError,"REFETCH_CODES_NOT_ALLOWLISTED"):
            M.run(self.dat,self.work,
                  tuple(A.ANCHORS)+(M.SPECIAL[0],))

    def test_13_if_preexisting_grid_241_skip_download(self):
        sdk=FakeSDK(self,before_local=241)
        report=self.run_checked(download=True,allow_cache_mutation=True,sdk=sdk)
        self.assertEqual(sdk.download_calls,[])
        self.assertFalse(report["QMT_download_called"])
        self.assertEqual(report["codes_with_exact_241_post_refetch"],0)
        self.assertEqual(report["results"][0]["status"],
                         "ALREADY_LOCAL_EXACT_241_NO_DOWNLOAD")
        self.assertEqual(self.dat_file(A.ANCHORS[0]).read_bytes(),self.original)

    def test_14_sdk_download_error_preserves_verified_preimage(self):
        sdk=FakeSDK(self)
        def broken(*args,**kwargs):
            raise RuntimeError("vendor unavailable, no synthetic recovery")
        sdk.download_history_data=broken
        with self.assertRaisesRegex(RuntimeError,"vendor unavailable"):
            self.run_checked(download=True,allow_cache_mutation=True,sdk=sdk)
        backups=list(self.work.glob("600000_SH/*.DAT"))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),self.original)

    def test_15_cli_unknown_error_redacts_local_paths_and_prices(self):
        from io import StringIO
        from contextlib import redirect_stdout
        out=StringIO()
        with patch.object(M,"run",side_effect=RuntimeError(
                "C:/secrets/qmt/unknown/source price 10.34")):
            with redirect_stdout(out):
                rc=M.main(["--data-dir","C:/secrets/qmt",
                           "--codes","600000.SH","--download",
                           "--allow-qmt-cache-mutation"])
        self.assertEqual(rc,3)
        payload=json.loads(out.getvalue())
        self.assertEqual(payload["failure_code"],
                         "REFETCH_UNKNOWN_ERROR_REVIEW_REQUIRED")
        self.assertNotIn("C:/secrets/qmt",out.getvalue())
        self.assertTrue(payload["QMT_cache_may_have_been_modified"])
        self.assertFalse(payload["legacy_month_replacement_authorized"])


    def test_16_api_and_explicit_dat_both_241_but_values_disagree_quarantined(self):
        sdk=FakeSDK(self,api_price_shift=1.)
        report=self.run_checked(download=True,allow_cache_mutation=True,sdk=sdk)
        self.assertEqual(report["results"][0]["api_bars"],241)
        self.assertEqual(report["results"][0]["post_download_explicit_dat_bars"],241)
        self.assertFalse(report["results"][0][
            "two_qmt_api_paths_all_241_values_consistent"])
        self.assertIsNone(report["results"][0]["candidate_private_sha256"])
        self.assertEqual(report["codes_with_exact_241_post_refetch"],0)
        self.assertFalse((self.work/"candidates").exists())


    def test_17_any_prior_stock_preimage_blocks_changed_sha_retry(self):
        # A previous QMT download may have changed the DAT. Refuse any
        # stock-folder preimage even if its filename has a DIFFERENT SHA.
        stock = A.ANCHORS[0]
        folder = self.work / "600000_SH"
        folder.mkdir(parents=True)
        (folder / ("preimage-" + "0"*64 + ".DAT")).write_bytes(b"old snapshot")
        sdk = FakeSDK(self)
        with self.assertRaisesRegex(ValueError,
                                     "REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED"):
            self.run_checked(download=True, allow_cache_mutation=True, sdk=sdk)
        self.assertEqual(sdk.download_calls, [])
        self.assertEqual(self.dat_file(stock).read_bytes(), self.original)

    def test_18_prior_partial_backup_artifact_fail_closed_before_download(self):
        # Interrupted backup copy is not a fresh run; never clobber.
        folder = self.work / "600000_SH"
        folder.mkdir(parents=True)
        (folder / "preimage-incomplete.DAT.part").write_bytes(b"partial")
        sdk = FakeSDK(self)
        with self.assertRaisesRegex(ValueError,
                                     "REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED"):
            self.run_checked(download=True, allow_cache_mutation=True, sdk=sdk)
        self.assertEqual(sdk.download_calls, [])
        self.assertFalse((self.work / "candidates").exists())


    def test_19_six_verified_special_prefix_stockdays_two_disjoint_batches(self):
        # Nov13 source-specific special suffixes can be downloaded in two
        # batches of 3 without crossing DAT backups or rewriting anchors.
        sdk = FakeSDK(self)
        first = self.run_checked(
            download=True, allow_cache_mutation=True, sdk=sdk,
            codes=tuple(M.SPECIAL[:3]))
        second = self.run_checked(
            download=True, allow_cache_mutation=True, sdk=sdk,
            codes=tuple(M.SPECIAL[3:]))
        self.assertEqual(first["codes_with_exact_241_post_refetch"], 3)
        self.assertEqual(second["codes_with_exact_241_post_refetch"], 3)
        self.assertEqual(sdk.download_calls, list(M.SPECIAL))
        self.assertEqual(len(list(self.work.glob("*/preimage-*.DAT"))), 6)
        self.assertEqual(len(list((self.work/"candidates").glob("*.jsonl"))), 6)
        self.assertTrue(all(
            self.dat_file(c).read_bytes() == self.original for c in A.ANCHORS))

    def test_20_repeat_six_special_batch_stops_before_any_sdk_download(self):
        sdk=FakeSDK(self)
        self.run_checked(download=True, allow_cache_mutation=True, sdk=sdk,
                         codes=tuple(M.SPECIAL[:3]))
        again=FakeSDK(self)
        with self.assertRaisesRegex(
                ValueError,"REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED"):
            self.run_checked(download=True, allow_cache_mutation=True,
                             sdk=again,codes=tuple(M.SPECIAL[:3]))
        self.assertEqual(again.download_calls, [])


    def test_21_source_sha_changed_after_ledger_plan_blocks_all_download(self):
        code=A.ANCHORS[0]
        sdk=FakeSDK(self)
        with self.assertRaisesRegex(ValueError,
                                     "REFETCH_DAT_CHANGED_SINCE_LEDGER_PLAN"):
            M.run(self.dat,self.work,(code,),
                  download=True,allow_cache_mutation=True,
                  expected_source_shas={code:"f"*64},xtdata=sdk)
        self.assertEqual(sdk.download_calls,[])
        self.assertFalse(self.work.exists())

    def test_22_pinned_source_SHA_passes_to_original_core_backup(self):
        code=A.ANCHORS[0]
        before=N.fingerprint(self.dat_file(code))["sha256"]
        sdk=FakeSDK(self)
        result=self.run_checked(download=True,allow_cache_mutation=True,
                                sdk=sdk,codes=(code,),
                                expected_source_shas={code:before})
        self.assertEqual(result["codes_with_exact_241_post_refetch"],1)
        self.assertEqual(sdk.download_calls,[code])


if __name__=="__main__":
    unittest.main()
