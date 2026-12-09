"""Calibration diagnostics must agree with production admission rules."""
from datetime import date, datetime
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_day_calibration_diagnostic as D
import backtest_targeted_day_repair as H

class CalibrationDiagnosticTests(unittest.TestCase):
    def controls(self):
        original={}
        for i in range(5):
            d=date(2015,1,5+i)
            original[d]={"open":10.0,"high":11.0,"low":9.0,"close":10.0,
                         "volume":10000.0,"amount":100000.0,
                         "ts":int(datetime(d.year,d.month,d.day,tzinfo=H.L.UTC8).timestamp()*1000)+28800000}
        return original,{d:dict(r) for d,r in original.items()}

    def test_success_agrees_with_admission(self):
        a,b=self.controls()
        r=D.explain(a,b,H)
        self.assertEqual(r["reasons"],[])
        self.assertEqual(r["calibration"],H.calibrate(a,b))
        self.assertEqual(r["positive_anchors"],5)

    def test_price_and_turnover_failures_preserved(self):
        a,b=self.controls()
        d=min(b)
        b[d]["open"]=10.5
        b[d]["volume"]=20000.
        b[d]["amount"]=200000.
        r=D.explain(a,b,H)
        self.assertIsNone(r["calibration"])
        self.assertIn("PRICE_MISMATCH",r["reasons"])
        self.assertIn("VOLUME_FACTOR_NO_MATCH",r["reasons"])
        self.assertIn("AMOUNT_FACTOR_NO_MATCH",r["reasons"])
        self.assertEqual(r["price_mismatches"]["open"]["examples"][0]["day"],str(d))

    def test_turnover_outlier_dates_preserve_strict_gate(self):
        a,b=self.controls()
        days=sorted(b)
        b[days[0]]["volume"]=20000.
        b[days[1]]["amount"]=200000.
        r=D.explain(a,b,H)
        self.assertIsNone(r["calibration"])
        outliers=r["factor_one_turnover_outliers"]
        self.assertEqual([x["day"] for x in outliers],[str(d) for d in days[:2]])
        self.assertEqual(outliers[0]["fields"]["volume"]["formal_over_provider"],0.5)
        self.assertEqual(outliers[1]["fields"]["amount"]["delta_formal_minus_provider"],-100000.)
        self.assertTrue(all(x["ohlc_all_match"] for x in outliers))

    def test_insufficient_controls_and_queue_buckets(self):
        a,b=self.controls()
        b.pop(min(b))
        self.assertIn("INSUFFICIENT_POSITIVE_ANCHORS",D.explain(a,b,H)["reasons"])
        self.assertIn("INSUFFICIENT_POSITIVE_ANCHORS",D.explain(a,{},H)["reasons"])
        q={"jobs":[{"year":"2015","symbol":s,"observed_days":n,"unresolved_keys":k}
                   for s,n,k in [("SH600001",0,244),("SH600002",20,10),("SH600003",30,20)]]}
        self.assertEqual(D.queue_summary(q,{("2015","SH600003")})["2015"],
                         {"INSUFFICIENT_ANNUAL_CONTROLS_jobs":1,"INSUFFICIENT_ANNUAL_CONTROLS_keys":244,
                          "READY_FOR_PROVIDER_QUERY_jobs":1,"READY_FOR_PROVIDER_QUERY_keys":10,
                          "REVIEWED_jobs":1,"REVIEWED_keys":20})

if __name__=="__main__":unittest.main()
