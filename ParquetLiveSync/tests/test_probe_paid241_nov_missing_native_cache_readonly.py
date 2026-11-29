"""Read-only QMT Nov13..25 cache gate: strictly synthetic DAT+SDK fixtures."""
from __future__ import annotations

from contextlib import redirect_stdout
from datetime import date, datetime
from io import StringIO
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import probe_paid241_nov_missing_native_cache_readonly as M
import qmt_local_dat_241_native_readonly as N
import qmt_1m_pipeline as P


class StockFrame:
    def __init__(self, rows):
        self.rows = rows
        self.columns = list(N.FIELDS) + ["time"]

    def iterrows(self):
        for index, row in enumerate(self.rows):
            yield index, {"time": row["ts"],
                          **{field: row[field] for field in N.FIELDS}}


def raw(day, *, include_open=True):
    bars = []
    for hour, minute in sorted(P.GRID):
        if not include_open and (hour, minute) == (9, 30):
            continue
        time = datetime(day.year, day.month, day.day, hour, minute,
                        tzinfo=N.CN)
        bars.append({
            "ts": int(time.timestamp() * 1000),
            "open": 10., "high": 10.2, "low": 9.8, "close": 10.,
            "volume": 2., "amount": 200.,
        })
    return bars


class NineDayNativeLocalTests(unittest.TestCase):
    def setUp(self):
        f = tempfile.TemporaryDirectory()
        self.addCleanup(f.cleanup)
        self.root = Path(f.name)
        self.day = M.DAYS[0]
        self.code = "600000.SH"
        self.source = N.path_for(self.root, self.code)
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"untouched test fixture original DAT")
        self.captured = []

    def read(self, bars):
        def fetch(**kw):
            self.assertEqual(kw["stock_list"], [self.code])
            self.assertEqual(kw["period"], "1m")
            self.assertEqual(kw["data_dir"], str(self.root))
            self.assertEqual(kw["start_time"], "20261113000000")
            self.assertEqual(kw["end_time"], "20261113235959")
            self.assertEqual(kw["field_list"], list(N.FIELDS) + ["time"])
            self.assertEqual(kw["count"], -1)
            self.assertEqual(kw["dividend_type"], "none")
            self.assertFalse(kw["fill_data"])
            return {self.code: StockFrame(bars)}
        return fetch

    def execute(self, bars, *, days=None, reader=None):
        return M.run(self.root, codes=(self.code,),
                     days=days or (self.day,),
                     reader=reader or self.read(bars),
                     emit=self.captured.append)

    def test_01_exact_241_separate_open_is_candidate_grid_only(self):
        output = self.execute(raw(self.day))
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["full_241_grid_date_count"], 1)
        self.assertEqual(item["dates"][0]["grid_status"],
                         "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED")
        self.assertTrue(item["dates"][0]["separate_0930"])
        self.assertFalse(item["dates"][0]["date_market_241_admission_certified"])
        self.assertFalse(output["migration_apply_authorized"])
        self.assertEqual(self.source.read_bytes(),
                         b"untouched test fixture original DAT")

    def test_02_old_240_missing_0930_remains_uncertified(self):
        self.execute(raw(self.day, include_open=False))
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["dates"][0]["bars"], 240)
        self.assertEqual(item["dates"][0]["grid_status"],
                         "NATIVE_LOCAL_240_NO_SEPARATE_0930")
        self.assertFalse(item["dates"][0]["separate_0930"])

    def test_03_239_partial_grid_not_certified(self):
        self.execute(raw(self.day)[2:])
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["dates"][0]["grid_status"],
                         "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED")

    def test_04_empty_day_is_not_241(self):
        self.execute([])
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["dates"][0]["grid_status"],
                         "NATIVE_LOCAL_NO_ROWS_FOR_DATE")

    def test_05_sdk_error_not_equivalent_to_missing_bars(self):
        self.execute([], reader=lambda **_: (_ for _ in ()).throw(
            RuntimeError("private C:/secrets")))
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["status"],
                         "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED")
        self.assertEqual(item["dates"], [])
        self.assertNotIn("secrets", self.captured[0])

    def test_06_original_dat_mutation_between_sha_checks_fails(self):
        def malicious(**kwargs):
            self.source.write_bytes(b"changed DAT")
            return {self.code: StockFrame(raw(self.day))}
        with self.assertRaisesRegex(ValueError, "DAT_CHANGED_DURING_READ"):
            self.execute([], reader=malicious)

    def test_07_absent_dat_never_invokes_sdk(self):
        self.source.unlink()
        result = self.execute([], reader=lambda **_: self.fail("sdk invoked"))
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["status"], "NATIVE_LOCAL_DAT_MISSING_NOT_CERTIFIED")
        self.assertEqual(result["stocks_probed"], 1)

    def test_08_only_verified_missing_november_dates_are_allowed(self):
        with self.assertRaisesRegex(ValueError, "DATES_INVALID"):
            M.run(self.root, codes=(self.code,), days=(date(2026, 11, 12),),
                  reader=self.read([]), emit=lambda _: None)

    def test_09_traded_open_with_unpaired_amount_is_rejected(self):
        bars = raw(self.day)
        bars[0]["amount"] = 0.
        with self.assertRaisesRegex(ValueError, "UNPAIRED_TURNOVER"):
            self.execute(bars)

    def test_10_bad_ohlc_or_duplicate_source_is_not_241_coverage(self):
        bars = raw(self.day)
        bars[0]["high"] = 1.
        self.execute(bars)
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["status"],
                         "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED")
        self.assertEqual(item["dates"], [])

    def test_11_241_date_count_is_strict_on_all_nine_days(self):
        with patch.object(M, "classify", wraps=M.classify) as classifier:
            dates = (M.DAYS[0], M.DAYS[1])
            observations = raw(dates[0]) + raw(dates[1], include_open=False)
            output = M.run(self.root, codes=(self.code,), days=dates,
                           reader=lambda **kw: {self.code: StockFrame(observations)},
                           emit=self.captured.append)
        self.assertEqual(classifier.call_count, 2)
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["full_241_grid_date_count"], 1)
        self.assertEqual([r["bars"] for r in item["dates"]], [241, 240])
        self.assertFalse(output["migration_apply_authorized"])

    def test_12a_unsupported_sdk_shape_not_claimed_as_empty_date(self):
        self.execute([], reader=lambda **_: {"unknown": object()})
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(
            item["status"], "NATIVE_LOCAL_UNSUPPORTED_SDK_RETURN_NOT_CERTIFIED")
        self.assertEqual(item["dates"], [])

    def test_12b_native_dat_symbol_qualified_filename_variant(self):
        alternate = self.source.with_name(self.code + ".DAT")
        self.source.rename(alternate)
        self.execute(raw(self.day))
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["full_241_grid_date_count"], 1)
        self.assertTrue(alternate.is_file())

    def test_12c_two_native_dat_variants_ambiguous_and_rejected(self):
        alternate = self.source.with_name(self.code + ".DAT")
        alternate.write_bytes(b"another native file")
        with self.assertRaisesRegex(ValueError, "DUPLICATE_DAT_VARIANTS"):
            self.execute(raw(self.day))

    def test_12_source_symlink_is_never_read(self):
        with patch.object(Path, "is_symlink", autospec=True,
                          side_effect=lambda target: target == self.source):
            result = self.execute([], reader=lambda **kw: self.fail("sdk read"))
        item = json.loads(self.captured[0].split("=", 1)[1])
        self.assertEqual(item["status"], "NATIVE_LOCAL_DAT_MISSING_NOT_CERTIFIED")
        self.assertFalse(result["migration_apply_authorized"])


    def test_13_cli_failure_has_only_whitelisted_classification(self):
        output = StringIO()
        with patch.object(M, "run", side_effect=ValueError(
                "QMT_NATIVE_READONLY_XTQUANT_UNAVAILABLE")):
            with redirect_stdout(output):
                rc = M.main(["--data-dir", "D:/private/local/datadir"])
        report = json.loads(output.getvalue())
        self.assertEqual(rc, 3)
        self.assertEqual(report["failure_code"],
                         "QMT_NATIVE_READONLY_XTQUANT_UNAVAILABLE")
        self.assertNotIn("D:/private", output.getvalue())
        self.assertFalse(report["migration_apply_authorized"])

    def test_14_unknown_sdk_text_hidden_by_allowlist(self):
        secret = "D:/private/stock_600000.SH_trade_price_10.5"
        self.assertEqual(M.safe_error(ValueError(secret)),
                         "QMT_NATIVE_READONLY_UNKNOWN_ERROR_REVIEW_REQUIRED")
        self.assertEqual(M.safe_error(RuntimeError(secret)),
                         "QMT_NATIVE_READONLY_UNKNOWN_ERROR_REVIEW_REQUIRED")


    def test_15_generic_sdk_exception_is_not_missing_native_rows(self):
        trace = {}
        logs = []
        result = M.run(self.root, codes=(self.code,), days=(self.day,),
                       reader=lambda **_: (_ for _ in ()).throw(
                           Exception("private C:/secret/vendor.log")),
                       emit=logs.append, diagnostic=trace)
        record = json.loads(logs[0].split("=", 1)[1])
        self.assertEqual(record["status"],
                         "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED")
        self.assertEqual(record["dates"], [])
        self.assertEqual(trace["failed_stage"], "REPORT_OUTPUT")
        self.assertEqual(trace["anchor_index"], 1)
        self.assertNotIn("secret", "".join(logs))
        self.assertFalse(result["migration_apply_authorized"])
        self.assertEqual(
            result["source_status_counts"],
            {"NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED": 1})

    def test_16_generic_xtquant_import_exception_is_safe_classified(self):
        original_import = __import__
        def fail_vendor_import(name, *args, **kwargs):
            if name == "xtquant":
                raise Exception("private C:/secrets/xtquant-dll")
            return original_import(name, *args, **kwargs)
        trace = {}
        with patch("builtins.__import__", side_effect=fail_vendor_import):
            with self.assertRaisesRegex(
                    ValueError, "QMT_NATIVE_READONLY_XTQUANT_IMPORT_FAILED"):
                M.run(self.root, codes=(self.code,), days=(self.day,),
                      diagnostic=trace, emit=lambda _: None)
        self.assertEqual(trace["failed_stage"], "XTQUANT_IMPORT")
        self.assertEqual(trace["anchor_index"], 0)
        self.assertEqual(M.safe_error(ValueError(
            "QMT_NATIVE_READONLY_XTQUANT_IMPORT_FAILED")),
            "QMT_NATIVE_READONLY_XTQUANT_IMPORT_FAILED")

    def test_17_generic_pre_read_fingerprint_exception_gets_sha_phase(self):
        trace = {}
        with patch.object(M.N, "fingerprint",
                          side_effect=Exception("C:/private/reader-cache")):
            with self.assertRaisesRegex(Exception, "reader-cache"):
                M.run(self.root, codes=(self.code,), days=(self.day,),
                      reader=self.read(raw(self.day)),
                      diagnostic=trace, emit=lambda _: None)
        self.assertEqual(trace["failed_stage"], "SOURCE_SHA_BEFORE")
        self.assertEqual(trace["anchor_index"], 1)

    def test_18_generic_post_read_fingerprint_exception_gets_sha_phase(self):
        trace = {}
        real = N.fingerprint(self.source)
        with patch.object(M.N, "fingerprint",
                          side_effect=[real, Exception("private posthash")]):
            with self.assertRaisesRegex(Exception, "posthash"):
                M.run(self.root, codes=(self.code,), days=(self.day,),
                      reader=self.read(raw(self.day)),
                      diagnostic=trace, emit=lambda _: None)
        self.assertEqual(trace["failed_stage"], "SOURCE_SHA_AFTER")

    def test_19_input_failure_diagnostic_not_leak_paths_or_prices(self):
        output = StringIO()
        private_path = "C:/private/qmt/600000.SH_10.5"
        def fault(root, *, diagnostic):
            diagnostic["failed_stage"] = "SOURCE_SHA_BEFORE"
            diagnostic["anchor_index"] = 2
            raise Exception(private_path)
        with patch.object(M, "run", side_effect=fault):
            with redirect_stdout(output):
                rc = M.main(["--data-dir", "C:/private/qmt"])
        info = json.loads(output.getvalue())
        self.assertEqual(rc, 3)
        self.assertEqual(info["failed_stage"], "SOURCE_SHA_BEFORE")
        self.assertEqual(info["anchor_index"], 2)
        self.assertEqual(info["failure_code"],
                         "QMT_NATIVE_READONLY_UNKNOWN_ERROR_REVIEW_REQUIRED")
        self.assertNotIn(private_path, output.getvalue())
        self.assertNotIn("600000.SH", output.getvalue())

    def test_20_unpaired_turnover_phase_not_overwritten_by_post_hash(self):
        trace = {}
        rows = raw(self.day)
        rows[0]["amount"] = 0.
        with self.assertRaisesRegex(ValueError, "UNPAIRED_TURNOVER"):
            M.run(self.root, codes=(self.code,), days=(self.day,),
                  reader=self.read(rows), diagnostic=trace,
                  emit=lambda _: None)
        self.assertEqual(trace["failed_stage"], "SDK_RETURN_NORMALIZATION")
        self.assertEqual(trace["anchor_index"], 1)


    def test_21_169_native_suffix_pinpoints_exact_72_missing_opening_bars(self):
        source = raw(self.day)
        self.assertEqual(len(source), 241)
        self.execute(source[72:])
        entry = json.loads(self.captured[0].split("=", 1)[1])["dates"][0]
        self.assertEqual(entry["bars"], 169)
        self.assertEqual(entry["first_minute_label"], "10:42")
        self.assertEqual(entry["last_minute_label"], "15:00")
        self.assertEqual(entry["missing_official_grid_bars"], 72)
        self.assertEqual(entry["missing_official_grid_intervals"],
                         [{"start": "09:30", "end": "10:41", "count": 72}])
        self.assertTrue(entry["observed_grid_is_strict_suffix"])
        self.assertFalse(entry["date_market_241_admission_certified"])

    def test_22_169_native_prefix_does_not_pass_suffix_truncation_check(self):
        self.execute(raw(self.day)[:169])
        entry = json.loads(self.captured[0].split("=", 1)[1])["dates"][0]
        self.assertEqual(entry["bars"], 169)
        self.assertEqual(entry["missing_official_grid_bars"], 72)
        self.assertFalse(entry["observed_grid_is_strict_suffix"])
        self.assertFalse(entry["date_market_241_admission_certified"])

    def test_23_missing_bars_on_both_sides_of_lunch_are_separate_intervals(self):
        sample = raw(self.day)
        selected = [r for r in sample
                    if datetime.fromtimestamp(r["ts"] / 1000, N.CN).strftime(
                        "%H:%M") not in ("11:30", "13:01")]
        self.execute(selected)
        entry = json.loads(self.captured[0].split("=", 1)[1])["dates"][0]
        self.assertEqual(entry["missing_official_grid_intervals"],
                         [{"start": "11:30", "end": "11:30", "count": 1},
                          {"start": "13:01", "end": "13:01", "count": 1}])
        self.assertEqual(entry["missing_interval_total"], 2)
        self.assertFalse(entry["observed_grid_is_strict_suffix"])

    def test_24_full_day_has_no_missing_or_offgrid_labels(self):
        self.execute(raw(self.day))
        entry = json.loads(self.captured[0].split("=", 1)[1])["dates"][0]
        self.assertEqual(entry["first_minute_label"], "09:30")
        self.assertEqual(entry["last_minute_label"], "15:00")
        self.assertEqual(entry["missing_official_grid_bars"], 0)
        self.assertEqual(entry["missing_official_grid_intervals"], [])
        self.assertEqual(entry["offgrid_bars"], 0)
        self.assertFalse(entry["observed_grid_is_strict_suffix"])

    def test_25_empty_day_expresses_both_sessions_as_missing_but_not_truncated(self):
        self.execute([])
        entry = json.loads(self.captured[0].split("=", 1)[1])["dates"][0]
        self.assertEqual(entry["missing_official_grid_bars"], 241)
        self.assertEqual(entry["missing_interval_total"], 2)
        self.assertIsNone(entry["first_minute_label"])
        self.assertIsNone(entry["last_minute_label"])
        self.assertFalse(entry["observed_grid_is_strict_suffix"])

    def test_26_extra_offgrid_minute_does_not_claim_valid_241(self):
        source = raw(self.day)
        extra = dict(source[0])
        extra["ts"] -= 60_000
        self.execute([extra] + source)
        entry = json.loads(self.captured[0].split("=", 1)[1])["dates"][0]
        self.assertEqual(entry["offgrid_bars"], 1)
        self.assertEqual(entry["grid_status"],
                         "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED")
        self.assertFalse(entry["date_market_241_admission_certified"])


if __name__ == "__main__":
    unittest.main()
