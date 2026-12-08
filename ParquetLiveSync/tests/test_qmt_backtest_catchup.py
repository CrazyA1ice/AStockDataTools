#!/usr/bin/env python3
"""Offline tests for deterministic current-sector catch-up planner and owner."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qmt_backtest_catchup as C
import qmt_backtest_bulk_private as B


COVERAGE_STUB = {
    "calendar_proven": True,
    "expected_stockdays_if_continuously_listed": 2,
    "native_1m_complete_stockdays": 2,
    "qmt_1d_observed_stockdays": 1,
    "calibrated_overlay_1min_stockdays": 2,
    "qmt_1d_gap_stockdays": 1,
    "native_1m_gap_stockdays": 0,
    "gap_examples": [{"stock": "600000.SH", "period": "qmt_1d",
                      "dates": ["2026-11-13"]}],
}


class SDK:
    def __init__(self, stocks):
        self.stocks = stocks
        self.calls = 0

    def get_stock_list_in_sector(self, name):
        self.calls += 1
        if name != "沪深A股":
            raise AssertionError("WRONG_QMT_SECTOR")
        return self.stocks


class CatchupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = (Path(self.tmp.name) / "AStockDataTools"
                     / "ParquetLiveSync" / "work" / "qmt_backtest_bulk")
        self.start = date(2026, 10, 14)
        self.end = date(2026, 11, 27)
        self.root = Path(self.tmp.name) / "stock"

    def tearDown(self):
        self.tmp.cleanup()

    def _save_attempt(self, codes=None):
        codes = list(codes or ["600000.SH"])
        path = B.batch_attempt_path(self.work, self.start, self.end, codes)
        path.parent.mkdir(parents=True, exist_ok=True)
        B._write_once(path, B.canonical({
            "format": B.FORMAT,
            "status": "QMT_DOWNLOAD_ATTEMPT_NOT_SUCCESS_RECEIPT",
            "window": [str(self.start), str(self.end)],
            "stocks": codes, "periods": ["1m", "1d"],
            "cache_mutation_authorized": True, "no_automatic_retry": True,
            "market_files_written": False,
        }))
        return path


    def test_01_universe_normalizes_and_excludes_unproven_bj(self):
        sdk = SDK(["sh600000", "000001.SZ", "000001.SZ", "920021.BJ", "garbage"])
        self.assertEqual(C.current_universe(sdk, minimum=1),
                         ["000001.SZ", "600000.SH"])

    def test_02_empty_sector_never_assumes_holiday_or_no_stocks(self):
        with self.assertRaisesRegex(ValueError, "CATCHUP_QMT_SECTOR_EMPTY_OR_STALE"):
            C.current_universe(SDK([]), minimum=1)

    def test_03_minimum_universe_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "CATCHUP_QMT_SECTOR_EMPTY_OR_STALE"):
            C.current_universe(SDK(["000001.SZ"]), minimum=4000)

    def test_04_plan_exact_20_20_1_and_sha_stable(self):
        codes = [f"{i:06d}.SZ" for i in range(41)]
        first, sha = C.make_plan(self.start, self.end, SDK(codes), minimum=1)
        again, sha2 = C.make_plan(self.start, self.end, SDK(list(reversed(codes))),
                                  minimum=1)
        self.assertEqual(len(first["batches"]), 3)
        self.assertEqual([len(x) for x in first["batches"]], [20, 20, 1])
        self.assertEqual(first, again)
        self.assertEqual(sha, sha2)

    def test_05_plan_does_not_mutate_cache_or_disk(self):
        report = C.run(self.root, self.work, self.start, self.end,
                       action="plan", reader=SDK(["600000.SH"]), minimum=1,
                       emit=lambda _: None)
        self.assertEqual(report["stocks"], 1)
        self.assertFalse(report["qmt_history_download_called"])
        self.assertFalse(self.work.exists())

    def test_06_run_requires_both_download_flags(self):
        with self.assertRaisesRegex(ValueError, "CATCHUP_RUN_DOWNLOAD_NOT_AUTHORIZED"):
            C.run(self.root, self.work, self.start, self.end,
                  action="run", reader=SDK(["600000.SH"]), minimum=1,
                  emit=lambda _: None)

    def test_07_recover_does_not_allow_mutating_flags(self):
        with self.assertRaisesRegex(ValueError, "CATCHUP_DOWNLOAD_EXPLICIT_TWO_FLAGS"):
            C.run(self.root, self.work, self.start, self.end,
                  action="recover", download=True,
                  allow_cache_mutation=True, reader=SDK(["600000.SH"]),
                  minimum=1, emit=lambda _: None)

    def test_08_existing_plan_changed_fails_closed(self):
        first, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                  minimum=1)
        C._save_plan(self.work, first, sha)
        revised, revision_sha = C.make_plan(
            self.start, self.end, SDK(["600000.SH", "000001.SZ"]), minimum=1)
        with self.assertRaisesRegex(ValueError, "CATCHUP_PINNED_UNIVERSE_CHANGED_NO_OVERWRITE"):
            C._save_plan(self.work, revised, revision_sha)

    def test_09_recover_invokes_cache_only_then_skips_committed(self):
        seen = []
        def stage(root, work, start, end, codes, **opts):
            seen.append(opts)
            return {"accepted_shards": 1, "empty_shards": 0,
                    "review_shards": 0}
        def overlay(root, work, start, end, codes, **opts):
            return {"results": [{"stock": codes[0],
                                 "status": "CALIBRATED_PRIVATE_SHARD"}]}
        sdk = SDK(["600000.SH"])
        self._save_attempt()
        with patch.object(C.O, "load_cal", return_value=({}, "fake-cal")), \
             patch.object(C.B, "run", side_effect=stage), \
             patch.object(C.O, "build", side_effect=overlay), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            first = C.run(self.root, self.work, self.start, self.end,
                          action="recover", reader=sdk, minimum=1,
                          emit=lambda _: None)
            second = C.run(self.root, self.work, self.start, self.end,
                           action="recover", reader=sdk, minimum=1,
                           emit=lambda _: None)
        self.assertEqual(first["completed_batch_indices"], [0])
        self.assertEqual(second["already_committed_batches_skipped"], 1)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["action"], "stage-cache")
        self.assertFalse(seen[0]["download"])

    def test_10_explicit_run_invokes_batch_stage(self):
        seen = []
        def stage(root, work, start, end, codes, **opts):
            seen.append(opts)
            return {"accepted_shards": 1, "empty_shards": 0,
                    "review_shards": 0}
        with patch.object(C.O, "load_cal", return_value=({}, "fake-cal")), \
             patch.object(C.B, "run", side_effect=stage), \
             patch.object(C.O, "build",
                          return_value={"results": [{"stock": "600000.SH",
                                                    "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            result = C.run(self.root, self.work, self.start, self.end,
                           action="run", download=True,
                           allow_cache_mutation=True,
                           reader=SDK(["600000.SH"]), minimum=1,
                           emit=lambda _: None)
        self.assertEqual(result["completed_batch_indices"], [0])
        self.assertEqual(seen[0]["action"], "stage")
        self.assertTrue(seen[0]["download"])
        self.assertTrue(seen[0]["allow_cache_mutation"])
        file = next((self.work / "coverage").glob("batch-*.json"))
        receipt = C.O._load(file)
        self.assertEqual(receipt["stockday_coverage"]["qmt_1d_gap_stockdays"], 1)
        self.assertEqual(receipt["stockday_coverage"]["native_1m_complete"], 2)

    def test_11_out_of_range_batch_fails_before_qmt_download(self):
        with patch.object(C.O, "load_cal", return_value=({}, "fake-cal")):
            with self.assertRaisesRegex(ValueError, "CATCHUP_BATCH_INDEX_TOO_LARGE"):
                C.run(self.root, self.work, self.start, self.end,
                      action="recover", start_batch=3,
                      reader=SDK(["600000.SH"]), minimum=1, emit=lambda _: None)

    def test_12_plan_sha_does_not_depend_on_qmt_call_order(self):
        a, x = C.make_plan(self.start, self.end,
                           SDK(["600000.SH", "000001.SZ"]), minimum=1)
        b, y = C.make_plan(self.start, self.end,
                           SDK(["000001.SZ", "600000.SH"]), minimum=1)
        self.assertEqual(x, y)
        self.assertEqual(a["batches"], b["batches"])


    def test_13_stop_if_no_calibrated_1m_in_first_batch(self):
        with patch.object(C.O, "load_cal", return_value=({}, "fake-cal")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 1, "review_shards": 0}), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH", "status": "ISOLATED",
                              "reason": "INCOMPLETE_241"}]}):
            with self.assertRaisesRegex(ValueError, "CATCHUP_ZERO_CALIBRATED_1MIN_STOP"):
                C.run(self.root, self.work, self.start, self.end,
                      action="run", download=True,
                      allow_cache_mutation=True,
                      reader=SDK(["600000.SH"]), minimum=1, emit=lambda _: None)
        reports = list((self.work / "coverage").glob("batch-*.json"))
        self.assertEqual(reports, [])


    def test_14_mutating_run_rejects_mismatched_readonly_plan_sha(self):
        with self.assertRaisesRegex(ValueError, "CATCHUP_PINNED_SECTOR_PLAN_SHA_CHANGED"):
            C.run(self.root, self.work, self.start, self.end,
                  action="run", download=True, allow_cache_mutation=True,
                  expected_plan_sha="wrong",
                  reader=SDK(["600000.SH"]), minimum=1,
                  emit=lambda _: None)
        self.assertFalse(self.work.exists())


    def test_15_pinned_plan_roundtrip_reads_disk_not_live_qmt(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        C._save_plan(self.work, plan, sha)
        loaded, source_sha = C.load_pinned_plan(
            self.work, self.start, self.end, sha, minimum=1)
        self.assertEqual(source_sha, sha)
        self.assertEqual(loaded, plan)
        result = C.run(self.root, self.work, self.start, self.end,
                       action="plan", use_pinned_plan=True,
                       expected_plan_sha=sha, minimum=1, emit=lambda _: None)
        self.assertEqual(result["plan_sha256"], sha)
        self.assertFalse(result["qmt_history_download_called"])

    def test_16_pinned_plan_rejects_wrong_sha(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        C._save_plan(self.work, plan, sha)
        with self.assertRaisesRegex(ValueError, "CATCHUP_PINNED_PLAN_FILE_SHA_CHANGED"):
            C.load_pinned_plan(self.work, self.start, self.end, "f" * 64,
                               minimum=1)

    def test_17_pinned_plan_detects_changed_bytes_even_valid_json(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        file = C._save_plan(self.work, plan, sha)
        file.write_bytes(file.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "CATCHUP_PINNED_PLAN_FILE_SHA_CHANGED"):
            C.load_pinned_plan(self.work, self.start, self.end, sha,
                               minimum=1)

    def test_18_pinned_plan_rejects_altered_stock_batch_mapping(self):
        plan, _ = C.make_plan(self.start, self.end,
                              SDK(["600000.SH", "000001.SZ"]),
                              minimum=1)
        import hashlib
        plan["batches"] = [["600000.SH", "000001.SZ"]]
        data = C.B.canonical(plan)
        sha = hashlib.sha256(data).hexdigest()
        folder = C._folder(self.work)
        file = folder / "catchup-20261014-20261127.json"
        C.B._write_once(file, data)
        with self.assertRaisesRegex(ValueError, "CATCHUP_PINNED_BATCH_SPLIT_CHANGED"):
            C.load_pinned_plan(self.work, self.start, self.end, sha,
                               minimum=1)

    def test_19_pinned_run_uses_fixed_plan_even_if_sector_changes(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        C._save_plan(self.work, plan, sha)
        class ChangedSDK(SDK):
            def get_stock_list_in_sector(self, name):
                raise AssertionError("DO_NOT_REQUERY_CURRENT_QMT_SECTOR")
        seen = []
        def stage(root, work, start, end, codes, **kwargs):
            seen.append((codes, kwargs))
            return {"accepted_shards": 1, "empty_shards": 0,
                    "review_shards": 0}
        overlay = {"results": [{"stock": "600000.SH",
                                "status": "CALIBRATED_PRIVATE_SHARD"}]}
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", side_effect=stage), \
             patch.object(C.O, "build", return_value=overlay), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            result = C.run(self.root, self.work, self.start, self.end,
                           action="run", download=True,
                           allow_cache_mutation=True, reader=ChangedSDK([]),
                           use_pinned_plan=True, expected_plan_sha=sha,
                           minimum=1, emit=lambda _: None)
        self.assertEqual(result["completed_batch_indices"], [0])
        self.assertEqual(seen[0][0], ["600000.SH"])
        self.assertTrue(seen[0][1]["download"])

    def test_20_existing_batch_tampered_coverage_never_skipped(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        self._save_attempt()
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 0,
                 "review_shards": 0}), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH",
                              "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            C.run(self.root, self.work, self.start, self.end,
                  action="recover", reader=SDK(["600000.SH"]), minimum=1,
                  emit=lambda _: None)
        path = self.work / "coverage" / ("batch-" + sha[:16] + "-0000.json")
        doc = C.O._load(path)
        doc["stockday_coverage"]["qmt_1d_gap_stockdays"] = 0
        path.write_bytes(C.B.canonical(doc))
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB), \
             patch.object(C.B, "run", side_effect=AssertionError("NO_DOWNLOAD")):
            with self.assertRaisesRegex(ValueError, "CATCHUP_REUSED_BATCH_COVERAGE_CHANGED"):
                C.run(self.root, self.work, self.start, self.end,
                      action="run", download=True, allow_cache_mutation=True,
                      use_pinned_plan=True, expected_plan_sha=sha,
                      reader=SDK(["600000.SH"]), minimum=1,
                      emit=lambda _: None)

    def test_21_existing_batch_modified_shard_aborts_before_download(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        self._save_attempt()
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 0,
                 "review_shards": 0}), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH",
                              "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            C.run(self.root, self.work, self.start, self.end,
                  action="recover", reader=SDK(["600000.SH"]), minimum=1,
                  emit=lambda _: None)
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.V, "audit",
                          side_effect=ValueError("COVERAGE_PARQUET_SHA_CHANGED")), \
             patch.object(C.B, "run", side_effect=AssertionError("NO_DOWNLOAD")):
            with self.assertRaisesRegex(ValueError, "COVERAGE_PARQUET_SHA_CHANGED"):
                C.run(self.root, self.work, self.start, self.end,
                      action="run", download=True, allow_cache_mutation=True,
                      use_pinned_plan=True, expected_plan_sha=sha,
                      reader=SDK(["600000.SH"]), minimum=1,
                      emit=lambda _: None)

    def test_22_batch_download_failure_never_executes_next_batch(self):
        stocks = ["000001.SZ", "600000.SH"]
        plans, sha = C.make_plan(self.start, self.end, SDK(stocks),
                                 minimum=1)
        count = []
        def interrupt(*args, **kwargs):
            count.append(1)
            raise RuntimeError("QMT_CACHE_WRITE_INTERRUPTED")
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "QMT_CACHE_WRITE_INTERRUPTED"):
                C.run(self.root, self.work, self.start, self.end,
                      action="run", download=True, allow_cache_mutation=True,
                      reader=SDK(stocks), minimum=1, emit=lambda _: None)
        self.assertEqual(len(count), 1)
        self.assertEqual(len(list((self.work / "coverage").glob("batch-*.json"))), 0)


    def test_23_readonly_pinned_status_reports_verified_progress(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        self._save_attempt()
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 0,
                 "review_shards": 0}), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH",
                              "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            C.run(self.root, self.work, self.start, self.end,
                  action="recover", reader=SDK(["600000.SH"]), minimum=1,
                  emit=lambda _: None)
            status = C.run(self.root, self.work, self.start, self.end,
                           action="status", use_pinned_plan=True,
                           expected_plan_sha=sha, minimum=1,
                           emit=lambda _: None)
        self.assertEqual(status["total_batches"], 1)
        self.assertEqual(status["completed_batches_verified"], 1)
        self.assertEqual(status["remaining_batches"], 0)
        self.assertIsNone(status["next_unfinished_batch_index"])
        self.assertEqual(status["verified_native_1m_stockdays"], 2)
        self.assertEqual(status["verified_independent_qmt_1d_stockdays"], 1)
        self.assertEqual(status["qmt_1d_gap_stockdays_in_completed_batches"], 1)
        self.assertEqual(status["verified_stock_shards"], 1)
        self.assertEqual(status["calibrated_stock_shards"], 1)
        self.assertEqual(status["isolated_stock_shards"], 0)
        self.assertEqual(status["calibrated_1min_gap_stockdays_in_completed_batches"], 0)
        self.assertFalse(status["qmt_history_download_called"])

    def test_24_readonly_status_requires_immutable_plan(self):
        with self.assertRaisesRegex(ValueError, "CATCHUP_STATUS_REQUIRES_PINNED_PLAN"):
            C.run(self.root, self.work, self.start, self.end,
                  action="status", reader=SDK(["600000.SH"]), minimum=1,
                  emit=lambda _: None)

    def test_25_pinned_status_with_no_completed_batches_reports_zero(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        C._save_plan(self.work, plan, sha)
        status = C.run(self.root, self.work, self.start, self.end,
                       action="status", use_pinned_plan=True,
                       expected_plan_sha=sha, minimum=1,
                       emit=lambda _: None)
        self.assertEqual(status["completed_batches_verified"], 0)
        self.assertEqual(status["next_unfinished_batch_index"], 0)
        self.assertEqual(status["remaining_batches"], 1)
        self.assertFalse(status["qmt_history_download_called"])


    def test_26_recover_never_stages_batch_without_prior_download_attempt(self):
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", side_effect=AssertionError("NO_STAGE")):
            with self.assertRaisesRegex(ValueError, "CATCHUP_RECOVERY_REQUIRES_EXISTING_DOWNLOAD_ATTEMPT"):
                C.run(self.root, self.work, self.start, self.end,
                      action="recover", reader=SDK(["600000.SH"]), minimum=1,
                      emit=lambda _: None)
        self.assertFalse((self.work / "shards").exists())

    def test_27_recover_requires_original_attempt_provenance(self):
        path = self._save_attempt()
        document = C.O._load(path)
        document["status"] = "UNAPPROVED"
        path.write_bytes(B.canonical(document))
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", side_effect=AssertionError("NO_STAGE")):
            with self.assertRaisesRegex(ValueError, "CATCHUP_RECOVERY_ATTEMPT_PROVENANCE_INVALID"):
                C.run(self.root, self.work, self.start, self.end,
                      action="recover", reader=SDK(["600000.SH"]), minimum=1,
                      emit=lambda _: None)

    def test_28_existing_completed_batch_is_verified_not_redownloaded(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        self._save_attempt()
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 0,
                 "review_shards": 0}), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH",
                              "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            C.run(self.root, self.work, self.start, self.end,
                  action="recover", reader=SDK(["600000.SH"]), minimum=1,
                  emit=lambda _: None)
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB), \
             patch.object(C.B, "run", side_effect=AssertionError("NO_REPEAT_DOWNLOAD")):
            result = C.run(self.root, self.work, self.start, self.end,
                           action="run", download=True,
                           allow_cache_mutation=True, use_pinned_plan=True,
                           expected_plan_sha=sha, reader=SDK(["600000.SH"]),
                           minimum=1, emit=lambda _: None)
        self.assertEqual(result["already_committed_batches_skipped"], 1)
        self.assertEqual(result["completed_batch_indices"], [])


    def test_29_status_lists_isolated_stocks_with_reasons_and_exact_counts(self):
        codes = ["600000.SH", "000001.SZ"]
        plan, sha = C.make_plan(self.start, self.end, SDK(codes), minimum=1)
        overlay = {"results": [
            {"stock": "000001.SZ", "status": "CALIBRATED_PRIVATE_SHARD"},
            {"stock": "600000.SH", "status": "ISOLATED", "reason": "MISSING_NATIVE_1MIN"},
        ]}
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 1, "review_shards": 0}), \
             patch.object(C.O, "build", return_value=overlay), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            C.run(self.root, self.work, self.start, self.end, action="run",
                  reader=SDK(codes), download=True, allow_cache_mutation=True,
                  minimum=1, emit=lambda _: None)
            status = C.run(self.root, self.work, self.start, self.end,
                           action="status", use_pinned_plan=True,
                           expected_plan_sha=sha, minimum=1, emit=lambda _: None)
        self.assertEqual(status["verified_stock_shards"], 2)
        self.assertEqual(status["calibrated_stock_shards"], 1)
        self.assertEqual(status["isolated_stock_shards"], 1)
        self.assertEqual(status["isolated_stock_shards"], 1)
        self.assertEqual(len(status["isolated_stocks"]), 1)
        self.assertEqual(status["isolated_stocks"][0]["stock"], "600000.SH")
        self.assertEqual(status["isolated_stocks"][0]["batch_index"], 0)
        self.assertEqual(status["isolated_stocks"][0]["reason"],
                         "MISSING_NATIVE_1MIN")
        self.assertEqual(status["isolated_stocks"][0]["category"],
                         "OTHER_ISOLATION_REASON_REVIEW_REQUIRED")

    def test_30_status_rejects_unrecognized_calibrated_detail_state(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        with patch.object(C.O, "load_cal", return_value=({}, "test")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 0, "review_shards": 0}), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH",
                              "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            C.run(self.root, self.work, self.start, self.end, action="run",
                  reader=SDK(["600000.SH"]), download=True,
                  allow_cache_mutation=True, minimum=1, emit=lambda _: None)
        path = self.work / "coverage" / ("batch-" + sha[:16] + "-0000.json")
        doc = C.O._load(path)
        doc["calibrated_detail"][0]["status"] = "UNKNOWN_STATE"
        doc["calibrated_1m_stocks"] = 0
        path.write_bytes(C.B.canonical(doc))
        with patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            with self.assertRaisesRegex(ValueError, "CATCHUP_PROGRESS_UNKNOWN_CALIBRATION_STATUS"):
                C.run(self.root, self.work, self.start, self.end,
                      action="status", use_pinned_plan=True,
                      expected_plan_sha=sha, minimum=1,
                      emit=lambda _: None)


    def test_31_isolate_empty_native_source_not_mislabeled_corrupt_sha(self):
        dummy = {"accepted": [], "rejected": {"2026-11-30": "NO_SOURCE_ROWS"}}
        with patch.object(C.V, "_source", side_effect=[dummy, {
            "accepted": ["2026-11-30"], "rejected": {}}]):
            result = C.explain_isolation(
                self.work, self.start, self.end, "600000.SH",
                "OVERLAY_RAW_SHA_INVALID")
        self.assertEqual(result["category"],
                         "NO_QUALIFIED_NATIVE_1MIN_STOCKDAYS")
        self.assertEqual(result["native_1m_accepted_days"], 0)
        self.assertEqual(result["qmt_independent_1d_observed_days"], 1)
        self.assertEqual(result["native_1m_rejection_examples"],
                         {"2026-11-30": "NO_SOURCE_ROWS"})

    def test_32_isolate_nonempty_native_with_sha_reason_stays_review(self):
        dummy = {"accepted": ["2026-11-30"], "rejected": {}}
        with patch.object(C.V, "_source", side_effect=[dummy, None]):
            result = C.explain_isolation(
                self.work, self.start, self.end, "600000.SH",
                "OVERLAY_RAW_SHA_INVALID")
        self.assertEqual(result["category"],
                         "RAW_REFERENCE_MISMATCH_REVIEW_REQUIRED")
        self.assertEqual(result["native_1m_accepted_days"], 1)


    def test_33_resume_untouched_batch_uses_first_history_download(self):
        seen = []
        def stage(*args, **kw):
            seen.append(kw)
            return {"accepted_shards": 1, "empty_shards": 0, "review_shards": 0}
        with patch.object(C.O, "load_cal", return_value=({}, "mock-cal")), \
             patch.object(C.B, "run", side_effect=stage), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH", "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            report = C.run(self.root, self.work, self.start, self.end,
                           action="resume", download=True,
                           allow_cache_mutation=True, reader=SDK(["600000.SH"]),
                           minimum=1, emit=lambda _: None)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["action"], "stage")
        self.assertTrue(seen[0]["download"])
        self.assertEqual(report["cache_download_batches"], 1)
        self.assertEqual(report["cache_only_recovery_batches"], 0)

    def test_34_resume_attempted_batch_is_cache_only(self):
        self._save_attempt()
        seen = []
        def stage(*args, **kw):
            seen.append(kw)
            return {"accepted_shards": 1, "empty_shards": 0, "review_shards": 0}
        with patch.object(C.O, "load_cal", return_value=({}, "mock-cal")), \
             patch.object(C.B, "run", side_effect=stage), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH", "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            report = C.run(self.root, self.work, self.start, self.end,
                           action="resume", download=True,
                           allow_cache_mutation=True, reader=SDK(["600000.SH"]),
                           minimum=1, emit=lambda _: None)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["action"], "stage-cache")
        self.assertFalse(seen[0]["download"])
        self.assertEqual(report["cache_download_batches"], 0)
        self.assertEqual(report["cache_only_recovery_batches"], 1)
        self.assertFalse(report["qmt_history_download_called"])

    def test_35_resume_already_completed_batch_skips_stage_entirely(self):
        self._save_attempt()
        with patch.object(C.O, "load_cal", return_value=({}, "mock-cal")), \
             patch.object(C.B, "run", return_value={
                 "accepted_shards": 1, "empty_shards": 0, "review_shards": 0}), \
             patch.object(C.O, "build", return_value={
                 "results": [{"stock": "600000.SH", "status": "CALIBRATED_PRIVATE_SHARD"}]}), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            C.run(self.root, self.work, self.start, self.end, action="recover",
                  reader=SDK(["600000.SH"]), minimum=1, emit=lambda _: None)
        with patch.object(C.O, "load_cal", return_value=({}, "mock-cal")), \
             patch.object(C.B, "run", side_effect=AssertionError("DO_NOT_CALL_QMT")), \
             patch.object(C.V, "audit", return_value=COVERAGE_STUB):
            report = C.run(self.root, self.work, self.start, self.end,
                           action="resume", download=True,
                           allow_cache_mutation=True, reader=SDK(["600000.SH"]),
                           minimum=1, emit=lambda _: None)
        self.assertEqual(report["already_committed_batches_skipped"], 1)
        self.assertEqual(report["completed_batch_indices"], [])
        self.assertFalse(report["qmt_history_download_called"])

    def test_36_run_never_retries_original_cache_download_attempt(self):
        self._save_attempt()
        with patch.object(C.O, "load_cal", return_value=({}, "mock-cal")), \
             patch.object(C.B, "run", side_effect=AssertionError("DO_NOT_DOWNLOAD")):
            with self.assertRaisesRegex(ValueError, "CATCHUP_PREVIOUS_DOWNLOAD_ATTEMPT_USE_RESUME"):
                C.run(self.root, self.work, self.start, self.end,
                      action="run", download=True, allow_cache_mutation=True,
                      reader=SDK(["600000.SH"]), minimum=1,
                      emit=lambda _: None)

    def test_37_resume_rejects_corrupted_attempt_before_cache_mutation(self):
        path = self._save_attempt()
        doc = C.O._load(path)
        doc["stocks"] = ["000001.SZ"]
        path.write_bytes(B.canonical(doc))
        with patch.object(C.O, "load_cal", return_value=({}, "mock-cal")), \
             patch.object(C.B, "run", side_effect=AssertionError("DO_NOT_ACCESS_CACHE")):
            with self.assertRaisesRegex(ValueError, "CATCHUP_RECOVERY_ATTEMPT_PROVENANCE_INVALID"):
                C.run(self.root, self.work, self.start, self.end,
                      action="resume", download=True, allow_cache_mutation=True,
                      reader=SDK(["600000.SH"]), minimum=1,
                      emit=lambda _: None)


    def test_38_next_unfinished_status_finds_no_attempt_after_calendar_10054(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        C._save_plan(self.work, plan, sha)
        result = C.run(self.root, self.work, self.start, self.end,
                       action="status", use_pinned_plan=True,
                       expected_plan_sha=sha, minimum=1, emit=lambda _: None)
        self.assertEqual(result["next_unfinished_batch_index"], 0)
        self.assertFalse(result["next_unfinished_batch_download_attempt_exists"])
        self.assertEqual(result["next_unfinished_safe_resume_mode"],
                         "FIRST_HISTORY_DOWNLOAD_NOT_PREVIOUSLY_ATTEMPTED")

    def test_39_next_unfinished_status_finds_real_attempt_and_validates_it(self):
        plan, sha = C.make_plan(self.start, self.end, SDK(["600000.SH"]),
                                minimum=1)
        C._save_plan(self.work, plan, sha)
        attempt = self._save_attempt()
        result = C.run(self.root, self.work, self.start, self.end,
                       action="status", use_pinned_plan=True,
                       expected_plan_sha=sha, minimum=1, emit=lambda _: None)
        self.assertTrue(result["next_unfinished_batch_download_attempt_exists"])
        self.assertEqual(result["next_unfinished_safe_resume_mode"],
                         "CACHE_ONLY_RECOVERY")
        doc = C.O._load(attempt)
        doc["stocks"] = ["000001.SZ"]
        attempt.write_bytes(B.canonical(doc))
        with self.assertRaisesRegex(ValueError, "CATCHUP_RECOVERY_ATTEMPT_PROVENANCE_INVALID"):
            C.run(self.root, self.work, self.start, self.end,
                  action="status", use_pinned_plan=True,
                  expected_plan_sha=sha, minimum=1, emit=lambda _: None)


if __name__ == "__main__":
    unittest.main()
