#!/usr/bin/env python3
"""Synthetic, strictly offline gates for the new QMT bulk backtest intake."""
from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qmt_backtest_bulk_private as B


def bars(day, *, count=241):
    clock = sorted(B.GRID)[:count]
    return [
        {"datetime_cn": datetime(day.year, day.month, day.day, h, m,
                                 tzinfo=B.CN).isoformat(),
         "open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0,
         "volume": 100.0, "amount": 1000.0}
        for h, m in clock
    ]


class Frame:
    def __init__(self, rows):
        self.rows = rows
        self.columns = ["time", *B.FIELDS]

    def iterrows(self):
        return iter(enumerate(self.rows))


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 11, 13)
        self.old = date(2026, 10, 14)
        self.end = date(2026, 11, 13)
        self.tmp = tempfile.TemporaryDirectory()
        self.work = (Path(self.tmp.name) / "AStockDataTools" / "ParquetLiveSync"
                     / "work" / "qmt_backtest_bulk")

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_grid_is_exactly_241(self):
        self.assertEqual(len(B.GRID), 241)
        self.assertIn((9, 30), B.GRID)
        self.assertIn((15, 0), B.GRID)
        self.assertNotIn((13, 0), B.GRID)

    def test_02_shszbj_normalization(self):
        self.assertEqual(B.normal_stock("sh600000"), "600000.SH")
        self.assertEqual(B.normal_stock("000001.sz"), "000001.SZ")
        self.assertEqual(B.normal_stock("bj920021"), "920021.BJ")

    def test_03_stock_bad_code_rejected(self):
        for code in ("xyz", "SH00001", "00001.SZ", "../foo", "600000.HK"):
            with self.subTest(code=code), self.assertRaises(ValueError):
                B.normal_stock(code)

    def test_04_stock_count_limit(self):
        with self.assertRaisesRegex(ValueError, "BULK_BATCH"):
            B.stock_list([f"{i:06}.SZ" for i in range(21)])

    def test_05_stock_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError, "BULK_STOCK_DUPLICATE"):
            B.stock_list(["000001.SZ", "sz000001"])

    def test_06_weekend_closure(self):
        now = datetime(2026, 11, 29, 20, 0, tzinfo=B.CN)
        self.assertEqual(B.last_closed_day(now), date(2026, 11, 27))

    def test_07_not_closed_window_rejected(self):
        now = datetime(2026, 11, 27, 10, 0, tzinfo=B.CN)
        with self.assertRaisesRegex(ValueError, "BULK_WINDOW"):
            B.requested_window(self.old, date(2026, 11, 27), now)

    def test_08_window_too_long_rejected(self):
        with self.assertRaisesRegex(ValueError, "BULK_WINDOW"):
            B.requested_window(self.old, date(2026, 12, 31),
                               datetime(2027, 1, 1, 9, 0, tzinfo=B.CN))

    def test_09_small_window_valid(self):
        self.assertEqual(B.requested_window(date(2026, 11, 9), self.end)[1], self.end)

    def test_10_private_work_valid(self):
        self.assertEqual(B.check_work(self.work), self.work)

    def test_11_private_work_outside_denied(self):
        with self.assertRaisesRegex(ValueError, "BULK_WORK_MUST"):
            B.check_work(Path(self.tmp.name) / "another" / "work" / "qmt_backtest_bulk")

    def test_12_exact_native_241(self):
        full, bad = B.eligible_minute_days(bars(self.day), [self.day])
        self.assertEqual(len(full[self.day]), 241)
        self.assertEqual(bad, {})

    def test_13_partial_169_is_not_fabricated(self):
        full, bad = B.eligible_minute_days(bars(self.day, count=169), [self.day])
        self.assertEqual(full, {})
        self.assertEqual(bad[str(self.day)], "NATIVE_241_GRID_INCOMPLETE")

    def test_14_empty_minute_day_explicit(self):
        full, bad = B.eligible_minute_days([], [self.day])
        self.assertEqual(full, {})
        self.assertEqual(bad[str(self.day)], "NO_MINUTE_DATA")

    def test_15_unpaired_amount_rejected(self):
        source = bars(self.day)
        source[0]["amount"] = 0
        full, bad = B.eligible_minute_days(source, [self.day])
        self.assertEqual(full, {})
        self.assertEqual(bad[str(self.day)], "NATIVE_OHLCVA_INVALID")

    def test_16_negative_high_rejected(self):
        source = bars(self.day)
        source[4]["high"] = 1
        _, bad = B.eligible_minute_days(source, [self.day])
        self.assertEqual(bad[str(self.day)], "NATIVE_OHLCVA_INVALID")

    def test_17_outside_calendar_rejected(self):
        with self.assertRaisesRegex(ValueError, "BULK_MINUTE_OUTSIDE"):
            B.eligible_minute_days(bars(self.day), [date(2026, 11, 12)])

    def test_18_minute_native_canonical_schema(self):
        rows = B.minute_records({self.day: bars(self.day)}, "600000.SH")
        self.assertEqual(len(rows), 241)
        self.assertEqual(rows[0]["symbol"], "SH600000")
        self.assertEqual(set(rows[0]), {"ts", "symbol", *B.FIELDS})

    def test_19_daily_valid(self):
        source = Frame([{"time": "2026-11-13 00:00:00",
                         "open": 10, "high": 11, "low": 9,
                         "close": 10, "volume": 100, "amount": 200}])
        good, bad = B.normalize_daily(source, "600000.SH", [self.day])
        self.assertEqual(bad, {})
        self.assertEqual(good[self.day]["symbol"], "SH600000")
        self.assertEqual(good[self.day]["ts"], int(datetime(2026, 11, 13, tzinfo=B.CN).timestamp()*1000))

    def test_20_daily_missing_no_fake_bar(self):
        good, bad = B.normalize_daily(None, "600000.SH", [self.day])
        self.assertEqual(good, {})
        self.assertEqual(bad[str(self.day)], "NO_DAILY_DATA")

    def test_21_calendar_yyyymmdd(self):
        self.assertEqual(B.parse_calendar(["20261113"], self.day, self.day), [self.day])

    def test_22_calendar_weekend_rejected(self):
        with self.assertRaisesRegex(ValueError, "BULK_QMT_CALENDAR"):
            B.parse_calendar(["20261114"], self.day, date(2026, 11, 14))

    def test_23_download_denied_without_both_flags(self):
        with self.assertRaisesRegex(ValueError, "BULK_STAGE_REQUIRES_DOWNLOAD_AUTH"):
            B.run(Path(self.tmp.name), self.work, self.day, self.day,
                  ["600000.SH"], action="stage", download=False)

    def test_24_plan_does_not_call_qmt(self):
        with patch.object(B, "plan_purchased", return_value={"schema": "ok"}):
            outcome = B.run(Path(self.tmp.name), self.work, self.day, self.day,
                            ["600000.SH"], action="plan")
        self.assertEqual(outcome["status"], "BULK_PLAN_READONLY")
        self.assertFalse(outcome["QMT_history_download_called"])

    def test_25_no_download_on_flag_mismatch(self):
        with self.assertRaisesRegex(ValueError, "BULK_DOWNLOAD_TWO_FLAGS_REQUIRED"):
            B.run(Path(self.tmp.name), self.work, self.day, self.day,
                  ["600000.SH"], action="stage", download=True,
                  allow_cache_mutation=False)

    def test_26_read_qmt_unfilled_none(self):
        class SDK:
            def get_market_data_ex(self, **kwargs):
                self.args = kwargs
                return {}
        sdk = SDK()
        B.read_qmt(sdk, ["600000.SH"], "1m", self.day, self.day)
        self.assertEqual(sdk.args["fill_data"], False)
        self.assertEqual(sdk.args["dividend_type"], "none")
        self.assertEqual(sdk.args["field_list"], list(B.FIELDS))

    def test_27_stage_batch_uses_two_periods_and_is_private(self):
        class SDK:
            def __init__(self):
                self.calls = []
            def get_trading_dates(self, *args, **kwargs):
                return ["20261113"]
            def download_history_data2(self, codes, **kwargs):
                self.calls.append((codes, kwargs["period"]))
        sdk = SDK()
        with patch.object(B, "read_qmt", return_value={}), \
             patch.object(B, "save_private", return_value={"status": "NO_QUALIFIED_ROWS"}):
            outcome = B.run(Path(self.tmp.name), self.work, self.day, self.day,
                            ["600000.SH"], action="stage", download=True,
                            allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
        self.assertEqual(len(sdk.calls), 2)
        self.assertEqual({p for _, p in sdk.calls}, {"1m", "1d"})
        self.assertEqual(outcome["accepted_shards"], 0)
        self.assertFalse(outcome["market_files_written"])
        self.assertFalse(outcome["purchased_units_certified"])

    def test_28_receipt_exclusive_never_overwritten(self):
        work = B.check_work(self.work)
        work.mkdir(parents=True)
        path = work / "receipt.json"
        B._write_once(path, b"first")
        with self.assertRaisesRegex(ValueError, "BULK_EXISTING_FILE_REVIEW"):
            B._write_once(path, b"second")
        self.assertEqual(path.read_bytes(), b"first")


    def test_29_empty_stock_day_persists_gap_receipt_without_parquet(self):
        coverage = {"calendar_days": ["2026-11-13"], "accepted_days": [],
                    "rejected": {"2026-11-13": "NO_MINUTE_DATA"}}
        first = B.save_private(self.work, "1m", "600000.SH",
                               self.day, self.day, [], coverage)
        second = B.save_private(self.work, "1m", "600000.SH",
                                self.day, self.day, [], coverage)
        self.assertEqual(first["status"], "NO_QUALIFIED_ROWS")
        self.assertEqual(second["status"], "REUSED_NO_QUALIFIED_ROWS")
        directory = self.work / "shards" / "1min"
        self.assertEqual(len(list(directory.glob("*.receipt.json"))), 1)
        self.assertEqual(len(list(directory.glob("*.parquet"))), 0)

    def test_30_no_data_replay_with_different_coverage_fails_closed(self):
        first = {"calendar_days": ["2026-11-13"], "accepted_days": [],
                 "rejected": {"2026-11-13": "NO_MINUTE_DATA"}}
        B.save_private(self.work, "1d", "600000.SH",
                       self.day, self.day, [], first)
        changed = dict(first)
        changed["rejected"] = {"2026-11-13": "UNVERIFIED_OTHER_REASON"}
        with self.assertRaisesRegex(ValueError, "BULK_PRIOR_RECEIPT_CHANGED"):
            B.save_private(self.work, "1d", "600000.SH",
                           self.day, self.day, [], changed)


    def test_31_qmt_daily_yyyymmdd_index_without_time_column(self):
        class Indexed:
            columns = list(B.FIELDS)
            def iterrows(self):
                yield "20261113", {"open": 10, "high": 11, "low": 9,
                                  "close": 10, "volume": 100, "amount": 1000}
        ready, bad = B.normalize_daily(Indexed(), "600000.SH", [self.day])
        self.assertEqual(len(ready), 1)
        self.assertEqual(bad, {})

    def test_32_qmt_daily_yyyymmdd_int_index(self):
        self.assertEqual(B.parse_daily_date(20261113), self.day)

    def test_33_qmt_daily_iso_index(self):
        self.assertEqual(B.parse_daily_date("2026-11-13"), self.day)

    def test_34_qmt_calendar_numeric_yyyymmdd(self):
        self.assertEqual(B.parse_calendar([20261113], self.day, self.day), [self.day])

    def test_35_qmt_calendar_timestamp_milliseconds(self):
        millis = int(datetime(2026, 11, 13, 0, 0, tzinfo=B.CN).timestamp() * 1000)
        self.assertEqual(B.parse_calendar([millis], self.day, self.day), [self.day])

    def test_36_native_bar_count_keeps_0930_separate(self):
        source = bars(self.day)
        minute = B.minute_records({self.day: source}, "600000.SH")
        self.assertEqual(minute[0]["ts"] + 60000, minute[1]["ts"])
        self.assertEqual(minute[0]["volume"], 100)
        self.assertEqual(minute[1]["volume"], 100)


    def test_37_diagnose_exact_paid_241_without_mutation(self):
        proof = B.overlap_clock_diagnostic(bars(self.day), self.day)
        self.assertEqual(proof["native_clock_status"], "EXACT_NATIVE_241")
        self.assertEqual(proof["qmt_cached_minute_count"], 241)
        self.assertTrue(proof["complete_241_source"])
        self.assertEqual(proof["missing_241_clock_count"], 0)

    def test_38_diagnose_240_missing_opening_not_fabricated(self):
        source = bars(self.day)[1:]
        proof = B.overlap_clock_diagnostic(source, self.day)
        self.assertEqual(proof["native_clock_status"], "REAL_240_MISSING_0930")
        self.assertEqual(proof["first_clock"], "09:31")
        self.assertEqual(proof["last_clock"], "15:00")
        self.assertEqual(proof["missing_clock_first_eight"], ["09:30"])
        self.assertEqual(proof["missing_241_clock_count"], 1)
        self.assertFalse(proof["complete_241_source"])

    def test_39_diagnose_169_suffix_72_missing(self):
        proof = B.overlap_clock_diagnostic(bars(self.day)[-169:], self.day)
        self.assertEqual(proof["qmt_cached_minute_count"], 169)
        self.assertEqual(proof["missing_241_clock_count"], 72)
        self.assertEqual(proof["first_clock"], "10:42")
        self.assertEqual(proof["last_clock"], "15:00")
        self.assertEqual(proof["native_clock_status"], "PARTIAL_OR_OFFGRID_NOT_241")

    def test_40_diagnose_empty_cache(self):
        proof = B.overlap_clock_diagnostic([], self.day)
        self.assertEqual(proof["native_clock_status"], "NO_CACHED_MINUTES")
        self.assertIsNone(proof["first_clock"])
        self.assertEqual(proof["missing_241_clock_count"], 241)

    def test_41_offgrid_diagnostic_has_no_fake_complete(self):
        source = bars(self.day)
        source[0]["datetime_cn"] = datetime(2026, 11, 13, 13, 0, tzinfo=B.CN).isoformat()
        proof = B.overlap_clock_diagnostic(source, self.day)
        self.assertEqual(proof["native_clock_status"], "PARTIAL_OR_OFFGRID_NOT_241")
        self.assertEqual(proof["offgrid_clock_first_eight"], ["13:00"])
        self.assertFalse(proof["complete_241_source"])

    def test_42_240_overlap_calls_real_common_rows_but_does_not_authorize_241(self):
        class CacheFrame:
            columns = list(B.FIELDS)
            def iterrows(self):
                for ix, r in enumerate(bars(date(2026, 9, 30))[1:]):
                    yield int(datetime.fromisoformat(r["datetime_cn"]).timestamp() * 1000), dict(r)
        overlap_gate = {
            "offset_ms": 0,
            "volume": {"factor": 1.0},
            "amount": {"factor": 1.0}
        }
        with patch.object(B, "read_qmt", return_value={"600000.SH": CacheFrame()}), \
             patch("minute_paid_calibration.source_day_rows", return_value=({}, None, "abc")), \
             patch("qmt_1m_pipeline.overlap_calibrate", return_value=overlap_gate) as fit:
            result = B.run(Path(self.tmp.name), self.work,
                           self.day, self.day, ["600000.SH"],
                           action="overlap", xtdata=object(), emit=lambda _: None)
        p = result["proof"]["600000.SH"]
        self.assertEqual(p["status"], "OVERLAP_MEASURED_NOT_COMPLETE_241")
        self.assertEqual(p["qmt_cached_minute_count"], 240)
        self.assertFalse(p["native_241_paid_timestamp_ready"])
        self.assertFalse(p["purchased_241_append_authorized"])
        self.assertEqual(len(fit.call_args.args[1]), 240)

    def test_43_incomplete_overlap_reports_count_no_unverified_gate(self):
        class CacheFrame:
            columns = list(B.FIELDS)
            def iterrows(self):
                for r in bars(date(2026, 9, 30))[-169:]:
                    yield int(datetime.fromisoformat(r["datetime_cn"]).timestamp() * 1000), dict(r)
        with patch.object(B, "read_qmt", return_value={"600000.SH": CacheFrame()}):
            result = B.run(Path(self.tmp.name), self.work,
                           self.day, self.day, ["600000.SH"],
                           action="overlap", xtdata=object(), emit=lambda _: None)
        p = result["proof"]["600000.SH"]
        self.assertEqual(p["status"], "READONLY_SOURCE_GRID_DIAGNOSIS_ONLY")
        self.assertEqual(p["missing_241_clock_count"], 72)
        self.assertNotIn("gate", p)

    def test_44_missing_overlap_cache_reported_not_failed_as_241(self):
        with patch.object(B, "read_qmt", return_value={}):
            result = B.run(Path(self.tmp.name), self.work,
                           self.day, self.day, ["600000.SH"],
                           action="overlap", xtdata=object(), emit=lambda _: None)
        p = result["proof"]["600000.SH"]
        self.assertEqual(p["native_clock_status"], "NO_CACHED_MINUTES")
        self.assertEqual(p["qmt_cached_minute_count"], 0)
        self.assertEqual(p["status"], "READONLY_SOURCE_GRID_DIAGNOSIS_ONLY")


    def test_45_overlap_download_denied_without_both_flags(self):
        with self.assertRaisesRegex(ValueError, "BULK_DOWNLOAD_TWO_FLAGS_REQUIRED"):
            B.run(Path(self.tmp.name), self.work, self.day, self.day,
                  list(B.ANCHORS), action="overlap", download=True,
                  allow_cache_mutation=False, xtdata=object(), emit=lambda _: None)
        self.assertFalse((self.work / "calibration").exists())

    def test_46_overlap_download_only_three_fixed_anchors(self):
        with self.assertRaisesRegex(ValueError, "BULK_CALIBRATION_SYMBOL_NOT_ALLOWED"):
            B.run(Path(self.tmp.name), self.work, self.day, self.day,
                  ["600000.SH"], action="overlap", download=True,
                  allow_cache_mutation=True, xtdata=object(), emit=lambda _: None)
        self.assertFalse((self.work / "calibration").exists())

    def test_47_paid_reference_sha_blocks_cache_mutation(self):
        class SDK:
            def download_history_data2(self, *args, **kwargs):
                raise AssertionError("NEVER_DOWNLOAD")
        with patch.object(B, "plan_purchased",
                          return_value={"paid_source_sha256": "wrong"}):
            with self.assertRaisesRegex(ValueError, "BULK_PAID_SEPTEMBER_SOURCE_SHA_CHANGED"):
                B.run(Path(self.tmp.name), self.work, self.day, self.day,
                      list(B.ANCHORS), action="overlap", download=True,
                      allow_cache_mutation=True, xtdata=SDK(), emit=lambda _: None)
        self.assertFalse((self.work / "calibration").exists())

    def test_48_sdk_missing_bulk_method_before_download_intent(self):
        paid = "f2ce503fa3b779f8f1364551b675f56c85c7693818258fb8262a6a5f164b6a53"
        with patch.object(B, "plan_purchased",
                          return_value={"paid_source_sha256": paid}):
            with self.assertRaisesRegex(ValueError, "BULK_QMT_BATCH_DOWNLOAD_API_MISSING"):
                B.run(Path(self.tmp.name), self.work, self.day, self.day,
                      list(B.ANCHORS), action="overlap", download=True,
                      allow_cache_mutation=True, xtdata=object(), emit=lambda _: None)
        self.assertFalse((self.work / "calibration").exists())

    def test_49_overlap_explicit_download_single_anchor_day_only(self):
        paid = "f2ce503fa3b779f8f1364551b675f56c85c7693818258fb8262a6a5f164b6a53"
        class SDK:
            def __init__(self):
                self.calls = []
            def download_history_data2(self, codes, **kwargs):
                self.calls.append((codes, kwargs))
        sdk = SDK()
        with patch.object(B, "plan_purchased",
                          return_value={"paid_source_sha256": paid}), \
             patch.object(B, "read_qmt", return_value={}):
            report = B.run(Path(self.tmp.name), self.work, self.day, self.day,
                           list(B.ANCHORS), action="overlap", download=True,
                           allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
        self.assertEqual(len(sdk.calls), 1)
        self.assertEqual(sdk.calls[0][0], list(B.ANCHORS))
        self.assertEqual(sdk.calls[0][1]["start_time"], "20260930")
        self.assertEqual(sdk.calls[0][1]["end_time"], "20260930")
        self.assertEqual(sdk.calls[0][1]["period"], "1m")
        self.assertEqual(report["status"], "BULK_OVERLAP_AFTER_ONE_TIME_CACHE_DOWNLOAD")
        self.assertEqual(report["measured_stocks"], 0)
        self.assertFalse(report["market_files_written"])
        self.assertFalse(report["purchased_241_append_authorized"])
        self.assertEqual(len(list((self.work / "calibration").glob("*.json"))), 1)

    def test_50_overlap_attempt_replay_blocked_before_redownload(self):
        paid = "f2ce503fa3b779f8f1364551b675f56c85c7693818258fb8262a6a5f164b6a53"
        class SDK:
            calls = 0
            def download_history_data2(self, *args, **kwargs):
                self.calls += 1
        sdk = SDK()
        with patch.object(B, "plan_purchased",
                          return_value={"paid_source_sha256": paid}), \
             patch.object(B, "read_qmt", return_value={}):
            args = (Path(self.tmp.name), self.work, self.day,
                    self.day, list(B.ANCHORS))
            B.run(*args, action="overlap", download=True,
                  allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
            with self.assertRaisesRegex(ValueError, "BULK_EXISTING_FILE_REVIEW"):
                B.run(*args, action="overlap", download=True,
                      allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
        self.assertEqual(sdk.calls, 1)

    def test_51_plain_overlap_does_not_write_download_intent(self):
        with patch.object(B, "read_qmt", return_value={}):
            outcome = B.run(Path(self.tmp.name), self.work, self.day, self.day,
                            list(B.ANCHORS), action="overlap",
                            xtdata=object(), emit=lambda _: None)
        self.assertEqual(outcome["status"], "BULK_OVERLAP_READONLY")
        self.assertFalse(outcome["QMT_history_download_called"])
        self.assertFalse((self.work / "calibration").exists())


    def test_52_stage_cache_reads_without_history_mutation(self):
        class SDK:
            def get_trading_dates(self, *a, **kw):
                return ["20261113"]
            def download_history_data2(self, *a, **kw):
                raise AssertionError("CACHE_READER_MUST_NOT_DOWNLOAD")
        sdk = SDK()
        with patch.object(B, "read_qmt", return_value={}):
            report = B.run(Path(self.tmp.name), self.work, self.day, self.day,
                           ["600000.SH"], action="stage-cache", xtdata=sdk,
                           emit=lambda _: None)
        self.assertEqual(report["outcomes"], 2)
        self.assertEqual(report["empty_shards"], 2)
        self.assertFalse(report["QMT_history_download_called"])
        self.assertFalse((self.work / "attempts").exists())
        self.assertFalse(report["market_files_written"])

    def test_53_once_attempt_blocks_retry_after_qmt_error(self):
        class SDK:
            calls = 0
            def get_trading_dates(self, *a, **kw):
                return ["20261113"]
            def download_history_data2(self, *a, **kw):
                self.calls += 1
                raise RuntimeError("SDK_INTERRUPTED_AFTER_CACHE_WRITE")
        sdk = SDK()
        arguments = (Path(self.tmp.name), self.work, self.day, self.day, ["600000.SH"])
        with self.assertRaisesRegex(RuntimeError, "SDK_INTERRUPTED"):
            B.run(*arguments, action="stage", download=True,
                  allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
        self.assertEqual(sdk.calls, 1)
        self.assertEqual(len(list((self.work / "attempts").glob("*.json"))), 1)
        with self.assertRaisesRegex(ValueError, "BULK_EXISTING_FILE_REVIEW"):
            B.run(*arguments, action="stage", download=True,
                  allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
        self.assertEqual(sdk.calls, 1)

    def test_54_stage_cache_cannot_request_download(self):
        with self.assertRaisesRegex(ValueError, "BULK_DOWNLOAD_TWO_FLAGS_REQUIRED"):
            B.run(Path(self.tmp.name), self.work, self.day, self.day,
                  ["600000.SH"], action="stage-cache", download=True,
                  allow_cache_mutation=True, xtdata=object(), emit=lambda _: None)

    def test_55_cache_replay_provides_stable_absence_receipt(self):
        class SDK:
            def get_trading_dates(self, *a, **kw):
                return ["20261113"]
        args = (Path(self.tmp.name), self.work, self.day, self.day, ["600000.SH"])
        with patch.object(B, "read_qmt", return_value={}):
            first = B.run(*args, action="stage-cache", xtdata=SDK(), emit=lambda _: None)
            second = B.run(*args, action="stage-cache", xtdata=SDK(), emit=lambda _: None)
        self.assertEqual(first["empty_shards"], 2)
        self.assertEqual(second["empty_shards"], 2)
        self.assertEqual(second["review_shards"], 0)


    def test_56_readonly_10054_calendar_retry_recovers_before_intent(self):
        class SDK:
            calls = 0
            history_calls = 0
            def get_trading_dates(self, *a, **kw):
                self.calls += 1
                if self.calls < 3:
                    raise RuntimeError('func:getTradingDatesByMarket, error:{ "error id" : 10054, "isNetError" : true }')
                return ["20261113"]
            def download_history_data2(self, *a, **kw):
                self.history_calls += 1
        sdk = SDK()
        with patch.object(B, "read_qmt", return_value={}), \
             patch.object(B.time_module, "sleep", return_value=None) as sleep:
            result = B.run(Path(self.tmp.name), self.work, self.day, self.day,
                           ["600000.SH"], action="stage", download=True,
                           allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
        self.assertEqual(sdk.calls, 3)
        self.assertEqual(sdk.history_calls, 2)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(result["outcomes"], 2)
        self.assertEqual(len(list((self.work / "attempts").glob("*.json"))), 1)

    def test_57_three_10054_calendar_failures_never_make_attempt(self):
        class SDK:
            calls = 0
            history_calls = 0
            def get_trading_dates(self, *a, **kw):
                self.calls += 1
                raise RuntimeError('func:getTradingDatesByMarket, error:{ "error id" : 10054, "isNetError" : true }')
            def download_history_data2(self, *a, **kw):
                self.history_calls += 1
        sdk = SDK()
        with patch.object(B.time_module, "sleep", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "10054"):
                B.run(Path(self.tmp.name), self.work, self.day, self.day,
                      ["600000.SH"], action="stage", download=True,
                      allow_cache_mutation=True, xtdata=sdk, emit=lambda _: None)
        self.assertEqual(sdk.calls, 3)
        self.assertEqual(sdk.history_calls, 0)
        self.assertFalse((self.work / "attempts").exists())


    def test_58_calendar_retry_module_does_not_shadow_datetime_time(self):
        from datetime import time as datetime_time
        self.assertIs(B.time, datetime_time)
        self.assertTrue(callable(B.time))
        self.assertEqual(B.time(0), datetime_time(0))
        self.assertTrue(hasattr(B.time_module, "sleep"))
        accepted, rejected = B.normalize_daily(
            Frame([{"time": "2026-11-13 00:00:00",
                    "open": 10.0, "high": 10.1, "low": 9.9,
                    "close": 10.0, "volume": 100.0,
                    "amount": 1000.0}]), "600000.SH", [self.day])
        self.assertEqual(set(accepted), {self.day})
        self.assertFalse(rejected)


if __name__ == "__main__":
    unittest.main()
