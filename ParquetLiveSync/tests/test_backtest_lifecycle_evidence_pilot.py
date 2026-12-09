"""Pure lifecycle boundary and report reconciliation tests."""
import sys
from pathlib import Path
from datetime import date
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_lifecycle_evidence_pilot as L

class LifecycleEvidenceTests(unittest.TestCase):
    def test_decision_is_not_delisting(self):
        c=L.evidence_class
        self.assertEqual(c("SZ000584",date(2025,6,12)),"SUSPENDED_EXCHANGE_ISSUER_NOTICE")
        self.assertIsNone(c("SZ000584",date(2025,6,20)))
        self.assertIsNone(c("SZ000584",date(2025,7,10)))
        self.assertEqual(c("SZ000584",date(2025,7,11)),"DELISTED_EXCHANGE_NOTICE")

    def test_scope_and_boundaries(self):
        c=L.evidence_class
        self.assertIsNone(c("SH600898",date(2025,1,10)))
        self.assertEqual(c("SH600898",date(2025,1,13)),"SUSPENDED_EXCHANGE_ISSUER_NOTICE")
        self.assertEqual(c("SH600898",date(2025,2,10)),"DELISTED_EXCHANGE_NOTICE")
        self.assertIsNone(c("SH603963",date(2025,2,7)))
        self.assertEqual(c("SH603963",date(2025,2,10)),"SUSPENDED_EXCHANGE_ISSUER_NOTICE")
        self.assertEqual(c("SH603963",date(2025,3,21)),"DELISTED_EXCHANGE_NOTICE")
        self.assertIsNone(c("SH603963",date(2026,1,1)))
        self.assertIsNone(c("SH600000",date(2025,2,10)))

    def test_new_delisting_boundaries_and_final_trade_gap(self):
        c=L.evidence_class
        for sym,start,resume,last,delist in [
            ("SZ000622",(5,6),(6,25),(7,15),(7,16)),
            ("SH603003",(4,30),(6,10),(6,30),(7,3)),
            ("SH600190",(5,30),(6,30),(7,18),(7,25))]:
            self.assertEqual(c(sym,date(2025,*start)),"SUSPENDED_EXCHANGE_ISSUER_NOTICE")
            self.assertIsNone(c(sym,date(2025,*resume)))
            self.assertIsNone(c(sym,date(2025,*last)))
            self.assertEqual(c(sym,date(2025,*delist)),"DELISTED_EXCHANGE_NOTICE")
        self.assertEqual(c("SH603003",date(2025,7,1)),"POST_FINAL_TRADE_PRE_DELIST_NOTICE")
        self.assertEqual(c("SH600190",date(2025,7,21)),"POST_FINAL_TRADE_PRE_DELIST_NOTICE")
        self.assertEqual(c("SH600190",date(2025,4,30)),"SUSPENDED_EXCHANGE_ISSUER_NOTICE")
        self.assertIsNone(c("SH600190",date(2025,5,6)))

    def test_active_stock_suspension_never_implies_delisting(self):
        c=L.evidence_class
        for sym,start,resume in [("SH601995",(11,20),(12,18)),("SH600800",(12,8),(12,22)),
                ("SZ002185",(9,25),(10,17)),("SZ300373",(3,13),(3,27)),
                ("SZ300449",(3,14),(3,28)),("SZ300710",(12,4),(12,18))]:
            self.assertEqual(c(sym,date(2025,*start)),"SUSPENDED_EXCHANGE_ISSUER_NOTICE")
            self.assertIsNone(c(sym,date(2025,*resume)))
            self.assertIsNone(c(sym,date(2025,12,31)))

    def test_terminal_gap_not_counted_as_delisted_early(self):
        days=["2025-06-30","2025-07-01","2025-07-02","2025-07-03"]
        doc={"format":"backtest_pr125_pr127_targeted_day_v1","year":2025,
             "calendar_qmt_verified":True,"calendar":days,"sample_symbols":["SH603003"],
             "records":[{"symbol":"SH603003","day":d,"classification":"UNKNOWN_NO_TRADED_SOURCE"}
                        for d in days[1:]]}
        r=L.classify_report(doc)[0]
        self.assertEqual(r["classes"],{"POST_FINAL_TRADE_PRE_DELIST_NOTICE":2,"DELISTED_EXCHANGE_NOTICE":1})

    def report(self):
        return {"format":"backtest_pr125_pr127_targeted_day_v1","year":2025,
                "calendar_qmt_verified":True,"calendar":["2025-01-10","2025-01-13","2025-02-10"],
                "sample_symbols":["SH600898"],
                "records":[{"symbol":"SH600898","day":d,"classification":"UNKNOWN_NO_TRADED_SOURCE"}
                           for d in ("2025-01-13","2025-02-10")]}

    def test_exact_join_and_no_synthetic_bars(self):
        r=L.classify_report(self.report())[0]
        self.assertEqual(r["gap_count"],2)
        self.assertEqual(r["classes"],{"SUSPENDED_EXCHANGE_ISSUER_NOTICE":1,"DELISTED_EXCHANGE_NOTICE":1})
        self.assertEqual(r["observed_nontrading_conflicts"],[])

    def test_conflict_blocks_classification(self):
        doc=self.report()
        doc["records"].pop()
        r=L.classify_report(doc)[0]
        self.assertEqual(r["observed_nontrading_conflicts"],["2025-02-10"])
        self.assertEqual(r["classes"],{"UNKNOWN_NO_TRADED_SOURCE":1})
        doc=self.report()
        doc["records"][0]["classification"]="REPAIRED_REAL_TRADED_DAY"
        r=L.classify_report(doc)[0]
        self.assertEqual(r["observed_nontrading_conflicts"],["2025-01-13"])
        self.assertEqual(r["classes"],{"REPAIRED_REAL_TRADED_DAY":1,"UNKNOWN_NO_TRADED_SOURCE":1})

    def test_invalid_calendar_and_duplicate_rejected(self):
        doc=self.report()
        doc["calendar_qmt_verified"]=False
        with self.assertRaisesRegex(ValueError,"CALENDAR_NOT_VERIFIED"):
            L.classify_report(doc)
        doc=self.report()
        doc["records"].append(doc["records"][0].copy())
        with self.assertRaisesRegex(ValueError,"INVALID_GAP_KEY"):
            L.classify_report(doc)

if __name__=="__main__":
    unittest.main()
