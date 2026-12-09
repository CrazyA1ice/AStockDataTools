"""Pure receipt-based closeout tests, no QMT or formal data."""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_closeout as C

class CloseoutTests(unittest.TestCase):
    def test_reason_classes(self):
        for message,expected in [
            ("UNRESOLVED:ValueError:QMT_STOCK_DAY_MISMATCH", "QMT_DATE_UNAVAILABLE"),
            ("UNRESOLVED:QMT_NOT_EXACT_241_GRID","QMT_INCOMPLETE_GRID"),
            ("UNRESOLVED:Independent official DAY materialized OHLC discrepancy: open","OPEN_PRICE_CONFLICT"),
            ("UNRESOLVED:QMT materialized minute extrema exceed official DAY envelope","EXTREMA_CONFLICT"),
            ("VERIFIED_PRIVATE_241","VERIFIED_PRIVATE_PENDING"),
            ("UNRESOLVED:other","OTHER_UNRESOLVED")]:
            self.assertEqual(C.reason_class(message),expected)
    def test_unverified_and_conflicting_are_not_promoted(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            month="2026-11";symbol="BJ920000";d="2026-11-25"
            jobs={(month,symbol):{date.fromisoformat(d)}}
            report={"day_sha256":{month:"day"},"minute_sha256":{month:"minute"}}
            def write(name,status,digest="minute"):
                folder=work/("exact-source-pilot-"+name);folder.mkdir()
                doc={"summary":{"format":"exact_gap_source_pilot_v1","formal_market_files_written":False},
                     "minute":[{"month":month,"symbol":symbol,"formal_day_sha256":"day",
                                "formal_minute_sha256":digest,"target_days":1,
                                "records":[{"day":d,"classification":status}]}]}
                (folder/"receipt.json").write_text(json.dumps(doc),encoding="utf-8")
            write("stale","UNRESOLVED:QMT_STOCK_DAY_MISMATCH","old")
            write("unproven","VERIFIED_PRIVATE_241")
            self.assertEqual(C.classify(work,jobs,report),{month:{"NO_COMPLETE_PROBE_EVIDENCE":1}})
            write("missing","UNRESOLVED:QMT_STOCK_DAY_MISMATCH")
            self.assertEqual(C.classify(work,jobs,report),{month:{"QMT_DATE_UNAVAILABLE":1}})
            write("conflict","UNRESOLVED:QMT_NOT_EXACT_241_GRID")
            self.assertEqual(C.classify(work,jobs,report),{month:{"CONFLICTING_PROBE_EVIDENCE":1}})

if __name__=="__main__":
    unittest.main()
