"""Bounded residual selection and strict narrow-replay policy."""
import sys
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import recheck_exact_open_conflicts as R

class RecheckTests(unittest.TestCase):
    def test_exact_open_keys_only_and_skip_previous(self):
        a=("2026-10-14","BJ920001")
        b=("2026-10-15","BJ920001")
        c=("2026-10-16","BJ920001")
        d=("2026-11-02","BJ920001")
        classes={a:"OPEN_PRICE_CONFLICT",b:"EXTREMA_CONFLICT",
                 c:"OPEN_PRICE_CONFLICT",d:"OPEN_PRICE_CONFLICT"}
        self.assertEqual(R.targets(classes,"2026-10",1),[a])
        self.assertEqual(R.targets(classes,"2026-10",30,[a]),[c])
        with self.assertRaisesRegex(ValueError,"OPEN_RECHECK_SCOPE"):
            R.targets(classes,"2026-10",31)

    def fake(self,*,strict_error=R.OPEN_ERROR,advisory=R.ADVISORY,rows=241):
        table=SimpleNamespace(num_rows=rows,to_pylist=lambda:[{}]*rows)
        calls=[]
        def normalize(raw,code,day,ref,calibration,**kw):
            calls.append(kw["allow_zero_turnover_quote_only"])
            if not kw["allow_zero_turnover_quote_only"]:
                if strict_error is not None:raise ValueError(strict_error)
            else:
                kw["day_advisory"].append(dict(symbol="BJ920001",
                    reason=R.OPEN_ERROR,classification=advisory))
            return table
        def verify(values,ref,*,first_traded_open):
            self.assertTrue(first_traded_open)
            calls.append("verify")
        return SimpleNamespace(normal_qmt_day=normalize,
            verify_materialized_ohlc=verify),calls

    def replay(self,gate):
        return R.narrow_replay(gate,[],"920001.BJ",date(2026,10,14),{},None,{})

    def test_narrow_first_trade_replay_only(self):
        gate,calls=self.fake()
        table,note=self.replay(gate)
        self.assertEqual(table.num_rows,241)
        self.assertEqual(note["classification"],R.ADVISORY)
        self.assertEqual(calls,[False,True,"verify"])

    def test_broader_exception_and_wrong_grid_not_admitted(self):
        for kwargs in ({"advisory":"ZERO_TURNOVER_QUOTE_ONLY"},{"rows":240}):
            with self.subTest(kwargs=kwargs):
                gate,calls=self.fake(**kwargs)
                with self.assertRaisesRegex(ValueError,"OPEN_RECHECK_NARROW_GATE"):
                    self.replay(gate)

    def test_strict_gate_must_reproduce_old_error(self):
        for error in (None,"QMT materialized minute extrema exceed official DAY envelope"):
            with self.subTest(error=error):
                gate,calls=self.fake(strict_error=error)
                with self.assertRaisesRegex(ValueError,"OPEN_RECHECK_STRICT_NOW_PASSES|OPEN_RECHECK_NOT_SAME"):
                    self.replay(gate)
                self.assertEqual(calls,[False])

if __name__=="__main__":
    unittest.main()
