from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_stock_basic_evidence as S

class StockBasicTests(unittest.TestCase):
    def test_unique_type_status_and_date(self):
        row=["sh.600001","sample","2020-01-06","2025-01-07","1","0"]
        m=S.parse_metadata([row],{"SH600001"})
        self.assertIsNotNone(S.boundaries(m["SH600001"]))
        self.assertIsNone(S.boundaries(m["SH600001"]*2))
        row[-1]="1"
        self.assertIsNone(S.boundaries(S.parse_metadata([row],{"SH600001"})["SH600001"]))
    def test_boundary_hints_not_confirmed(self):
        symbol="SH600001"
        days=["2025-01-02","2025-01-06","2025-01-07","2025-01-08"]
        records=[{"symbol":symbol,"day":d,"classification":"UNKNOWN_NO_TRADED_SOURCE"} for d in days]
        report={"calendar":days,"sample_symbols":[symbol],"records":records}
        evidence={"records":[{"symbol":symbol,"year":2025,"day":d,"status":"UNREVIEWED_UNKNOWN"} for d in days],
                  "not_supported_nontrading_keys":4}
        m=S.parse_metadata([["sh.600001","sample","2025-01-06","2025-01-07","1","0"]],{symbol})
        result=S.review({"2025":report},evidence,m)
        self.assertEqual(result["counts"],{"PRELISTING_METADATA_HINT":1,
          "WITHIN_METADATA_LIFETIME_OR_BOUNDARY":2,"POSTDELIST_METADATA_HINT":1})
        self.assertTrue(result["metadata_snapshot_not_pit"])
        self.assertFalse(result["formal_market_files_written"])
    def test_observation_conflict_and_positive_trade_prevent_hint(self):
        s="SH600001";days=["2025-01-02","2025-01-06","2025-01-08"]
        report={"calendar":days,"sample_symbols":[s],"records":[
            {"symbol":s,"day":days[2],"classification":"UNKNOWN_NO_TRADED_SOURCE"}]}
        evidence={"records":[{"symbol":s,"year":2025,"day":days[2],"status":"UNREVIEWED_UNKNOWN"}],
                  "not_supported_nontrading_keys":1}
        m=S.parse_metadata([["sh.600001","sample","2025-01-06","2025-01-07","1","0"]],{s})
        self.assertEqual(S.review({"2025":report},evidence,m)["counts"],{"METADATA_CONFLICTS_WITH_FORMAL_OBSERVATIONS":1})
        m=S.parse_metadata([["sh.600001","sample","2025-01-02","2025-01-07","1","0"]],{s})
        evidence["records"][0]["provider_trade_status"]="1"
        self.assertEqual(S.review({"2025":report},evidence,m)["counts"],{"PROVIDER_TRADED_STATUS_REVIEW":1})
    def test_no_metadata_is_unknown(self):
        self.assertIsNone(S.boundaries([]))

if __name__=="__main__":unittest.main()
