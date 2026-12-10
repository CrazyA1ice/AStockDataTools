from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_st_history_publish as A

class StatePublishTests(unittest.TestCase):
    def test_no_provider_prices_and_unknown_preserved(self):
        d1,d2=date(2025,1,2),date(2025,1,3)
        raw={d1:{"isST":"1","tradestatus":"0","preclose":"12.34"},
             d2:{"isST":"","tradestatus":"","preclose":"99"}}
        rows,c=A.normalized_rows("SH600001",raw,{})
        self.assertEqual(rows,[{"symbol":"SH600001","d":d1,"is_st":True,"trade_status":0,"control_conflict":False},
                               {"symbol":"SH600001","d":d2,"is_st":None,"trade_status":None,"control_conflict":False}])
        self.assertEqual(c["ST_UNKNOWN"],1)
        self.assertEqual(c["TRADE_UNKNOWN"],1)
        self.assertEqual(A.SCHEMA.names,["symbol","d","is_st","trade_status","control_conflict"])
    def test_exact_control_conflict_no_forward_fill(self):
        d1,d2,d3=date(2025,1,2),date(2025,1,3),date(2025,1,6)
        rows,c=A.normalized_rows("SH600001",{d1:{"isST":"1","tradestatus":"1"},
                 d2:{"isST":"0","tradestatus":"0"}},{d1:False,d2:False,d3:True})
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r["control_conflict"] and r["is_st"] is None and r["trade_status"] is None for r in rows))
        self.assertEqual(c["CONTROL_CONFLICT"],2)
        self.assertEqual(c["PRIOR_CONTROL_DATE_ABSENT"],1)
    def test_batch_scope_and_duplicate_rejected(self):
        scope={"end":"2026-12-09"}
        item={"symbol":"SH600001","sha256":"a"*64,"row_count":2}
        doc={"format":"historical_st_backfill_batch_v1","scope":scope,"formal_market_files_written":False,
             "qmt_download_calls":0,"receipts":[item],"completed_this_batch":1,"provider_queries":1,
             "rows_this_batch":2,"receipt_files_present":1}
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            A.S._save(folder/"batch-100.json",doc)
            index,hashes=A.batch_index(folder,scope)
            self.assertEqual(index,{"SH600001":item})
            self.assertEqual(len(hashes),1)
            A.S._save(folder/"batch-200.json",{**doc,"receipt_files_present":2})
            with self.assertRaisesRegex(ValueError,"STATE_BATCH_DUPLICATE"):
                A.batch_index(folder,scope)
    def test_parquet_null_roundtrip(self):
        row={"symbol":"SH600001","d":date(2025,1,2),"is_st":None,"trade_status":None,"control_conflict":True}
        table=A.pa.Table.from_pylist([row],schema=A.SCHEMA)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"2025.parquet"
            A.pq.write_table(table,p,compression="zstd")
            with A.pq.ParquetFile(p) as pf:
                self.assertEqual(pf.schema_arrow,A.SCHEMA)
                self.assertEqual(pf.read().to_pylist(),[row])

if __name__=="__main__":unittest.main()
