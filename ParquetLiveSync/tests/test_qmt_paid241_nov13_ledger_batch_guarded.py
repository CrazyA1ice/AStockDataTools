"""Synthetic source-authenticated 2026-11-13 3-stock ledger pilot tests."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, call

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import qmt_paid241_nov13_ledger_batch_guarded as M


class LedgerBatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root = base / "old-root"
        self.ws = base / "old-workspace"
        self.dat = base / "terminal-dat"
        self.work = base / "private-evidence"
        self.dat.mkdir()
        self.root.mkdir()
        self.ws.mkdir()
        self.sdk = object()
        self.symbols = {"SZ" + str(i).zfill(6) for i in range(10, 5225)}
        self.codes = [str(i).zfill(6) + ".SZ" for i in range(10, 5225)]
        self.calls = []
        self.session = [
            patch.object(M.R, "_load_ledger", return_value=(
                {"sha256": M.MONTH_SHA}, {M.DAY: "a"*64},
                self.root / "month.parquet")),
            patch.object(M.R, "_stock_keys", return_value=(
                self.symbols, 5215 * 240)),
            patch.object(M.R, "verify_legacy_snapshot_unchanged",
                         return_value=True),
            patch.object(M, "_source_full_or_suffix",
                         side_effect=self.fake_grid),
        ]
        for obj in self.session:
            obj.start()
            self.addCleanup(obj.stop)

    def fake_grid(self, _root, code, _sdk):
        self.calls.append(code)
        grid = {
            "grid_status": "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED",
            "bars": 169, "first_minute_label": "10:42",
            "missing_official_grid_bars": 72,
            "observed_grid_is_strict_suffix": True,
        }
        return self.dat / (code + ".DAT"), {"sha256":"b"*64}, grid, False

    def demo(self, **kwargs):
        return M.run(self.root, self.ws, self.dat, self.work,
                     sdk=self.sdk, emit=lambda line: None, **kwargs)

    def test_01_ledger_exact_old_month_sha_accepts_5215(self):
        self.assertEqual(len(M.legacy_allowlist(self.root, self.ws)), 5215)

    def test_02_month_sha_mismatch_rejected(self):
        with patch.object(M.R, "_load_ledger", return_value=(
                {"sha256":"f"*64}, {M.DAY:"a"*64},
                self.root / "month.parquet")):
            with self.assertRaisesRegex(ValueError,
                                         "LEDGER_BATCH_ORIGINAL_MONTH_SHA_UNEXPECTED"):
                M.legacy_allowlist(self.root, self.ws)

    def test_03_changed_legacy_accepted_count_rejected(self):
        with patch.object(M.R, "_stock_keys", return_value=(
                set(list(self.symbols)[:10]), 2400)):
            with self.assertRaisesRegex(ValueError,
                                         "LEDGER_BATCH_ORIGINAL_5215_SET_CHANGED"):
                M.legacy_allowlist(self.root, self.ws)

    def test_04_default_dry_run_selects_only_next_three_in_ledger(self):
        report = self.demo()
        self.assertEqual(report["status"], "LEDGER_PINNED_SDK_PARTIAL_PLAN")
        self.assertEqual([x["stock"] for x in report["selected"]],
                         self.codes[:3])
        self.assertEqual(report["ledger_codes_checked_until_batch"], 3)
        self.assertFalse(report["QMT_download_called"])
        self.assertFalse(report["market_files_written"])
        self.assertFalse(self.work.exists())

    def test_05_excludes_already_recovered_nine_special_symbols(self):
        # 9 existing real stocks are removed irrespective of stock sort.
        with patch.object(M, "legacy_allowlist", return_value=tuple(
                sorted(["000001.SZ", "000972.SZ", "600000.SH"] + self.codes[:4]))):
            report = self.demo()
        self.assertEqual([x["stock"] for x in report["selected"]],
                         self.codes[:3])
        self.assertNotIn("600000.SH", self.calls)

    def test_06_resumed_run_skips_already_complete_physical_241(self):
        def sample(root, code, sdk):
            source, sha, grid, complete = self.fake_grid(root, code, sdk)
            return source, sha, grid, code == self.codes[0]
        with patch.object(M, "_source_full_or_suffix", side_effect=sample):
            report = self.demo()
        self.assertEqual(report["already_exact_241_skipped"], 1)
        self.assertEqual([x["stock"] for x in report["selected"]],
                         self.codes[1:4])

    def test_07_any_existing_backup_for_incomplete_stock_blocks_next_batch(self):
        pre = self.work / self.codes[0].replace(".", "_")
        pre.mkdir(parents=True)
        (pre / "preimage-anySHA.DAT").write_bytes(b"old protected evidence")
        with self.assertRaisesRegex(ValueError,
                "LEDGER_BATCH_INCOMPLETE_STOCK_HAS_PRIOR_BACKUP"):
            self.demo(download=False)
        self.assertEqual(len(self.calls), 1)

    def test_08_invalid_native_suffix_is_not_eligible(self):
        def bad(root, code, sdk):
            source, sha, grid, complete = self.fake_grid(root, code, sdk)
            raise ValueError("LEDGER_BATCH_UNEXPECTED_NATIVE_GRID")
        with patch.object(M, "_source_full_or_suffix", side_effect=bad):
            with self.assertRaisesRegex(ValueError,
                                         "LEDGER_BATCH_UNEXPECTED_NATIVE_GRID"):
                self.demo()

    def test_09_preflight_DAT_SHA_change_halts(self):
        with patch.object(M, "_source_full_or_suffix",
                          side_effect=ValueError(
                              "LEDGER_BATCH_DAT_CHANGED_DURING_PREFLIGHT")):
            with self.assertRaisesRegex(ValueError,
                           "LEDGER_BATCH_DAT_CHANGED_DURING_PREFLIGHT"):
                self.demo()

    def test_10_history_download_requires_second_authorization(self):
        with self.assertRaisesRegex(ValueError,
                         "LEDGER_BATCH_QMT_CACHE_MUTATION_NOT_AUTHORIZED"):
            self.demo(download=True)
        self.assertEqual(self.calls, [])

    def test_11_authorized_single_batch_calls_core_for_just_3_ledger_codes(self):
        wrapped = []
        def fake_call(*args, **kwargs):
            wrapped.append((args,kwargs))
            return {"codes_with_exact_241_post_refetch":3}
        with patch.object(M.F,"run",side_effect=fake_call):
            result = self.demo(download=True, allow_cache_mutation=True)
        self.assertEqual(result["codes_with_exact_241_post_refetch"],3)
        self.assertEqual(len(wrapped),1)
        args, kwargs=wrapped[0]
        self.assertEqual(args[2],tuple(self.codes[:3]))
        self.assertEqual(set(kwargs["allowlist"]),
                         set(self.codes[:3])|set(M.F.ALLOWED))
        self.assertTrue(kwargs["download"])
        self.assertTrue(kwargs["allow_cache_mutation"])
        self.assertEqual(kwargs["expected_source_shas"],
                         {code: "b"*64 for code in self.codes[:3]})
        self.assertFalse(result["legacy_month_replacement_authorized"])

    def test_12_api_return_2_of_3_is_hard_failure(self):
        with patch.object(M.F,"run",return_value={
                     "codes_with_exact_241_post_refetch":2}):
            with self.assertRaisesRegex(ValueError,
                                         "LEDGER_BATCH_ALL_STOCKS_NOT_RECOVERED"):
                self.demo(download=True, allow_cache_mutation=True)

    def test_13_authenticated_ledger_post_check_still_required_after_api(self):
        with patch.object(M.F,"run",return_value={
                     "codes_with_exact_241_post_refetch":3}), patch.object(
                         M.R,"verify_legacy_snapshot_unchanged",
                         side_effect=[True, True, ValueError("RECONCILE_LEGACY_MONTH_SHA_CHANGED")]):
            with self.assertRaisesRegex(ValueError,
                                         "RECONCILE_LEGACY_MONTH_SHA_CHANGED"):
                self.demo(download=True, allow_cache_mutation=True)

    def test_14_batch_size_four_never_permitted(self):
        with self.assertRaisesRegex(ValueError, "LEDGER_BATCH_LIMIT_INVALID"):
            self.demo(max_codes=4)
        self.assertEqual(self.calls, [])

    def test_15_batch_size_zero_never_permitted(self):
        with self.assertRaisesRegex(ValueError, "LEDGER_BATCH_LIMIT_INVALID"):
            self.demo(max_codes=0)

    def test_16_incomplete_legacy_membership_empty_abort(self):
        with patch.object(M, "legacy_allowlist", return_value=()):
            with self.assertRaisesRegex(ValueError,
                                         "LEDGER_BATCH_ELIGIBLE_STOCKS_INSUFFICIENT"):
                self.demo()

    def test_17_cli_never_prints_untrusted_vendor_paths(self):
        stream=StringIO()
        with patch.object(M, "run", side_effect=RuntimeError(
                "C:/Private/QMT/Vendor/999999.SH raw-price=123.456")):
            with redirect_stdout(stream):
                code=M.main(["--root","C:/private-market",
                         "--workspace","C:/private-work",
                         "--data-dir","C:/qmt-dat"])
        self.assertEqual(code,3)
        reported=json.loads(stream.getvalue())
        self.assertEqual(reported["failure_code"],
                         "LEDGER_BATCH_UNKNOWN_REVIEW_REQUIRED")
        self.assertNotIn("Private",stream.getvalue())
        self.assertFalse(reported["legacy_month_replacement_authorized"])

    def test_18_real_core_public_cli_remains_only_original_nine_symbols(self):
        # The batch coordinator is the sole route to a custom allowlist.
        with self.assertRaisesRegex(ValueError,
                                     "REFETCH_CODES_NOT_ALLOWLISTED"):
            M.F.validate(self.dat, self.work,
                         (self.codes[0],), False, False)

    def test_19_empty_allowlist_rejected_before_sdk(self):
        with self.assertRaisesRegex(ValueError, "REFETCH_ALLOWLIST_INVALID"):
            M.F.validate(self.dat,self.work,(self.codes[0],),False,False,
                         allowlist=(self.codes[0], self.codes[0]))

    def test_20_partial_after_successful_previous_batch_does_not_reset_evidence(self):
        # A failed previous downloader creates a preimage. Keeping it stops
        # replay, even if the current physical DAT remains incomplete.
        prior = self.work / self.codes[0].replace(".", "_")
        prior.mkdir(parents=True)
        (prior/"preimage-original.DAT").write_bytes(b"evidence remains")
        with patch.object(M.F, "run") as api:
            with self.assertRaisesRegex(ValueError,
                    "LEDGER_BATCH_INCOMPLETE_STOCK_HAS_PRIOR_BACKUP"):
                self.demo(download=True, allow_cache_mutation=True)
            api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
