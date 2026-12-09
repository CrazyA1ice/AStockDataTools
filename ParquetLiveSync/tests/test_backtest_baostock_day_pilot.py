"""Independent historical DAY provider evidence is never inferred from absence."""
from datetime import date
from pathlib import Path
import sys
import unittest
import json
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_baostock_day_pilot as B

class BaoStockPilotTests(unittest.TestCase):
    def row(self,status="0",volume="0",amount="0"):
        return ["2025-01-06","sh.600000","10","10","10","10","10",volume,amount,"3",status,"0"]
    def test_suspension_requires_explicit_status_and_flat_zero_turnover(self):
        d=date(2025,1,6)
        raw=B.parse_rows([self.row()],"SH600000",{d})
        self.assertTrue(B.suspended(raw[d]))
        self.assertEqual(B.evaluate({d},raw,{},lambda r:True)[0]["classification"],"SUSPENSION_STATUS_UNCALIBRATED")
        self.assertEqual(B.evaluate({d},raw,{"anchors":5},lambda r:True)[0]["classification"],"PROVIDER_SUSPENSION_EVIDENCE")
        for row in (self.row("1"),self.row(volume="100"),self.row(amount="100")):
            self.assertFalse(B.suspended(B.parse_rows([row],"SH600000",{d})[d]))
    def test_absent_never_implies_suspension(self):
        d=date(2025,1,6)
        self.assertEqual(B.evaluate({d},{},{"anchors":20},lambda r:True)[0]["classification"],"PROVIDER_DATE_ABSENT_UNKNOWN")
    def test_wrong_code_adjustment_and_duplicate_rejected(self):
        d=date(2025,1,6)
        with self.assertRaisesRegex(ValueError,"BAOSTOCK_ROW_SCOPE"):
            B.parse_rows([self.row()],"SZ000001",{d})
        row=self.row();row[9]="2"
        with self.assertRaisesRegex(ValueError,"BAOSTOCK_ROW_SCOPE"):
            B.parse_rows([row],"SH600000",{d})
        with self.assertRaisesRegex(ValueError,"BAOSTOCK_ROW_SCOPE"):
            B.parse_rows([self.row(),self.row()],"SH600000",{d})
    def test_positive_row_requires_calibration_for_promotion(self):
        d=date(2025,1,6);raw=B.parse_rows([self.row("1","100","1000")],"SH600000",{d})
        self.assertEqual(B.evaluate({d},raw,None,lambda r:True)[0]["classification"],"POSITIVE_TRADED_ROW_UNCALIBRATED")
        self.assertEqual(B.evaluate({d},raw,{"anchors":5},lambda r:True)[0]["classification"],"POSITIVE_TRADED_ROW_CALIBRATED")
    def test_diagnostic_does_not_relax_suspension_gate(self):
        r=dict(zip(B.FIELDS,self.row()))
        self.assertEqual(B.diagnostic(r),"STATUS0_FLAT_MATCH_PRECLOSE")
        r["preclose"]="9"
        self.assertEqual(B.diagnostic(r),"STATUS0_FLAT_DIFFERENT_PRECLOSE")
        r["open"]=""
        self.assertEqual(B.diagnostic(r),"STATUS0_ZERO_TURNOVER_PRICE_MISSING")
        r["volume"]="100"
        self.assertEqual(B.diagnostic(r),"STATUS0_NONZERO_TURNOVER")
        self.assertEqual(B.diagnostic(None),"DATE_ABSENT")

    def test_resume_only_exact_current_receipt(self):
        d=date(2025,1,6);k=("2025","SH600000")
        jobs={k:{d}}
        reports={"2025":{"calendar":[str(d)],"source_day_sha256":"current"}}
        doc={"summary":{"year":"2025","symbol":k[1],"target_days":1,
                        "provider_rows":1,"classes":{"PROVIDER_SUSPENSION_EVIDENCE":1},
                        "formal_day_sha256":"current","formal_market_files_written":False},
             "fields":list(B.FIELDS),"provider_rows":[self.row()],
             "records":[{"day":str(d),"classification":"PROVIDER_SUSPENSION_EVIDENCE"}]}
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"2025-SH600000.json"
            p.write_text(json.dumps(doc),encoding="utf-8")
            self.assertEqual(B.receipt_job(p,jobs,reports)[0],k)
            doc["summary"]["formal_day_sha256"]="old"
            p.write_text(json.dumps(doc),encoding="utf-8")
            self.assertIsNone(B.receipt_job(p,jobs,reports))
            doc["summary"]["formal_day_sha256"]="current"
            doc["records"][0]["day"]="2025-01-07"
            p.write_text(json.dumps(doc),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"BAOSTOCK_RECEIPT_SCOPE"):
                B.receipt_job(p,jobs,reports)

    def test_batch_prefers_historical_large_gaps_and_skips_reviewed(self):
        q={"jobs":[{"year":y,"symbol":s,"observed_days":n,
                    "unresolved_keys":g,"prior_download_intent":True}
                   for y,s,n,g in [("2015","SH600001",12,200),
                                     ("2016","SH600002",12,150),
                                     ("2025","SH600003",15,4),
                                     ("2016","SH600004",0,244)]]}
        self.assertEqual(B.batch_choose(q,{("2016","SH600002")},2),
                         [("2015","SH600001"),("2025","SH600003")])

    def test_interrupted_intent_is_not_a_completed_receipt(self):
        d=date(2025,1,6);k=("2025","SH600000")
        jobs={k:{d}}
        reports={"2025":{"source_day_sha256":"current"}}
        intent={"format":"baostock_day_query_intent_v1","year":"2025","symbol":k[1],
                "formal_day_sha256":"current","target_dates":[str(d)]}
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            folder=work/"baostock-day-pilot-test";folder.mkdir()
            p=folder/"2025-SH600000.intent"
            p.write_text(json.dumps(intent),encoding="utf-8")
            self.assertEqual(B.interrupted_jobs(work,jobs,reports,{}),{k})
            self.assertEqual(B.existing_receipts(work,jobs,reports),{})
            self.assertEqual(B.interrupted_jobs(work,jobs,reports,{k}),set())
            intent["formal_day_sha256"]="stale"
            p.write_text(json.dumps(intent),encoding="utf-8")
            self.assertEqual(B.interrupted_jobs(work,jobs,reports,{}),set())
            intent["formal_day_sha256"]="current";intent["target_dates"]=[]
            p.write_text(json.dumps(intent),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"BAOSTOCK_INTENT_SCOPE"):
                B.interrupted_jobs(work,jobs,reports,{})

    def test_deferred_selection_is_separate_from_reviewed(self):
        a=("2012","SZ002342");b=("2012","SZ002343")
        q={"jobs":[{"year":y,"symbol":s,"observed_days":242,"unresolved_keys":1} for y,s in (a,b)]}
        self.assertEqual(B.batch_choose(q,{},10,deferred={a}),[b])
        self.assertEqual(B.batch_choose(q,{},10,deferred={a},retry_interrupted=True),[a])
        self.assertEqual(B.batch_choose(q,{a},10,deferred={a},retry_interrupted=True),[])

    def test_sample_is_bounded_and_includes_old_years(self):
        jobs={k:set() for k in B.CONTROL_JOBS}
        q={"priority_jobs":[{"year":y,"symbol":"SH600000"} for y in ("2025","2015","2016")]}
        self.assertEqual(B.choose(jobs,q),list(B.CONTROL_JOBS)+[(y,"SH600000") for y in ("2025","2015","2016")])

if __name__=="__main__":unittest.main()
