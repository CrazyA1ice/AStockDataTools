from datetime import date, datetime
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qmt_daily_trade_state_snapshot as A

class DailyStateTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,10,20,5,tzinfo=A.L.UTC8)
        self.detail={"InstrumentID":"600001","ExchangeID":"SH","InstrumentName":"*ST测试",
                     "PreClose":10.,"UpStopPrice":11.,"DownStopPrice":9.,"IsTrading":False,
                     "InstrumentStatus":0,"OpenDate":"20150102","ExpireDate":"10011011","PriceTick":.01}
    def tick(self,day=10,**changes):
        return {"time":int(datetime(2026,12,day,15,tzinfo=A.L.UTC8).timestamp()*1000),
                "lastClose":10.,"stockStatus":15,"openInt":0,**changes}
    def test_matching_tick_is_evidence_not_execution_authority(self):
        r=A.normalize("600001.SH",self.detail,self.tick(),self.now)
        self.assertEqual(r["session_evidence"],"SAME_DATE_TICK_REFERENCE_MATCH")
        self.assertTrue(r["ordered_limit_pair"])
        self.assertTrue(r["st_name_hint"])
        self.assertFalse(r["is_trading_raw"])
        self.assertIsNone(r["expire_date"])
        self.assertEqual(r["open_date"],date(2015,1,2))
        self.assertEqual(r["tick_stock_status_raw"],15)
        self.assertFalse(r["actual_limit_certified"])
        self.assertFalse(r["authorize_execution"])
    def test_stale_or_missing_tick_not_bound(self):
        for tick,evidence in [(self.tick(day=9),"TICK_DATE_MISMATCH"),(None,"TICK_DATE_ABSENT"),
                             (self.tick(lastClose=11.),"REFERENCE_UNKNOWN_OR_MISMATCH")]:
            r=A.normalize("600001.SH",self.detail,tick,self.now)
            self.assertEqual(r["session_evidence"],evidence)
            self.assertFalse(r["authorize_execution"])
    def test_sentinel_and_identity_guard(self):
        r=A.normalize("600001.SH",{**self.detail,"UpStopPrice":1.7976931348623157e308},self.tick(),self.now)
        self.assertIsNone(r["qmt_up_stop"]);self.assertFalse(r["ordered_limit_pair"])
        r=A.normalize("600001.SH",{**self.detail,"InstrumentID":"600002"},self.tick(),self.now)
        self.assertEqual(r["session_evidence"],"DETAIL_IDENTITY_UNKNOWN")
        self.assertIsNone(r["qmt_preclose"])
    def test_timetag_fallback(self):
        self.assertEqual(A.tick_date({"timetag":"20261210 15:00:00.000"}),date(2026,12,10))
        self.assertIsNone(A.tick_date({"timetag":"20261210 25:00:00"}))
    def test_explicit_equity_universe(self):
        class Xt:
            def get_sector_list(self):return ["沪深A股","北交所"]
            def get_stock_list_in_sector(self,s):
                return ["600001.SH","000001.SZ","garbage"] if s=="沪深A股" else ["920002.BJ","000002.SZ"]
        codes,sectors=A.universe(Xt())
        self.assertEqual(codes,["000001.SZ","600001.SH","920002.BJ"])
        self.assertEqual(sectors,{"沪深A股":2,"北交所":1})

    def test_progress_has_batch_boundaries_and_complete_coverage(self):
        import json
        class Xt:
            def get_full_tick(self,codes):return {}
            def get_instrument_detail(self,code):return None
        codes=[f"{i:06d}.SZ" for i in range(201)]
        lines=[]
        rows,errors=A.collect(Xt(),codes,self.now,progress=lines.append)
        self.assertEqual(len(rows),201)
        self.assertEqual(errors,[])
        starts=[json.loads(s.split("=",1)[1]) for s in lines if s.startswith("QMT_DAILY_STATE_BATCH_START=")]
        ends=[json.loads(s.split("=",1)[1]) for s in lines if s.startswith("QMT_DAILY_STATE_BATCH_DONE=")]
        self.assertEqual([x["completed"] for x in starts],[0,100,200])
        self.assertEqual([x["completed"] for x in ends],[100,200,201])
        self.assertTrue(all(x["expected"]==201 for x in ends))
        self.assertTrue(all(x["tick_seconds"]>=0 and x["detail_seconds"]>=0 for x in ends))
        self.assertFalse(any(x["authorize_execution"] for x in rows))

if __name__=="__main__":unittest.main()
