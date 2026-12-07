"""Pure planning regressions: no QMT, PyArrow or market access."""
import sys
import hashlib
import json
import tempfile
from pathlib import Path
from datetime import date
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_source_pilot as P

class ExactGapPilotTests(unittest.TestCase):
    def test_only_unrepaired_daily_keys(self):
        rows=[{"day":"2025-01-02","symbol":"SH600000","classification":"UNKNOWN_NO_TRADED_SOURCE"},
              {"day":"2025-01-03","symbol":"SH600000","classification":"REPAIRED_REAL_TRADED_DAY"}]
        self.assertEqual(P.groups(rows,day=True),{("2025","SH600000"):{date(2025,1,2)}})
    def test_minute_only_absent_positive_reference(self):
        def r(s,d,c,p,bj=False,nine=False):
            return dict(symbol=s,day=d,classification=c,formal_day_positive=p,bj_history_window=bj,prior_nine=nine)
        rows=[r("BJ920088","2026-10-14","ABSENT",True,True),
              r("BJ920088","2026-10-15","ABSENT",False,True),
              r("BJ920088","2026-10-16","LEGACY_240",True,True),
              r("SH605336","2026-11-25","ABSENT",True,nine=True),
              r("SH600000","2026-11-25","ABSENT",True)]
        self.assertEqual(P.groups(rows,day=False),{
            ("2026-10","BJ920088"):{date(2026,10,14)},
            ("2026-11","SH605336"):{date(2026,11,25)}})
    def test_newest_then_unattempted_then_coverage(self):
        jobs={("2011","SH600000"):{1,2,3},("2025","SH600001"):{1},
              ("2025","SH600002"):{1,2},("2025","SH600003"):{1,2,3}}
        self.assertEqual(P.rank(jobs,{("2025","SH600003")}),
            [("2025","SH600002"),("2025","SH600001"),("2025","SH600003"),("2011","SH600000")])
    def test_month_scoped_selection_does_not_spill_into_october(self):
        octjob=("2026-10","BJ920088")
        novjob=("2026-11","BJ920088")
        reviewed=("2026-11","SH605336")
        attempted=("2026-11","BJ920089")
        jobs={octjob:{1,2},novjob:{1},reviewed:{1},attempted:{1,2}}
        self.assertEqual(P.select_minute_jobs(jobs,{attempted},{reviewed},download_budget=30,month="2026-11"),[novjob])
        self.assertEqual(P.select_minute_jobs(jobs,{attempted},{reviewed},download_budget=30,month="2026-10"),[octjob])
        self.assertEqual(P.select_minute_jobs(jobs,{attempted,novjob},{reviewed},download_budget=30,month="2026-11"),[])
        with self.assertRaisesRegex(ValueError,"MINUTE_MONTH_SCOPE"):
            P.select_minute_jobs(jobs,set(),set(),download_budget=30,month="2026-12")

    def test_invalid_symbol_fails(self):
        with self.assertRaisesRegex(ValueError,"BAD_SYMBOL"):
            P.groups([dict(symbol="bad",day="2025-01-02",classification="UNKNOWN")],day=True)
    def test_attempt_receipts_separate_day_and_minute(self):
        p=Path("work")
        self.assertEqual(P.attempt_path(p,"day","2025","SH600000"),
                         p/"download_attempts"/"2025-SH600000.json")
        self.assertEqual(P.attempt_path(p,"minute","2026-10","BJ920088"),
                         p/"exact_gap_minute_download_attempts"/"2026-10-BJ920088.json")

    def test_reviewed_cache_only_conflict_is_not_reselected(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            folder=work/"exact-source-pilot-test"
            folder.mkdir()
            key=("2026-11","SH605336")
            jobs={key:{date(2026,11,25)}}
            report={"day_sha256":{"2026-11":"day"},"minute_sha256":{"2026-11":"minute"}}
            record={"month":key[0],"symbol":key[1],"target_days":1,
                    "formal_day_sha256":"day","formal_minute_sha256":"minute",
                    "records":[{"day":"2026-11-25","classification":"UNRESOLVED:open mismatch"}]}
            doc={"summary":{"format":"exact_gap_source_pilot_v1","formal_market_files_written":False},
                 "minute":[record]}
            p=folder/"receipt.json"
            def save():
                p.write_text(json.dumps(doc),encoding="utf-8")
            save()
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),{key})
            record["formal_minute_sha256"]="stale"
            save()
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),set())
            record["formal_minute_sha256"]="minute"
            record["records"]=[]
            save()
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),set())

    def test_verified_candidate_receipt_requires_matching_file_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            folder=work/"exact-source-pilot-test"
            folder.mkdir()
            key=("2026-11","BJ920000")
            jobs={key:{date(2026,11,25)}}
            report={"day_sha256":{"2026-11":"day"},"minute_sha256":{"2026-11":"minute"}}
            content=b"synthetic candidate digest test"
            doc={"summary":{"format":"exact_gap_source_pilot_v1","formal_market_files_written":False,
                            "1min_private_candidate_sha256":hashlib.sha256(content).hexdigest()},
                 "minute":[{"month":key[0],"symbol":key[1],"target_days":1,
                            "formal_day_sha256":"day","formal_minute_sha256":"minute",
                            "records":[{"day":"2026-11-25","classification":"VERIFIED_PRIVATE_241"}]}]}
            (folder/"receipt.json").write_text(json.dumps(doc),encoding="utf-8")
            candidate=folder/"1min-candidates.parquet"
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),set())
            candidate.write_bytes(content)
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),{key})
            candidate.write_bytes(b"tampered")
            self.assertEqual(P.reviewed_minute_jobs(work,jobs,report),set())

if __name__=="__main__":
    unittest.main()
