"""Bounded residual selection and strict narrow-replay policy."""
import sys
import unittest
from datetime import date,datetime,timezone,timedelta
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
import json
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
            R.targets(classes,"2026-10",151)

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

    def test_daily_priority_boundaries(self):
        china=timezone(timedelta(hours=8))
        for hour,minute,blocked in ((19,24,False),(19,25,True),
                                    (20,5,True),(21,29,True),(21,30,False)):
            now=datetime(2026,12,13,hour,minute,tzinfo=china)
            self.assertEqual(R.daily_priority_window(now),blocked)
            self.assertEqual(R.daily_priority_window(now.astimezone(timezone.utc)),blocked)

    def test_priority_deferral_before_market_import_or_path_access(self):
        buf=StringIO()
        with patch.object(R,"daily_priority_window",return_value=True),redirect_stdout(buf):
            rc=R.run(Path("nonexistent-root"),Path("nonexistent-module"),"2026-10",20)
        self.assertEqual(rc,75)
        line=buf.getvalue().strip()
        self.assertTrue(line.startswith("OPEN_CONFLICT_RECHECK_DEFERRED="))
        doc=json.loads(line.split("=",1)[1])
        self.assertEqual(doc["attempted"],0)
        self.assertFalse(doc["formal_market_files_written"])
        self.assertEqual(doc["qmt_download_calls"],0)

if __name__=="__main__":
    unittest.main()
