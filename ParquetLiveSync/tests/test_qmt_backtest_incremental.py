#!/usr/bin/env python3
"""Offline synthetic guards for SHA-pinned next-session QMT incrementals."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qmt_backtest_bulk_private as B
import qmt_backtest_catchup as C
import qmt_backtest_incremental as I


class Sector:
    def get_stock_list_in_sector(self, name):
        return ["600000.SH", "000001.SZ"]


class SDK:
    def __init__(self, calendar=None):
        self.calendar = [] if calendar is None else calendar
        self.days = 0
    def get_trading_dates(self, *args, **kwargs):
        self.days += 1
        return self.calendar


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = (Path(self.tmp.name) / "AStockDataTools"
                     / "ParquetLiveSync" / "work" / "qmt_backtest_bulk")
        self.root = Path(self.tmp.name) / "stock"
        self.start = date(2026, 11, 28)
        self.end = date(2026, 11, 30)
        self.clock = datetime(2026, 11, 30, 19, 0, tzinfo=B.CN)
        self.orig, _ = C.make_plan(I.BASE_START, I.BASE_END,
                                   Sector(), minimum=1)
        self.original_loader = C.load_pinned_plan
        self.pinned = patch.object(C, "load_pinned_plan",
                                  side_effect=self._load_frozen)

    def tearDown(self):
        self.tmp.cleanup()

    def _load_frozen(self, work, start, end, sha, **kwargs):
        if start == I.BASE_START and end == I.BASE_END:
            if sha != I.BASE_PLAN_SHA:
                raise ValueError("TEST_BASE_SHA_INVALID")
            return self.orig, I.BASE_PLAN_SHA
        return self.original_loader(work, start, end, sha, **kwargs)

    def _run(self, **kwargs):
        with self.pinned:
            return I.main_run(self.work, self.root, self.start, self.end,
                              clock=self.clock, minimum=1, **kwargs)

    def test_01_plan_no_qmt_calls_and_no_writes(self):
        result = self._run(action="plan")
        self.assertEqual(result["status"], "INCREMENTAL_PINNED_PLAN")
        self.assertEqual(result["stock_count"], 2)
        self.assertEqual(result["batch_count"], 1)
        self.assertFalse(result["metadata_plan_saved"])
        self.assertFalse(self.work.exists())

    def test_02_prepare_creates_private_plan_only(self):
        report = self._run(action="prepare")
        self.assertTrue(report["metadata_plan_saved"])
        path = I._plan_filename(self.work, self.start, self.end)
        self.assertTrue(path.exists())
        self.assertEqual(B.sha_file(path), report["incremental_plan_sha256"])

    def test_03_prepare_idempotent_without_market_writes(self):
        first = self._run(action="prepare")
        second = self._run(action="prepare")
        self.assertEqual(first, second)
        self.assertFalse(first["market_files_written"])

    def test_04_old_period_never_incremental(self):
        with self.assertRaisesRegex(ValueError, "INCREMENTAL_MUST_NOT_OVERLAP_FIRST_PASS"):
            with self.pinned:
                I.main_run(self.work, self.root, date(2026, 11, 27),
                           date(2026, 11, 30), clock=self.clock,
                           minimum=1)

    def test_05_future_session_never_downloaded(self):
        with self.assertRaisesRegex(ValueError, "INCREMENTAL_END_NOT_YET_CLOSED"):
            with self.pinned:
                I.main_run(self.work, self.root, self.start,
                           date(2026, 12, 1), clock=self.clock,
                           minimum=1)

    def test_06_run_requires_double_authorization_before_qmt(self):
        with self.assertRaisesRegex(ValueError, "INCREMENTAL_RUN_NOT_AUTHORIZED"):
            self._run(action="run")
        self.assertFalse(self.work.exists())

    def test_07_download_before_prepare_aborts_no_calendar(self):
        sdk = SDK(["20261130"])
        with self.assertRaisesRegex(ValueError, "CATCHUP_PINNED_PLAN_MISSING"):
            self._run(action="run", download=True,
                      allow_cache_mutation=True, reader=sdk)
        self.assertEqual(sdk.days, 0)

    def test_08_calendar_empty_no_download(self):
        self._run(action="prepare")
        sdk = SDK()
        with self.assertRaisesRegex(ValueError, "BULK_QMT_CALENDAR_EMPTY"):
            self._run(action="run", download=True,
                      allow_cache_mutation=True, reader=sdk)
        self.assertEqual(sdk.days, 1)
        self.assertFalse((self.work / "attempts").exists())

    def test_09_calendar_outside_incremental_window_is_rejected(self):
        self._run(action="prepare")
        sdk = SDK(["20261201"])
        with self.assertRaisesRegex(ValueError, "BULK_QMT_CALENDAR_OUT_OF_WINDOW"):
            self._run(action="run", download=True,
                      allow_cache_mutation=True, reader=sdk)

    def test_10_prepared_run_delegates_pinned_batch_not_new_sector(self):
        self._run(action="prepare")
        sdk = SDK(["20261130"])
        args = []
        def downstream(*positional, **kwargs):
            args.append(kwargs)
            if kwargs["action"] == "status":
                return {"next_unfinished_batch_index": 0,
                        "completed_batches_verified": 0}
            return {"status": "PRIVATE_CATCHUP_BATCHES_PROCESSED"}
        with patch.object(C, "run", side_effect=downstream):
            result = self._run(action="run", download=True,
                               allow_cache_mutation=True, reader=sdk)
        self.assertEqual(result["status"], "PRIVATE_CATCHUP_BATCHES_PROCESSED")
        self.assertTrue(args[-1]["use_pinned_plan"])
        self.assertEqual(args[-1]["action"], "run")
        self.assertTrue(args[-1]["download"])
        self.assertEqual(args[-1]["start_batch"], 0)
        self.assertEqual(args[-1]["max_batches"], 25)

    def test_11_no_retrigger_when_new_date_already_fully_committed(self):
        self._run(action="prepare")
        sdk = SDK(["20261130"])
        with patch.object(C, "run", return_value={
            "next_unfinished_batch_index": None,
            "completed_batches_verified": 1}):
            result = self._run(action="run", download=True,
                               allow_cache_mutation=True, reader=sdk)
        self.assertEqual(result["status"],
                         "INCREMENTAL_ALL_BATCHES_ALREADY_COMPLETED")
        self.assertFalse(result["qmt_history_download_called"])

    def test_12_window_overlap_between_private_incrementals_fails(self):
        self._run(action="prepare")
        with self.assertRaisesRegex(ValueError, "INCREMENTAL_OVERLAPPING_SOURCE_WINDOWS"):
            with self.pinned:
                I.main_run(self.work, self.root, date(2026, 11, 30),
                           date(2026, 12, 1),
                           clock=datetime(2026, 12, 2, 19, 0, tzinfo=B.CN),
                           minimum=1)

    def test_13_status_no_qmt_history_call(self):
        self._run(action="prepare")
        with patch.object(C, "run", return_value={
                "status": "CATCHUP_VERIFIED_PRIVATE_PROGRESS_READONLY",
                "completed_batches_verified": 0}) as run:
            result = self._run(action="status")
        self.assertEqual(result["completed_batches_verified"], 0)
        self.assertEqual(run.call_args.kwargs["action"], "status")
        self.assertTrue(run.call_args.kwargs["use_pinned_plan"])

    def test_14_recover_double_auth_prohibited(self):
        with self.assertRaisesRegex(ValueError, "INCREMENTAL_DOWNLOAD_EXPLICIT_DOUBLE_FLAG"):
            self._run(action="recover", download=True,
                      allow_cache_mutation=True)

    def test_15_prepare_still_refs_old_original_source_sha(self):
        result = self._run(action="prepare")
        document = C.O._load(I._plan_filename(self.work, self.start, self.end))
        self.assertEqual(document["derived_from_original_plan_sha256"],
                         I.BASE_PLAN_SHA)
        self.assertTrue(document["incremental_overlay_only_not_paid_source"])
        self.assertEqual(result["source_original_plan_sha256"], I.BASE_PLAN_SHA)


    def test_16_resume_must_be_explicitly_double_authorized(self):
        with self.assertRaisesRegex(ValueError, "INCREMENTAL_RUN_NOT_AUTHORIZED"):
            self._run(action="resume")
        self.assertFalse(self.work.exists())

    def test_17_resume_delegates_untouched_or_attempted_decision_to_catchup(self):
        self._run(action="prepare")
        sdk = SDK(["20261130"])
        calls = []
        def downstream(*args, **kwargs):
            calls.append(kwargs)
            if kwargs["action"] == "status":
                return {"next_unfinished_batch_index": 128,
                        "completed_batches_verified": 128}
            return {"status": "PRIVATE_CATCHUP_BATCHES_PROCESSED",
                    "cache_download_batches": 1,
                    "cache_only_recovery_batches": 0,
                    "market_files_written": False}
        with patch.object(C, "run", side_effect=downstream):
            result = self._run(action="resume", download=True,
                               allow_cache_mutation=True, reader=sdk)
        self.assertEqual(result["cache_download_batches"], 1)
        self.assertEqual(calls[-1]["action"], "resume")
        self.assertTrue(calls[-1]["download"])
        self.assertTrue(calls[-1]["use_pinned_plan"])
        self.assertEqual(calls[-1]["start_batch"], 128)
        self.assertEqual(sdk.days, 1)

    def test_18_incremental_readonly_calendar_10054_recovers(self):
        self._run(action="prepare")
        class FlakySDK(SDK):
            def get_trading_dates(self, *a, **kw):
                self.days += 1
                if self.days == 1:
                    raise RuntimeError('func:getTradingDatesByMarket, error:{ "error id" : 10054, "isNetError" : true }')
                return ["20261130"]
        sdk = FlakySDK()
        with patch.object(B.time_module, "sleep", return_value=None), \
             patch.object(C, "run", return_value={
                 "next_unfinished_batch_index": None,
                 "completed_batches_verified": 262}):
            result = self._run(action="resume", download=True,
                               allow_cache_mutation=True, reader=sdk)
        self.assertEqual(sdk.days, 2)
        self.assertEqual(result["status"],
                         "INCREMENTAL_ALL_BATCHES_ALREADY_COMPLETED")
        self.assertFalse(result["qmt_history_download_called"])

    def test_19_incremental_10054_preflight_exhausted_before_any_download(self):
        self._run(action="prepare")
        class BrokenSDK(SDK):
            def get_trading_dates(self, *a, **kw):
                self.days += 1
                raise RuntimeError('func:getTradingDatesByMarket, error:{ "error id" : 10054, "isNetError" : true }')
        sdk = BrokenSDK()
        with patch.object(B.time_module, "sleep", return_value=None), \
             patch.object(C, "run", side_effect=AssertionError("NO_STAGE")):
            with self.assertRaisesRegex(RuntimeError, "10054"):
                self._run(action="resume", download=True,
                          allow_cache_mutation=True, reader=sdk)
        self.assertEqual(sdk.days, 3)
        self.assertFalse((self.work / "attempts").exists())


if __name__ == "__main__":
    unittest.main()
