"""Exact-shaped regression for SZ300462 2026-12-10; synthetic intraday path."""
from datetime import date,datetime
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import update_market as U
import local_layout as L

DAY=date(2026,12,10)
CODE="300462.SZ"
def fixture():
    # Only endpoints and aggregate constraints reproduce the owner's evidence;
    # this is not a copy of the actual 241-minute path.
    rows=[]
    for i,(h,m) in enumerate(sorted(U.P.GRID)):
        rows.append(dict(datetime_cn=datetime(2026,12,10,h,m,tzinfo=L.UTC8).isoformat(),
            symbol=CODE,open=9.9,high=9.9,low=9.9,close=9.9,volume=0.,amount=0.))
    rows[0].update(open=9.85,high=9.85,low=9.85,close=9.85)
    rows[1].update(open=9.74,high=9.77,low=9.72,close=9.77,volume=60.,amount=58422.)
    rows[2].update(open=9.9,high=10.02,low=9.9,close=9.9,volume=3455.,amount=3423155.)
    rows[-3].update(open=9.96,high=9.96,low=9.96,close=9.96,volume=5.,amount=4980.)
    rows[-1].update(open=9.96,high=9.96,low=9.9,close=9.9)
    ref=dict(open=9.74,high=10.02,low=9.72,close=9.9,volume=352000.,amount=3486564.34)
    gate=dict(offset_ms=0,volume=dict(factor=100.),amount=dict(factor=1.))
    return rows,ref,gate

class OpenCloseTests(unittest.TestCase):
    def admit(self,rows,ref,gate,advisory=None,allow=True):
        with patch.object(U.B,"_calibration",return_value=gate):
            return U.normal_qmt_day(rows,CODE,DAY,ref,{},allow_zero_turnover_quote_only=allow,day_advisory=advisory)
    def test_confirmed_open_and_terminal_close_preserve_all_241(self):
        rows,ref,gate=fixture();notes=[]
        t=self.admit(rows,ref,gate,notes)
        self.assertEqual(t.num_rows,241)
        self.assertEqual(t["open"][0].as_py(),9.85)
        self.assertEqual(t["volume"][0].as_py(),0.)
        self.assertEqual(t["close"][-1].as_py(),9.9)
        self.assertEqual(sum(t["volume"].to_pylist()),352000.)
        self.assertEqual(notes[0]["classification"],"ZERO_TURNOVER_OPEN_WITH_OFFICIAL_TERMINAL_CLOSE")
    def test_legacy_strict_gate_unchanged(self):
        rows,ref,gate=fixture()
        with self.assertRaisesRegex(ValueError,"discrepancy: open"):
            self.admit(rows,ref,gate,allow=False)
    def test_terminal_close_not_confirmed(self):
        rows,ref,gate=fixture();rows[-1]["close"]=9.91
        with self.assertRaisesRegex(ValueError,"terminal close lacks official DAY confirmation"):
            self.admit(rows,ref,gate)
    def test_turnover_still_checked(self):
        rows,ref,gate=fixture();ref["volume"]=300000.
        with self.assertRaisesRegex(ValueError,"DAY volume discrepancy"):
            self.admit(rows,ref,gate)
        rows,ref,gate=fixture();ref["amount"]=3000000.
        with self.assertRaisesRegex(ValueError,"DAY amount discrepancy"):
            self.admit(rows,ref,gate)
    def test_real_auction_not_ignored(self):
        rows,ref,gate=fixture();rows[0].update(volume=1.,amount=985.)
        with self.assertRaisesRegex(ValueError,"discrepancy: open"):
            self.admit(rows,ref,gate)
    def test_open_confirmation_not_inferred(self):
        rows,ref,gate=fixture();rows[1]["open"]=9.76
        with self.assertRaisesRegex(ValueError,"discrepancy: open"):
            self.admit(rows,ref,gate)
    def test_envelope_and_invalid_turnover_rejected(self):
        rows,ref,gate=fixture();rows[0]["high"]=10.1
        with self.assertRaisesRegex(ValueError,"extrema exceed"):
            self.admit(rows,ref,gate)
        rows,ref,gate=fixture();rows[0]["amount"]=1.
        with self.assertRaises(ValueError):
            self.admit(rows,ref,gate)
if __name__=="__main__":unittest.main()
