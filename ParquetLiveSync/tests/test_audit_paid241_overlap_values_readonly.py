#!/usr/bin/env python3
"""No-I/O 241-vs-241 independent-source value mismatch and safety regression."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
import math

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import audit_paid241_overlap_values_readonly as A

CN = timezone(timedelta(hours=8))
DAY = "2026-11-09"
STOCK = "SH600000"


def sample(day=DAY, stock=STOCK):
    y, m, d = map(int, day.split("-"))
    result = []
    for hour, minute in A.I.GRID:
        dt = datetime(y, m, d, hour, minute, tzinfo=CN)
        result.append({"ts": int(dt.timestamp() * 1000), "symbol": stock,
                       "open": 10., "high": 10.2, "low": 9.8, "close": 10.1,
                       "volume": 200., "amount": 2000.})
    return result


class TwoSourceValuesTests(unittest.TestCase):
    def test_01_exact_241_aligned(self):
        self.assertEqual(A.compare(STOCK, DAY, sample(), sample()),
                         {name: 0 for name in A.FIELDS})

    def test_02_real_0930_amount_discrepancy_not_ignored(self):
        a, b = sample(), sample()
        b[0]["amount"] += 22.
        defects = A.compare(STOCK, DAY, a, b)
        self.assertEqual(defects["amount"], 1)
        self.assertEqual(sum(defects.values()), 1)

    def test_03_midday_volume_discrepancy_counted(self):
        a, b = sample(), sample()
        b[107]["volume"] += 50
        self.assertEqual(A.compare(STOCK, DAY, a, b)["volume"], 1)

    def test_04_price_tolerance_is_strict_but_roundoff_safe(self):
        a, b = sample(), sample()
        b[0]["close"] += 1e-9
        self.assertFalse(any(A.compare(STOCK, DAY, a, b).values()))
        b[0]["close"] += .002
        self.assertEqual(A.compare(STOCK, DAY, a, b)["close"], 1)

    def test_05_legacy_240_can_never_be_used_as_native_source(self):
        with self.assertRaisesRegex(ValueError, "INCOMPLETE_241"):
            A.compare(STOCK, DAY, sample()[1:], sample())

    def test_06_0930_shift_cannot_pass(self):
        a, b = sample(), sample()
        b[0]["ts"] += 60000
        with self.assertRaisesRegex(ValueError, "TIMESTAMP_SYMBOL_GRID"):
            A.compare(STOCK, DAY, a, b)

    def test_07_mixed_stock_cannot_pass(self):
        a, b = sample(), sample()
        b[88]["symbol"] = "SZ000001"
        with self.assertRaisesRegex(ValueError, "TIMESTAMP_SYMBOL_GRID"):
            A.compare(STOCK, DAY, a, b)

    def test_08_nonfinite_must_fail(self):
        a, b = sample(), sample()
        b[88]["volume"] = math.nan
        with self.assertRaisesRegex(ValueError, "NONFINITE"):
            A.compare(STOCK, DAY, a, b)

    def test_09_nonprice_output_contract(self):
        source=(HERE/"audit_paid241_overlap_values_readonly.py").read_text(encoding="utf-8")
        self.assertNotIn('add_argument("--apply"', source)
        self.assertNotIn("download_history_data(", source)
        self.assertNotIn("pq.write_table(", source)
        self.assertNotIn("os.replace(", source)
        self.assertIn('"physical_month_replacement_authorized": False', source)
        self.assertIn('"market_files_written": False', source)

    def test_10_per_stock_overlap_limit_cannot_hide_other_anchor(self):
        first = {"2026-10-14": 1, "2026-10-15": 2,
                 "2026-10-16": 3}
        second = {"2026-10-14": 99, "2026-10-16": 99}
        self.assertEqual(A.select_overlap_dates(first, second, 1),
                         ["2026-10-14"])
        self.assertEqual(A.select_overlap_dates(first, second, 0),
                         ["2026-10-14", "2026-10-16"])
        # run() calls the selection separately for each input stock,
        # rather than allowing the first SH stock to consume a month quota.

    def test_11_invalid_negative_pilot_limit_rejected(self):
        with self.assertRaisesRegex(ValueError, "INVALID_LIMIT"):
            A.select_overlap_dates({"2026-10-14": 1}, {}, -1)

    def test_12_complete_241_extra_row_not_accepted(self):
        with self.assertRaisesRegex(ValueError, "INCOMPLETE_241"):
            A.compare(STOCK, DAY, sample()+sample()[:1], sample())


if __name__ == "__main__":
    unittest.main()
