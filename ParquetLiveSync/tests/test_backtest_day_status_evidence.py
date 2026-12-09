"""Status export keeps source uncertainty and actual traded rows separate."""
from datetime import date
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_day_status_evidence as E

class DayStatusEvidenceTests(unittest.TestCase):
    def test_priority_and_conflicts(self):
        c=E.classify
        original="UNKNOWN_NO_TRADED_SOURCE"
        notice="DELISTED_EXCHANGE_NOTICE"
        self.assertEqual(c(original,notice,"PROVIDER_DATE_ABSENT_UNKNOWN","DATE_ABSENT"),notice)
        self.assertEqual(c(original,notice,"POSITIVE_TRADED_ROW_CALIBRATED","NON_SUSPENDED_STATUS"),
                         "NOTICE_PROVIDER_TRADED_CONFLICT")
        self.assertEqual(c("REPAIRED_REAL_TRADED_DAY",notice,None,None),"REPAIRED_REAL_TRADED_DAY")
    def test_missing_turnover_never_admitted(self):
        self.assertEqual(E.classify("UNKNOWN_NO_TRADED_SOURCE",None,"PROVIDER_ROW_INCONSISTENT",
                         "STATUS0_TURNOVER_MISSING"),E.MISSING)
        self.assertEqual(E.classify("UNKNOWN_NO_TRADED_SOURCE",None,"PROVIDER_DATE_ABSENT_UNKNOWN",
                         "DATE_ABSENT"),"PROVIDER_DATE_ABSENT_UNKNOWN")
        self.assertEqual(E.classify("UNKNOWN_NO_TRADED_SOURCE",None,"POSITIVE_TRADED_ROW_CALIBRATED",
                         "NON_SUSPENDED_STATUS"),"TRADED_CANDIDATE_PENDING_ROLLUP")
    def test_exact_count_without_double_counting_notice(self):
        s="SH600898"
        days=["2025-01-10","2025-01-13","2025-02-10"]
        report={"year":2025,"format":"backtest_pr125_pr127_targeted_day_v1",
                "calendar_qmt_verified":True,"calendar":days,"sample_symbols":[s],
                "records":[{"symbol":s,"day":d,"classification":"UNKNOWN_NO_TRADED_SOURCE"}
                           for d in days[1:]]}
        providers={("2025",s):{date(2025,1,13):{"provider_class":E.STRICT,
                              "provider_pattern":"STATUS0_FLAT_MATCH_PRECLOSE"}}}
        result=E.build({"2025":report},providers)
        self.assertEqual(result["gap_keys"],2)
        self.assertEqual(result["exchange_notice_keys"],2)
        self.assertEqual(result["strict_provider_keys"],0)
        self.assertEqual(result["nontrading_evidence_keys"],2)
        self.assertTrue(result["gap_only_not_universe"])
        self.assertFalse(result["formal_market_files_written"])
    def test_unknown_and_strict_provider_separate(self):
        days=["2016-01-04","2016-01-05"]
        s="SH600167"
        report={"year":2016,"format":"backtest_pr125_pr127_targeted_day_v1",
                "calendar_qmt_verified":True,"calendar":days,"sample_symbols":[s],
                "records":[{"symbol":s,"day":d,"classification":"UNKNOWN_NO_TRADED_SOURCE"} for d in days]}
        providers={("2016",s):{date(2016,1,4):{"provider_class":E.STRICT,
                              "provider_pattern":"STATUS0_FLAT_MATCH_PRECLOSE"}}}
        result=E.build({"2016":report},providers)
        self.assertEqual(result["counts"],{E.STRICT:1,"UNREVIEWED_UNKNOWN":1})
        self.assertEqual(result["not_supported_nontrading_keys"],1)
    def test_recomputed_calibration_must_match(self):
        from types import SimpleNamespace
        d=date(2016,1,4)
        doc={"summary":{"symbol":"SH600167","calibration":{"anchors":5},
                        "formal_suspension_conflicts":[]},"provider_rows":[],"records":[]}
        h=SimpleNamespace(valid=lambda r:True,calibrate=lambda a,b:None)
        with self.assertRaisesRegex(ValueError,"EVIDENCE_CALIBRATION_DRIFT"):
            E.reconcile_job(doc,{d},{d},{},h)

if __name__=="__main__":unittest.main()
