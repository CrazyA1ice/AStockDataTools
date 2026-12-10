from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qmt_historical_limit_publish as A

class HistoricalLimitPublishTests(unittest.TestCase):
    def row(self,**changes):
        return {"symbol":"SH600001","d":date(2025,1,2),"is_st":True,
                "trade_status":1,"control_conflict":False,"qmt_reference_present":True,
                "preclose":13.889999999999999,"suspend_flag":0,**changes}
    def test_binary_price_noise_only(self):
        self.assertEqual(A.tick_price(13.889999999999999),13.89)
        self.assertEqual(A.tick_price(10.870000000000001),10.87)
        for v in (None,0,10.005,float("nan"),float("inf"),True):
            self.assertIsNone(A.tick_price(v))
    def test_st_boundary_and_nominal_price(self):
        old=A.derive(self.row(preclose=10.05))
        new=A.derive(self.row(d=date(2026,7,6),preclose=10.05))
        self.assertEqual((old["ordinary_rate"],old["ordinary_limit_up"],old["ordinary_limit_down"]),(0.05,10.55,9.55))
        self.assertEqual((new["ordinary_rate"],new["ordinary_limit_up"],new["ordinary_limit_down"]),(0.1,11.06,9.05))
        self.assertEqual(old["limit_status"],"ORDINARY_SESSION_HYPOTHESIS_ONLY")
    def test_no_candidate_on_suspended_unknown_or_conflict(self):
        for changes,status in [
            ({"trade_status":0},"PROVIDER_SUSPENDED_NO_CANDIDATE"),
            ({"is_st":None},"STATE_UNKNOWN"),
            ({"control_conflict":True},"STATE_CONTROL_CONFLICT"),
            ({"suspend_flag":1},"QMT_STATE_CONFLICT"),
            ({"qmt_reference_present":None,"preclose":None},"QMT_REFERENCE_ABSENT"),
            ({"preclose":10.005},"QMT_PRECLOSE_UNKNOWN_OR_OFF_TICK"),
            ({"symbol":"BJ920001"},"RULE_UNKNOWN")]:
            r=A.derive(self.row(**changes))
            self.assertEqual(r["limit_status"],status)
            self.assertIsNone(r["ordinary_limit_up"])
            self.assertIsNone(r["ordinary_limit_down"])
    def test_exact_join_no_forward_fill(self):
        days=[date(2025,1,2),date(2025,1,3)]
        s=A.pa.Table.from_pylist([{k:self.row(d=d)[k] for k in A.ST.SCHEMA.names} for d in days],schema=A.ST.SCHEMA)
        r=A.pa.Table.from_pylist([{"symbol":"SH600001","d":days[0],"preclose":10.,"suspend_flag":0},
             {"symbol":"SH600002","d":days[1],"preclose":20.,"suspend_flag":0}],schema=A.R.SCHEMA)
        j=A.join_year(s,r).to_pylist()
        self.assertEqual(len(j),2)
        self.assertEqual(j[0]["preclose"],10.)
        self.assertIsNone(j[1]["preclose"])
        self.assertIsNone(j[1]["qmt_reference_present"])
        self.assertEqual(A.derive(j[1])["limit_status"],"QMT_REFERENCE_ABSENT")
        with self.assertRaisesRegex(ValueError,"LIMIT_REFERENCE_DUPLICATE"):
            A.join_year(s,A.pa.concat_tables([r,r]))
    def test_empty_reference(self):
        s=A.pa.Table.from_pylist([{k:self.row()[k] for k in A.ST.SCHEMA.names}],schema=A.ST.SCHEMA)
        r=A.pa.Table.from_pylist([],schema=A.R.SCHEMA)
        j=A.join_year(s,r).to_pylist()
        self.assertEqual(len(j),1)
        self.assertEqual(A.derive(j[0])["limit_status"],"QMT_REFERENCE_ABSENT")

if __name__=="__main__":unittest.main()
