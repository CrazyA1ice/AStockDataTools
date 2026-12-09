from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_adjustment_value_pilot as A

class AdjustmentValueTests(unittest.TestCase):
    def test_exact_keys_sentinel_and_duplicates(self):
        rows=[{"s":"600519.SH","d":date(1900,1,1),"f":1.0},
              {"s":"SH600519","d":date(2025,6,1),"f":2.0},
              {"s":"600519.SH","d":date(2025,6,1),"f":2.1}]
        r=A.inspect_values(rows,["s","d","f"])
        self.assertEqual(r["key_review"]["distinct_keys"],2)
        self.assertEqual(r["key_review"]["duplicate_key_rows"],1)
        self.assertEqual(r["key_review"]["sentinel_date_rows"],1)
        self.assertEqual(r["field_profiles"]["f"]["exact_one"],1)
        self.assertEqual(r["selected_symbol_samples"]["SH600519"]["row_count"],3)

    def test_bare_code_never_guessed(self):
        r=A.inspect_values([{"s":"600519","d":date(2025,1,1),"f":1.}],["s","d","f"])
        self.assertIsNone(r["key_review"])
        self.assertEqual(r["explicit_security_fields"],[])

    def test_nonfinite_and_missing_factor_distinguished(self):
        r=A.inspect_values([{"f":v} for v in (None,float("nan"),float("inf"),-1.,0.,1.)],["f"])
        p=r["field_profiles"]["f"]
        self.assertEqual((p["nulls"],p["nonfinite_numeric"],p["negative"],p["zero"],p["positive"]),(1,2,1,1,1))
        self.assertEqual(A.scalar(float("nan")),"nan")

    def test_ambiguous_date_fields_not_mapped(self):
        r=A.inspect_values([{"s":"SH600519","d":date(2025,1,1),"asof":date(2026,1,1)}],["s","d","asof"])
        self.assertIsNone(r["key_review"])

if __name__=="__main__":unittest.main()
