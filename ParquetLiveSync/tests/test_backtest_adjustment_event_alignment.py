from datetime import date, datetime
from pathlib import Path
import json
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_adjustment_event_alignment as A

class AdjustmentAlignmentTests(unittest.TestCase):
    def test_ratio_and_unmatched_dates(self):
        d0,d1,d2,d3=(date(2024,1,x) for x in (2,3,4,5))
        result=A.align({d0:1.,d1:1.1,d2:1.2},{d1:{"dr":1.1},d3:{"dr":1.05}},d2)
        self.assertEqual(result["counts"],{"INITIAL_FACTOR_BASELINE":1,A.MATCH:1,
                         "FACTOR_CHANGE_WITHOUT_SAME_DATE_QMT_EVENT":1,
                         "QMT_EVENT_AFTER_PURCHASED_CUTOFF":1})
        self.assertEqual(result["max_matched_relative_error"],0.)

    def test_interval_events_not_mistaken_for_single_match(self):
        d0,d1,d2=(date(2024,1,x) for x in (2,3,4))
        r=A.align({d0:1.,d2:1.1},{d1:{"dr":1.02},d2:{"dr":1.1}},d2)
        self.assertNotIn(A.MATCH,r["counts"])
        self.assertEqual(r["counts"]["INTERVAL_HAS_MULTIPLE_QMT_EVENTS"],1)
        self.assertEqual(r["counts"]["QMT_EVENT_WITHOUT_SAME_DATE_FACTOR"],1)

    def test_mismatch_not_promoted(self):
        d0,d1=date(2024,1,2),date(2024,1,3)
        r=A.align({d0:1.,d1:1.2},{d1:{"dr":1.1}},d1)
        self.assertEqual(r["counts"]["SAME_DATE_RATIO_DISAGREEMENT"],1)
        with self.assertRaisesRegex(ValueError,"FACTOR_VALUES"):
            A.align({d0:0.},{},d1)

    def test_qmt_event_time_and_asof(self):
        d=date(2024,1,3)
        payload={"_index":"20240103","time":int(datetime(2024,1,3,tzinfo=A.L.UTC8).timestamp()*1000),"dr":1.1}
        row={"symbol":"600519.SH","item":"divid_factors","asof":"2024-02-01","payload_json":json.dumps(payload)}
        self.assertEqual(A.parse_event(row,"SH600519")[0],d)
        row["asof"]="2024-01-02"
        with self.assertRaisesRegex(ValueError,"EVENT_VALUE"):A.parse_event(row,"SH600519")
        row["asof"]="2024-02-01";payload["_index"]="20240104";row["payload_json"]=json.dumps(payload)
        with self.assertRaisesRegex(ValueError,"EVENT_CLOCK"):A.parse_event(row,"SH600519")

    def test_unknown_codes_only_profiled(self):
        self.assertEqual(A.unknown_pattern("123456.XX"),"<6 digits>.XX")
        self.assertEqual(A.unknown_pattern("123456"),"<6 digits>")

if __name__=="__main__":unittest.main()
