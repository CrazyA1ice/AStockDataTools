#!/usr/bin/env python3
"""Offline deterministic auto-daily window selection, no QMT network."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qmt_backtest_bulk_private as B
import qmt_backtest_catchup as C
import qmt_backtest_incremental as I
import qmt_backtest_auto_daily as A


class TinySector:
    def get_stock_list_in_sector(self, name):
        return ["600000.SH", "000001.SZ"]


class CalendarOnly:
    def __init__(self, days):
        self.days = days
        self.calls = 0
    def get_trading_dates(self, *args, **kwargs):
        self.calls += 1
        return self.days


class AutoDailyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = (Path(tmp.name) / "AStockDataTools" /
                     "ParquetLiveSync" / "work" / "qmt_backtest_bulk")
        self.root = Path(tmp.name) / "stock"
        self.day0 = date(2026, 11, 30)
        self.day1 = date(2026, 12, 1)
        self.clock0 = datetime(2026, 11, 30, 20, 0, tzinfo=B.CN)
        self.clock1 = datetime(2026, 12, 1, 20, 0, tzinfo=B.CN)
        first, sha = C.make_plan(I.BASE_START, I.BASE_END,
                                 TinySector(), minimum=1)
        C._save_plan(self.work, first, sha)
        sh = patch.object(I, "BASE_PLAN_SHA", sha)
        sh.start()
        self.addCleanup(sh.stop)
        # The clock is injected for testing tomorrow without violating the
        # normally fixed machine-local last-closed-day checks.
        now = patch.object(B, "last_closed_day",
                           side_effect=lambda stamp=None: (
                               stamp.astimezone(B.CN).date() if stamp
                               else self.day1))
        now.start()
        self.addCleanup(now.stop)

    def _save_first_incremental(self):
        plan, sha = I.derive(self.work, date(2026, 11, 28),
                             self.day0, clock=self.clock0, minimum=1)
        C._save_plan(self.work, plan, sha)
        return sha

    def _choose(self, clock=None):
        return A.choose(self.work, clock=clock or self.clock0, minimum=1)

    def _status(self, *, complete):
        return {"next_unfinished_batch_index": None if complete else 0,
                "next_unfinished_safe_resume_mode":
                    None if complete else
                    "FIRST_HISTORY_DOWNLOAD_NOT_PREVIOUSLY_ATTEMPTED",
                "completed_batches_verified": 1 if complete else 0,
                "remaining_batches": 0 if complete else 1}

    def test_01_first_incremental_is_candidate_after_1127(self):
        doc = self._choose()
        self.assertEqual(doc["status"], "NEW_CLOSED_WINDOW_CANDIDATE")
        self.assertEqual(doc["window"], ["2026-11-28", "2026-11-30"])
        self.assertTrue(doc["calendar_not_yet_checked"])

    def test_02_completed_1130_has_no_new_session_that_evening(self):
        self._save_first_incremental()
        with patch.object(C, "run", return_value=self._status(complete=True)):
            doc = self._choose()
        self.assertEqual(doc["status"], "NO_NEW_CLOSED_SESSION")
        self.assertEqual(doc["last_completed_window_end"], "2026-11-30")

    def test_03_next_closed_day_is_selected_automatically(self):
        self._save_first_incremental()
        with patch.object(C, "run", return_value=self._status(complete=True)):
            doc = self._choose(self.clock1)
        self.assertEqual(doc["status"], "NEW_CLOSED_WINDOW_CANDIDATE")
        self.assertEqual(doc["window"], ["2026-12-01", "2026-12-01"])

    def test_04_partial_window_resumes_before_creating_new_one(self):
        self._save_first_incremental()
        with patch.object(C, "run", return_value=self._status(complete=False)):
            doc = self._choose(self.clock1)
        self.assertEqual(doc["status"], "RESUME_PREVIOUS_WINDOW")
        self.assertEqual(doc["window"], ["2026-11-28", "2026-11-30"])
        self.assertEqual(doc["next_unfinished_batch"], 0)

    def test_05_readonly_plan_never_connects_to_qmt(self):
        before = sorted(x.name for x in (self.work / "coverage").iterdir())
        doc = A.run(self.work, self.root, action="plan",
                    clock=self.clock0, minimum=1)
        after = sorted(x.name for x in (self.work / "coverage").iterdir())
        self.assertEqual(doc["status"], "NEW_CLOSED_WINDOW_CANDIDATE")
        self.assertEqual(before, after)
        self.assertFalse(doc["qmt_history_download_called"])

    def test_06_mutating_run_requires_double_flags(self):
        with self.assertRaisesRegex(ValueError, "AUTO_DAILY_RUN_NOT_AUTHORIZED"):
            A.run(self.work, self.root, action="run",
                  clock=self.clock0, minimum=1)

    def test_07_double_flags_rejected_for_readonly_plan(self):
        with self.assertRaisesRegex(ValueError, "AUTO_DAILY_DOUBLE_DOWNLOAD_AUTH_REQUIRED"):
            A.run(self.work, self.root, action="plan", download=True,
                  allow_cache_mutation=True, clock=self.clock0, minimum=1)

    def test_08_no_qmt_session_creates_no_new_plan_or_shards(self):
        sdk = CalendarOnly([])
        result = A.run(self.work, self.root, action="run",
                       download=True, allow_cache_mutation=True,
                       reader=sdk, clock=self.clock0, minimum=1)
        self.assertEqual(result["status"], "NO_QMT_TRADING_SESSION_NO_WRITE")
        self.assertEqual(sdk.calls, 1)
        self.assertFalse(I._plan_filename(self.work,
                         date(2026,11,28), self.day0).exists())

    def test_09_new_session_prepares_then_uses_safe_resume_not_run(self):
        sdk = CalendarOnly(["20261130"])
        seen = []
        def delegate(*args, **kw):
            seen.append(kw)
            if kw["action"] == "prepare":
                return {"status": "INCREMENTAL_PINNED_PLAN"}
            if kw["action"] == "resume":
                return {"status": "PRIVATE_CATCHUP_BATCHES_PROCESSED",
                        "cache_download_batches": 1,
                        "cache_only_recovery_batches": 0,
                        "qmt_history_download_called": True,
                        "market_files_written": False}
            return {"next_unfinished_batch_index": None,
                    "completed_batches_verified": 1,
                    "total_batches": 1,
                    "calibrated_stock_shards": 2,
                    "isolated_stock_shards": 0,
                    "verified_calibrated_1min_stockdays": 2,
                    "verified_independent_qmt_1d_stockdays": 1,
                    "qmt_1d_gap_stockdays_in_completed_batches": 1}
        with patch.object(I, "main_run", side_effect=delegate):
            report = A.run(self.work, self.root, action="run",
                           download=True, allow_cache_mutation=True,
                           reader=sdk, clock=self.clock0, minimum=1)
        self.assertEqual(report["status"], "DAILY_PRIVATE_COMPLETE")
        self.assertEqual([k["action"] for k in seen],
                         ["prepare", "resume", "status"])
        self.assertEqual(sdk.calls, 1)
        self.assertEqual(report["qmt_1d_gap_stockdays"], 1)

    def test_10_same_day_complete_does_not_contact_qmt_twice(self):
        self._save_first_incremental()
        sdk = CalendarOnly(["20261130"])
        with patch.object(C, "run", return_value=self._status(complete=True)):
            doc = A.run(self.work, self.root, action="run", download=True,
                        allow_cache_mutation=True, reader=sdk,
                        clock=self.clock0, minimum=1)
        self.assertEqual(doc["status"], "NO_NEW_CLOSED_SESSION")
        self.assertEqual(sdk.calls, 0)

    def test_11_tampered_private_plan_sha_blocks_auto_daily(self):
        self._save_first_incremental()
        path = I._plan_filename(self.work, date(2026, 11, 28), self.day0)
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "CATCHUP_PINNED_PLAN_FILE_SHA_CHANGED"):
            self._choose()

    def test_12_unrecognized_plan_file_fails_closed(self):
        p = self.work / "coverage" / "catchup-opaque.json"
        p.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "AUTO_DAILY_UNRECOGNIZED_PLAN"):
            self._choose()

    def test_13_previous_incomplete_must_not_refresh_qmt_calendar(self):
        self._save_first_incremental()
        sdk = CalendarOnly(["20261201"])
        with patch.object(C, "run", return_value=self._status(complete=False)), \
             patch.object(I, "main_run", side_effect=lambda *a, **kw:
                          {"status": "PRIVATE_CATCHUP_BATCHES_PROCESSED",
                           "cache_download_batches": 0,
                           "cache_only_recovery_batches": 1,
                           "qmt_history_download_called": False,
                           "market_files_written": False}
                          if kw["action"] == "resume" else {
                              "next_unfinished_batch_index": 0,
                              "completed_batches_verified": 0,
                              "total_batches": 1,
                              "calibrated_stock_shards": 0,
                              "isolated_stock_shards": 0,
                              "verified_calibrated_1min_stockdays": 0,
                              "verified_independent_qmt_1d_stockdays": 0,
                              "qmt_1d_gap_stockdays_in_completed_batches": 0}):
            doc = A.run(self.work, self.root, action="run",
                        download=True, allow_cache_mutation=True,
                        reader=sdk, clock=self.clock1, minimum=1)
        self.assertEqual(doc["status"], "DAILY_PRIVATE_PARTIAL_SAFE_CHECKPOINT")
        self.assertEqual(sdk.calls, 0)


    def test_14_existing_incremental_plan_cannot_skip_an_earlier_day(self):
        self._save_first_incremental()
        future, sha = I.derive(self.work, date(2026, 12, 2),
                                date(2026, 12, 2),
                                clock=datetime(2026, 12, 2, 20, 0,
                                               tzinfo=B.CN), minimum=1)
        C._save_plan(self.work, future, sha)
        with patch.object(B, "last_closed_day",
                          return_value=date(2026, 12, 2)), \
             patch.object(C, "run", return_value=self._status(complete=True)):
            with self.assertRaisesRegex(ValueError, "AUTO_DAILY_NONCONTIGUOUS_WINDOW_MUST_NOT_SKIP_DATES"):
                self._choose(datetime(2026, 12, 2, 20, 0, tzinfo=B.CN))

    def test_15_later_plan_cannot_hide_earlier_incomplete_incremental(self):
        self._save_first_incremental()
        future, sha = I.derive(self.work, date(2026, 12, 1),
                                date(2026, 12, 1),
                                clock=self.clock1, minimum=1)
        C._save_plan(self.work, future, sha)
        with patch.object(C, "run", return_value=self._status(complete=False)):
            with self.assertRaisesRegex(ValueError, "AUTO_DAILY_LATER_PLAN_BEFORE_EARLIER_COMPLETE"):
                self._choose(self.clock1)


    def test_16_task_scheduler_installer_preview_default_and_double_approval(self):
        script = (Path(__file__).resolve().parents[1] /
                  "install-qmt-backtest-auto-daily-task.ps1").read_text(
                      encoding="utf-8")
        self.assertIn("[string]$Mode='preview'", script)
        self.assertIn("[switch]$ApproveInstall", script)
        self.assertIn("if($Mode -eq 'preview')", script)
        self.assertIn("if(-not $ApproveInstall)", script)
        self.assertIn("QMT_SCHEDULE_ALREADY_EXISTS_NO_OVERWRITE", script)
        self.assertIn("-MultipleInstances IgnoreNew", script)
        self.assertIn("-LogonType Interactive", script)

    def test_17_daily_runner_rejects_changed_pinned_worktree_sha(self):
        runner = (Path(__file__).resolve().parents[1] /
                  "run-qmt-backtest-auto-daily.ps1").read_text(
                      encoding="utf-8")
        self.assertIn("[string]$ExpectedCommit", runner)
        self.assertIn("QMT_DAILY_PINNED_CODE_SHA_MISMATCH", runner)
        self.assertIn("QMT_BACKTEST_159_SYNTHETIC_TESTS_PASS", runner)
        self.assertEqual(runner.count("if($Mode -eq 'plan'){"), 1)
        self.assertEqual(runner.count("QMT_AUTO_DAILY_SUCCESS MODE="), 1)
        self.assertIn("^[0-9a-f]{40}$", runner)
        self.assertIn("QMT_DAILY_SHA_AUDIT_PASS", runner)
        self.assertIn("if($Mode -eq 'plan')", runner)


    def test_18_powershell_parser_accepts_runner_and_task_installer(self):
        """The Windows host must actually parse scripts, not string-search them.

        This is the regression gate for the earlier broken SHA regex and
        accidentally duplicated half-script that stopped before QMT tests.
        """
        if sys.platform != "win32":
            self.skipTest("Windows PowerShell AST only")
        scripts = (
            "run-qmt-backtest-auto-daily.ps1",
            "install-qmt-backtest-auto-daily-task.ps1",
        )
        folder = Path(__file__).resolve().parents[1]
        for name in scripts:
            path = str(folder / name).replace("'", "''")
            source = (
                "$ErrorActionPreference='Stop'; "
                "$tokens=$null; $errors=$null; "
                "$ast=[System.Management.Automation.Language.Parser]::"
                "ParseFile('" + path + "',[ref]$tokens,[ref]$errors); "
                "if($errors.Count -gt 0){"
                "$errors | ForEach-Object {Write-Output $_.ToString()}; "
                "exit 1}; "
                "if($null -eq $ast){exit 2}; exit 0"
            )
            completed = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive",
                 "-Command", source],
                capture_output=True, text=True, timeout=35,
            )
            self.assertEqual(completed.returncode, 0,
                             name + ": " + completed.stdout +
                             completed.stderr)


if __name__ == "__main__":
    unittest.main()
