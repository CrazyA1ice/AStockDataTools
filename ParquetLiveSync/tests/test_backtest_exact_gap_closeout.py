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

    def test_pinned_narrow_append_preserves_remaining_receipt_evidence(self):
        P=C.P
        month="2026-11";symbol="BJ920001";day="2026-11-03";remaining="2026-11-04"
        keys=[[day,symbol]]+[[day,"BJ"+str(i).zfill(6)] for i in range(920002,920144)]
        proof=dict(repair_kind=P.NARROW_KIND,month=month,
            journal_sha256=P.NARROW_NOV_JOURNAL_SHA,patch_receipt_sha256=P.NARROW_NOV_PATCH_SHA,
            old_minute_sha256=P.NARROW_NOV_OLD_SHA,new_minute_sha256=P.NARROW_NOV_NEW_SHA,
            day_sha256=P.NARROW_NOV_DAY_SHA,transaction_folder=P.NARROW_NOV_TX,
            patch_folder=P.NARROW_NOV_PATCH,committed_keys=keys)
        report=dict(day_sha256={month:P.NARROW_NOV_DAY_SHA},
            minute_sha256={month:P.NARROW_NOV_NEW_SHA},exact_append_rebases=[proof])
        jobs={(month,symbol):{date.fromisoformat(remaining)}}
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp);folder=work/"exact-source-pilot-test";folder.mkdir()
            doc=dict(summary=dict(format="exact_gap_source_pilot_v1",formal_market_files_written=False),
                minute=[dict(month=month,symbol=symbol,formal_day_sha256=P.NARROW_NOV_DAY_SHA,
                    formal_minute_sha256=P.NARROW_NOV_OLD_SHA,target_days=2,
                    records=[dict(day=day,classification="UNRESOLVED:ValueError:Independent official DAY materialized OHLC discrepancy: open"),
                             dict(day=remaining,classification="UNRESOLVED:QMT_NOT_EXACT_241_GRID")])])
            receipt=folder/"receipt.json"
            receipt.write_text(json.dumps(doc),encoding="utf-8")
            self.assertEqual(C.classify(work,jobs,report),{month:{"QMT_INCOMPLETE_GRID":1}})
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),set(jobs))
            proof["journal_sha256"]="unrelated"
            self.assertEqual(C.classify(work,jobs,report),{month:{"NO_COMPLETE_PROBE_EVIDENCE":1}})
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),set())
            proof["journal_sha256"]=P.NARROW_NOV_JOURNAL_SHA
            doc["minute"][0]["records"][0]["classification"]="UNRESOLVED:QMT_STOCK_DAY_MISMATCH"
            receipt.write_text(json.dumps(doc),encoding="utf-8")
            self.assertEqual(C.classify(work,jobs,report),{month:{"NO_COMPLETE_PROBE_EVIDENCE":1}})

if __name__=="__main__":
    unittest.main()
