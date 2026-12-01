#!/usr/bin/env python3
"""Synthetic read-only 240-vs-241 source inventory; no source or task changes."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import paid241_repair_inventory_readonly as I

CN = timezone(timedelta(hours=8))
STOCK = "SH600000"


def rows(day="2026-11-16", opening=True):
    year, month, d = map(int, day.split("-"))
    minute_grid = I.GRID if opening else I.GRID[1:]
    return [(int(datetime(year, month, d, hour, minute,
                          tzinfo=CN).timestamp() * 1000), STOCK)
            for hour, minute in minute_grid]


class Paid241InventoryTests(unittest.TestCase):
    def test_01_legacy_240_actual_grid_accepted_for_inventory_only(self):
        keys = I.stockday_counts_from_rows(rows(opening=False),
                                            "2026-11", old=True)
        self.assertEqual(keys, {("2026-11-16", STOCK)})

    def test_02_real_241_has_separate_opening(self):
        keys = I.stockday_counts_from_rows(rows(), "2026-11", old=False)
        self.assertEqual(keys, {("2026-11-16", STOCK)})

    def test_03_legacy_missing_0930_is_not_native_241(self):
        with self.assertRaisesRegex(ValueError, "PARTIAL_OR_MIXED"):
            I.stockday_counts_from_rows(rows(opening=False),
                                        "2026-11", old=False)

    def test_04_duplicate_stamp_does_not_count_as_241(self):
        with self.assertRaisesRegex(ValueError, "DUPLICATE_MINUTE"):
            I.stockday_counts_from_rows(rows() + rows()[:1],
                                        "2026-11", old=False)

    def test_05_0930_legacy_grid_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "PHYSICAL_GRID"):
            I.stockday_counts_from_rows(rows(), "2026-11", old=True)

    def test_06_cross_month_timestamp_rejected(self):
        with self.assertRaisesRegex(ValueError, "OUTSIDE_MONTH"):
            I.stockday_counts_from_rows(rows(), "2026-10", old=False)

    def test_07_missing_private_source_remains_missing(self):
        old = {("2026-11-13", STOCK), ("2026-11-16", STOCK)}
        pinned = {("2026-11-16", STOCK)}
        report = I.summary(old, pinned, set(), "2026-11",
                           "a"*64, "b"*64, 0)
        self.assertEqual(report["missing_real_241_stockdays"], 1)
        self.assertEqual(report["source_241_stockdays_union"], 1)
        self.assertEqual(report["daily_coverage"][0]["missing_stocks_first_12"],
                         [STOCK])
        self.assertFalse(report["physical_month_replacement_authorized"])
        self.assertFalse(report["paid_parquet_written"])

    def test_08_dual_source_is_unresolved_not_double_counted(self):
        old = {("2026-11-16", STOCK)}
        report = I.summary(old, set(old), set(old), "2026-11",
                           "a"*64, "b"*64, 2)
        self.assertEqual(report["source_241_stockdays_union"], 1)
        self.assertEqual(
            report["double_source_stockdays_require_value_comparison"], 1)
        self.assertFalse(report["cross_source_duplicate_values_reconciled"])
        self.assertFalse(report["physical_month_replacement_authorized"])

    def test_09_out_of_scope_source_stockday_not_promoted(self):
        old = {("2026-11-16", STOCK)}
        other = {("2026-10-14", STOCK)}
        report = I.summary(old, other, set(), "2026-11",
                           "a"*64, "b"*64, 1)
        self.assertEqual(report["missing_real_241_stockdays"], 1)
        self.assertEqual(report["pinned_241_candidate_stockdays"], 0)

    def test_10_wrong_month_legacy_set_is_hard_fail(self):
        with self.assertRaisesRegex(ValueError, "WRONG_MONTH"):
            I.summary({("2026-10-14", STOCK)}, set(), set(),
                      "2026-11", "a"*64, "b"*64, 0)

    def test_11_early_october_is_never_claimed_restored_without_evidence(self):
        old = {("2026-10-09", STOCK), ("2026-10-14", STOCK)}
        report = I.summary(old, {("2026-10-14", STOCK)}, set(),
                           "2026-10", "a"*64, "b"*64, 0)
        self.assertEqual(report["missing_real_241_stockdays"], 1)
        self.assertEqual(
            report["unreviewed_2026_10_early_baseline_stockdays_not_counted"], 1)

    def test_12_missing_real_241_by_market_stays_visible(self):
        old = {("2026-10-08", "BJ920000"),
               ("2026-10-08", "SH600000"),
               ("2026-10-08", "SZ000001")}
        covered = {("2026-10-08", "SH600000")}
        report = I.summary(old, covered, set(), "2026-10",
                           "a"*64, "b"*64, 0)
        self.assertEqual(report["missing_241_stockdays_by_market"],
                         {"BJ": 1, "SZ": 1})
        self.assertEqual(report["covered_241_stockdays_by_market"],
                         {"SH": 1})
        self.assertEqual(report["daily_coverage"][0]["missing_by_market"],
                         {"BJ": 1, "SZ": 1})
        self.assertFalse(report["physical_month_replacement_authorized"])

    def test_13_unknown_stock_exchange_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "INVALID_LEGACY_SYMBOL_CATEGORY"):
            I.summary({("2026-11-16", "XX600000")}, set(), set(),
                      "2026-11", "a"*64, "b"*64, 0)

    def test_14_readonly_contract_has_no_apply_or_promotion(self):
        src = (HERE / "paid241_repair_inventory_readonly.py").read_text(
            encoding="utf-8")
        self.assertNotIn("download_history_data(", src)
        self.assertNotIn("os.replace(", src)
        self.assertNotIn("Register-ScheduledTask", src)
        self.assertNotIn('add_argument("--apply"', src)
        self.assertIn('"physical_month_replacement_authorized": False', src)


if __name__ == "__main__":
    unittest.main()
