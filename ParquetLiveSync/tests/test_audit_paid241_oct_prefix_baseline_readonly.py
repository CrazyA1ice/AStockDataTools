#!/usr/bin/env python3
"""Synthetic-only old-ASOF 2026-10 early 241/240/partial source recovery."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import audit_paid241_oct_prefix_baseline_readonly as A
CN = timezone(timedelta(hours=8))
OLD = {
    ("2026-10-08", "BJ920000"),
    ("2026-10-09", "SH600000"),
    ("2026-10-12", "SZ000001"),
    ("2026-10-13", "SH688001"),
}


def row(day, sym, hour, minute):
    y,m,d = map(int, day.split("-"))
    return (int(datetime(y,m,d,hour,minute,tzinfo=CN).timestamp()*1000), sym)


def source(day, stock, begin=0, end=241):
    return [row(day,stock,*slot) for slot in A.I.GRID[begin:end]]


class Paid241OctPrefixTests(unittest.TestCase):
    def test_01_real_241_240_partial_and_no_rows_never_confused(self):
        records = (source("2026-10-08","BJ920000") +
                   source("2026-10-09","SH600000",begin=1) +
                   source("2026-10-12","SZ000001",end=200))
        r = A.census(iter(records), OLD)
        self.assertEqual(r["old_oct_early_240_stockdays"], 4)
        self.assertEqual(r["asof_source_full_241_stockdays"], 1)
        self.assertEqual(r["asof_source_full_240_stockdays"], 1)
        self.assertEqual(r["asof_source_incomplete_stockdays"], 1)
        self.assertEqual(r["asof_source_no_rows_stockdays"], 1)
        self.assertFalse(r["can_replace_original_month"])
        self.assertFalse(r["can_synthesize_missing_opening_from_old_240"])
        self.assertEqual(r["by_market"]["BJ"]["full_241"], 1)
        self.assertEqual(r["by_market"]["SH"]["full_240"], 1)

    def test_02_duplicate_source_241_key_is_visible_not_invented(self):
        rows = source("2026-10-08","BJ920000")
        r=A.census(iter(rows + rows[:1]), OLD)
        self.assertEqual(r["duplicate_existing_source_minute_keys"], 1)
        self.assertEqual(r["asof_source_full_241_stockdays"], 1)
        self.assertFalse(r["can_replace_original_month"])

    def test_03_unregistered_extra_source_not_counted_as_old_coverage(self):
        r=A.census(iter(source("2026-10-08","BJ920001")), OLD)
        self.assertEqual(r["extra_asof_stockdays_not_in_old_month"], 1)
        self.assertEqual(r["asof_source_full_241_stockdays"], 0)

    def test_04_extra_odd_minute_hard_reject(self):
        with self.assertRaisesRegex(ValueError,"OFF_GRID"):
            A.census([row("2026-10-08","BJ920000",12,1)],OLD)

    def test_05_nonminute_hard_reject(self):
        ts,sym=row("2026-10-08","BJ920000",9,30)
        with self.assertRaisesRegex(ValueError,"OFF_MINUTE"):
            A.census([(ts+1000,sym)],OLD)

    def test_06_cross_month_rows_not_used(self):
        r=A.census(source("2026-09-30","BJ920000"),OLD)
        self.assertEqual(r["asof_source_no_rows_stockdays"],4)
        self.assertFalse(r["source_rows_present_in_window"])

    def test_07_invalid_old_stockdays_hard_reject(self):
        with self.assertRaisesRegex(ValueError,"EXPECTED_KEYS_INVALID"):
            A.census([], {("2026-11-10","BJ920000")})

    def test_08_main_repo_source_must_be_explicit_original_and_signed(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError,"MAIN_REPO_DIRECTORY_INVALID"):
                A._validated_asof_manifest(Path(temp))
            main=Path(temp)/"AStockDataTools"
            main.mkdir()
            with self.assertRaisesRegex(ValueError,"REAL_MANIFEST_MISSING"):
                A._validated_asof_manifest(main)

    def test_09_no_download_or_production_apply_available(self):
        src=(HERE/"audit_paid241_oct_prefix_baseline_readonly.py").read_text(
            encoding="utf-8")
        self.assertNotIn("download_history_data(",src)
        self.assertNotIn("pq.write_table(",src)
        self.assertNotIn("os.replace(",src)
        self.assertNotIn('add_argument("--apply"',src)
        self.assertIn('"can_replace_original_month": False',src)


if __name__=="__main__":
    unittest.main()
