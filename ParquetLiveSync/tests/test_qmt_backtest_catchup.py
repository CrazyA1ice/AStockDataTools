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


if __name__ == "__main__":
    unittest.main()
