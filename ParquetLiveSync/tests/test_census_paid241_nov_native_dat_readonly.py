"""Synthetic, physical temp-DAT tests of bounded multi-stock native clock census."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import census_paid241_nov_native_dat_readonly as M
import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N
import qmt_1m_pipeline as P


class FakeStockFrame:
    def __init__(self, rows):
        self.rows = rows
        self.columns = (*N.FIELDS, "time")

    def iterrows(self):
        for i, row in enumerate(self.rows):
            yield i, {"time": row["ts"], **{k: row[k] for k in N.FIELDS}}


def rows(day, *, omit=0):
    out = []
    for hour, minute in sorted(P.GRID)[omit:]:
        dt = datetime(day.year, day.month, day.day, hour, minute,
                      tzinfo=N.CN)
        out.append({
            "ts": int(dt.timestamp()*1000), "open": 10.,
            "high": 10.2, "low": 9.8, "close": 10.,
            "volume": 2., "amount": 200.,
        })
    return out


class NativeBatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for market in ("SH", "SZ"):
            (self.root / market / "60").mkdir(parents=True)
        self.codes = ("600000.SH", "688001.SH", "000001.SZ")
        self.bars = {}
        for code in self.codes:
            market = code[-2:]
            file = self.root / market / "60" / (code[:6] + ".DAT")
            file.write_bytes(b"original-untouched-native-QMT-fixture")
            self.bars[code] = rows(A.DAYS[0], omit=72) + rows(A.DAYS[1])

    def reader(self, **kw):
        code = kw["stock_list"][0]
        self.assertEqual(kw["field_list"], list(N.FIELDS)+["time"])
        self.assertEqual(kw["period"], "1m")
        self.assertFalse(kw["fill_data"])
        self.assertEqual(kw["start_time"], "20261113000000")
        self.assertEqual(kw["end_time"], "20261125235959")
        self.assertEqual(kw["data_dir"], str(self.root))
        return {code: FakeStockFrame(self.bars[code])}

    def execute(self, *, limit=0, reader=None, detail=3):
        lines = []
        report = M.run(self.root, max_stocks=limit,
                       reader=reader or self.reader, detail_limit=detail,
                       progress=lines.append)
        self.assertEqual(len(lines), 1)
        self.assertIn("QMT_PAID241_NATIVE_BATCH_READONLY_SUMMARY", lines[0])
        return report

    def test_01_inventory_exact_3_and_both_exchange_folders(self):
        files, market = M._source_inventory(self.root)
        self.assertEqual(len(files), 3)
        self.assertEqual(market, {"SH": 2, "SZ": 1})
        self.assertEqual(set(files), set(self.codes))

    def test_02_three_anchor_native_stocks_have_169_suffix_plus_241(self):
        report = self.execute()
        self.assertEqual(report["stock_count_checked"], 3)
        self.assertEqual(report["per_date_clock_status"]["2026-11-13"][
            "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED"], 3)
        self.assertEqual(report["per_date_clock_status"]["2026-11-16"][
            "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED"], 3)
        self.assertEqual(len(report["sample_details"]), 3)
        self.assertFalse(report["production_month_replacement_authorized"])
        self.assertFalse(report["all_existing_legacy_240_stock_days_covered"])
        self.assertFalse(report["QMT_download_called"])

    def test_03_safe_even_spread_keeps_sh_and_sz_plus_anchors(self):
        for market, count in (("SH", 60), ("SZ", 60)):
            for i in range(count):
                code = "%06d" % (100000+i)
                (self.root / market / "60" / (code+".DAT")).write_bytes(b"test")
        files, _ = M._source_inventory(self.root)
        chosen = M.select_codes(files, 30)
        self.assertEqual(len(chosen), 30)
        self.assertTrue(set(self.codes).issubset(chosen))
        self.assertTrue(any(code.endswith(".SH") for code in chosen))
        self.assertTrue(any(code.endswith(".SZ") for code in chosen))

    def test_04_limit_zero_selects_all_existing_sources(self):
        files, _ = M._source_inventory(self.root)
        self.assertEqual(M.select_codes(files, 0), sorted(self.codes))
        self.assertEqual(M.select_codes(files, 30), sorted(self.codes))

    def test_05_reject_boolean_or_negative_sampling_size(self):
        files, _ = M._source_inventory(self.root)
        for bad in (-1, True, M.MAX_STOCKS+1):
            with self.assertRaisesRegex(ValueError, "LIMIT_INVALID"):
                M.select_codes(files, bad)

    def test_06_duplicate_basename_and_market_suffix_is_ambiguous(self):
        (self.root / "SH" / "60" / "600000.SH.DAT").write_bytes(b"dup")
        with self.assertRaisesRegex(ValueError, "DUPLICATE"):
            M._source_inventory(self.root)

    def test_07_bad_dat_market_suffix_rejected(self):
        (self.root / "SH" / "60" / "100005.SZ.DAT").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "UNRECOGNIZED"):
            M._source_inventory(self.root)

    def test_08_missing_one_min_folder_is_hard_failure(self):
        empty = self.root / "SZ" / "60"
        for file in empty.iterdir():
            file.unlink()
        empty.rmdir()
        with self.assertRaisesRegex(ValueError, "ONE_MIN_FOLDER_INVALID"):
            M._source_inventory(self.root)

    def test_09_generic_vendor_exception_reported_not_as_no_rows(self):
        def failed(**kw):
            raise Exception("private source-path C:/customers/")
        report = self.execute(reader=failed)
        self.assertEqual(report["stocks_by_read_status"],
                         {"NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED": 3})
        for result in report["per_date_clock_status"].values():
            self.assertEqual(result["NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED"],3)
            self.assertNotIn("NATIVE_LOCAL_NO_ROWS_FOR_DATE",result)

    def test_10_source_sha_changed_during_sdk_read_hard_fails(self):
        path = self.root/"SH"/"60"/"600000.DAT"
        def malicious(**kw):
            path.write_bytes(b"modification mid-read")
            return self.reader(**kw)
        with self.assertRaisesRegex(ValueError, "MUTATED_DURING_INSPECTION"):
            M.run(self.root,max_stocks=0,reader=malicious,progress=lambda _:None)

    def test_11_invalid_volume_amount_not_downgraded_to_sdk_error(self):
        self.bars["600000.SH"][0]["amount"] = 0.
        with self.assertRaisesRegex(ValueError, "VOLUME_AMOUNT_UNPAIRED"):
            M.run(self.root,max_stocks=0,reader=self.reader,progress=lambda _:None)

    def test_12_out_of_window_sdk_row_never_counts_as_241(self):
        invalid = rows(A.DAYS[0])
        invalid[0]["ts"] -= 86400000
        self.bars["600000.SH"] = invalid
        with self.assertRaisesRegex(ValueError, "SDK_WINDOW_DRIFT"):
            M.run(self.root,max_stocks=0,reader=self.reader,progress=lambda _:None)

    def test_13_missing_day_but_valid_sdk_shape_is_zero_rows(self):
        self.bars["600000.SH"] = rows(A.DAYS[1])
        report = self.execute()
        self.assertEqual(report["per_date_clock_status"]["2026-11-13"][
            "NATIVE_LOCAL_NO_ROWS_FOR_DATE"], 1)

    def test_14_no_source_market_values_logged(self):
        captured = []
        r = M.run(self.root,max_stocks=1,reader=self.reader,
                  detail_limit=1,progress=captured.append)
        self.assertEqual(len(captured),1)
        self.assertNotIn('"open":',captured[0])
        self.assertNotIn('"amount":',captured[0])
        self.assertFalse(r["market_files_written"])

    def test_15_unsupported_sdk_shape_does_not_certify_no_date_rows(self):
        report = self.execute(reader=lambda **kw: {"unknown": object()})
        self.assertEqual(report["stocks_by_read_status"],
                         {"NATIVE_LOCAL_UNSUPPORTED_SDK_SHAPE": 3})
        self.assertFalse(report["all_stock_241_month_source_certified"])

    def test_16_filename_variant_code_dot_exchange_is_accepted(self):
        original = self.root / "SH" / "60" / "600000.DAT"
        original.rename(original.with_name("600000.SH.DAT"))
        report = self.execute()
        self.assertEqual(report["stock_count_checked"],3)

    def test_17_source_symlink_is_rejected_if_supported(self):
        link = self.root / "SH" / "60" / "601234.DAT"
        try:
            link.symlink_to(self.root / "SH" / "60" / "600000.DAT")
        except (NotImplementedError,OSError):
            self.skipTest("symlink creation unavailable")
        with self.assertRaisesRegex(ValueError, "LINKED_OR_NONFILE_SOURCE"):
            M._source_inventory(self.root)

    def test_18_empty_detail_limit_remains_aggregated(self):
        report = self.execute(detail=0)
        self.assertEqual(report["sample_details"],[])
        self.assertEqual(report["stock_count_checked"],3)

    def test_19_empty_sdk_frame_not_claimed_as_valid_date(self):
        self.bars["600000.SH"]=[]
        report=self.execute()
        self.assertEqual(report["per_date_clock_status"]["2026-11-13"][
            "NATIVE_LOCAL_NO_ROWS_FOR_DATE"],1)


    def test_20_ledger_callback_receives_only_sha_verified_stock_results(self):
        seen = {}
        def observed(code, item):
            self.assertTrue(item["source_sha_verified_before_after"])
            self.assertFalse(item["all_stock_241_month_source_certified"])
            seen[code] = item
        report = M.run(self.root,max_stocks=0,reader=self.reader,
                       on_stock=observed,detail_limit=0,
                       progress=lambda _:None)
        self.assertEqual(set(seen), set(self.codes))
        self.assertEqual(len(seen), report["stock_count_checked"])
        self.assertEqual([x["day"] for x in seen["600000.SH"]["days"]],
                         [d.isoformat() for d in A.DAYS])
        self.assertFalse(report["production_month_replacement_authorized"])

    def test_21_in_memory_callback_failure_aborts_without_source_writes(self):
        original = self.root / "SH" / "60" / "600000.DAT"
        content = original.read_bytes()
        def fail_ledger(code, item):
            raise ValueError("synthetic-ledger-mismatch")
        with self.assertRaisesRegex(ValueError,"synthetic-ledger-mismatch"):
            M.run(self.root,max_stocks=0,reader=self.reader,
                  on_stock=fail_ledger,progress=lambda _:None)
        self.assertEqual(original.read_bytes(), content)


    def test_22_one_zero_byte_dat_is_unverifiable_and_does_not_abort_others(self):
        bad = self.root / "SH" / "60" / "600000.DAT"
        bad.write_bytes(b"")
        queried = []
        def fetch(**kw):
            queried.append(kw["stock_list"][0])
            return self.reader(**kw)
        report = self.execute(reader=fetch)
        self.assertEqual(report["stocks_by_read_status"][
            "NATIVE_DAT_INITIAL_SHA_UNVERIFIABLE"], 1)
        self.assertEqual(report["stocks_by_read_status"][
            "LOCAL_CLOCK_CENSUS_FINISHED_NOT_ADMITTED"], 2)
        self.assertNotIn("600000.SH", queried)
        self.assertEqual(report["per_date_clock_status"]["2026-11-13"][
            "NATIVE_DAT_INITIAL_SHA_UNVERIFIABLE"], 1)
        self.assertFalse(report["all_existing_legacy_240_stock_days_covered"])


if __name__=="__main__":
    unittest.main()
