from datetime import datetime
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qmt_trade_state_capability as A

class Frame:
    columns=["time","preClose","suspendFlag"]
    def __init__(self,rows):self.rows=rows
    def to_dict(self,orient):return self.rows

class QmtTradeStateTests(unittest.TestCase):
    def test_current_detail_not_historical_or_execution_authority(self):
        r=A.detail_record("600001.SH",{"InstrumentID":"600001","ExchangeID":"SH",
            "InstrumentName":"*ST测试","PreClose":10.,"UpStopPrice":10.5,
            "DownStopPrice":9.5,"IsTrading":False,"InstrumentStatus":0})
        self.assertEqual(r["status"],"DETAIL_RETURNED")
        self.assertTrue(r["st_name_hint"])
        self.assertTrue(r["finite_ordered_limit_pair"])
        self.assertFalse(r["source_session_certified"])
        self.assertFalse(r["authorize_execution"])
        self.assertEqual(r["fields"]["InstrumentStatus"],0)
    def test_sentinel_and_unknown_name(self):
        r=A.detail_record("600001.SH",{"PreClose":10.,"UpStopPrice":1.7976931348623157e308,
                                        "DownStopPrice":0.})
        self.assertFalse(r["finite_ordered_limit_pair"])
        self.assertIsNone(r["st_name_hint"])
        self.assertEqual(r["status"],"DETAIL_IDENTITY_UNVERIFIED")
        self.assertEqual(A.detail_record("600001.SH",None)["status"],"DETAIL_ABSENT")
    def test_exact_historical_dates_no_imputation(self):
        ts=int(datetime(2025,1,2,15,tzinfo=A.L.UTC8).timestamp()*1000)
        rows=[{"time":ts,"preClose":10.,"suspendFlag":0},
              {"time":ts,"preClose":99.,"suspendFlag":1},
              {"time":ts+86400000,"preClose":0.,"suspendFlag":None}]
        r=A.history_record("600001.SH",Frame(rows),"20250101","20250131")
        self.assertEqual(r["counts"],{"EXACT_DATE":2,"PRECLOSE_VALID":1,"SUSPEND_FLAG_0":1,
            "DATE_UNVERIFIED_OR_DUPLICATE":1,"PRECLOSE_UNKNOWN":1,"SUSPEND_FLAG_OTHER_OR_UNKNOWN":1})
    def test_native_api_no_subscribe_keyword(self):
        class Native:
            def get_market_data_ex(self,field_list,stock_list,period,start_time,end_time,count,dividend_type,fill_data):
                self.args=(field_list,stock_list,period,start_time,end_time,count,dividend_type,fill_data)
                return {}
        xt=Native()
        self.assertEqual(A.read_history(xt,["600001.SH"],"20250101","20250131"),{})
        self.assertEqual(xt.args,(["time","preClose","suspendFlag"],["600001.SH"],"1d",
                                  "20250101","20250131",-1,"none",False))
    def test_resume_day_flag_not_unknown(self):
        ts=int(datetime(2025,1,2,15,tzinfo=A.L.UTC8).timestamp()*1000)
        r=A.history_record("600001.SH",Frame([{"time":ts,"preClose":10.,"suspendFlag":-1}]),"20250101","20250131")
        self.assertEqual(r["counts"]["SUSPEND_FLAG_-1"],1)

    def test_absent_cache(self):
        self.assertEqual(A.history_record("600001.SH",None,"20150101","20150131")["rows"],0)

if __name__=="__main__":unittest.main()
