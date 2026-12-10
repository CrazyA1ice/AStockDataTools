from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qmt_daily_trade_state_snapshot as A
import market_daily_verification as V

class StateScheduleTests(unittest.TestCase):
    def receipt(self,**kw):
        return {"format":"qmt_daily_trade_state_snapshot_v1","status":"OBSERVATIONS_PUBLISHED",
                "observed_day":"2026-12-10","scope":"QMT_DISCOVERED_CURRENT_EQUITIES",
                "rows":5209,"same_date_ordered_pairs":5209,"detail_returned":5209,"error_count":0,
                "manifest_sha256":"a"*64,"actual_limit_certified":False,"authorize_execution":False,
                "qmt_download_calls":0,**kw}
    def assess(self,**kw):
        return V.assess("TRADE_STATE",0,"QMT_DAILY_STATE="+json.dumps(self.receipt(**kw)))
    def test_full_observation_not_certified(self):
        r=self.assess()
        self.assertEqual(r["execution"],"PASS")
        self.assertEqual(r["data_validation"],"UNVERIFIED")
        self.assertEqual(r["same_date_ordered_pairs"],5209)
    def test_partial_and_malformed(self):
        self.assertEqual(self.assess(same_date_ordered_pairs=5000)["data_validation"],"PARTIAL")
        self.assertEqual(self.assess(error_count=1)["data_validation"],"PARTIAL")
        self.assertNotIn("rows",self.assess(authorize_execution=True))
        self.assertEqual(V.assess("TRADE_STATE",1,"")["execution"],"FAIL")
    def test_old_and_new_stage_receipts(self):
        old=V.report({"stage_records":{}})
        new=V.report({"stage_records":{},"steps_expected":["TRADE_STATE",*V.STAGES]})
        self.assertNotIn("TRADE_STATE",old["sections"])
        self.assertIn("TRADE_STATE",new["sections"])
        self.assertIn("/5)",new["notification_text"])
    def test_calendar_weekend_and_empty(self):
        class Xt:
            def get_trading_dates(self,*args,**kwargs):return ["20261211"]
        self.assertEqual(A.trading_days(Xt(),date(2026,12,12)),{date(2026,12,11)})
        class Empty:
            def get_trading_dates(self,*args,**kwargs):return []
        with self.assertRaisesRegex(ValueError,"DAILY_STATE_CALENDAR_EMPTY"):
            A.trading_days(Empty(),date(2026,12,12))
        r=V.assess("TRADE_STATE",0,"QMT_DAILY_STATE="+json.dumps({
            "format":"qmt_daily_trade_state_snapshot_v1","status":"NON_TRADING_DAY_SKIP",
            "observed_day":"2026-12-12","calendar_recent_sessions":5}))
        self.assertEqual(r["data_validation"],"PASS")

if __name__=="__main__":unittest.main()
