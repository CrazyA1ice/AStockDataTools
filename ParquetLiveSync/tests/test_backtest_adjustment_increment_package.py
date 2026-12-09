from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_adjustment_increment_package as A

class IncrementPackageTests(unittest.TestCase):
    def fixture(self,dr=1.1):
        d0,d1,d2=date(2023,12,1),date(2026,9,30),date(2026,10,8)
        factors={date(1900,1,1):1.,d0:2.,d1:2.2}
        events={d0:{"dr":2.},d1:{"dr":dr},d2:{"dr":1.05}}
        prior=A.I.review(factors,events,d2)
        prior.update(file="snapshot.parquet",sha256="a"*64)
        return factors,events,d2,prior

    def test_replay_append_only_and_parquet_roundtrip(self):
        f,e,asof,prior=self.fixture()
        rows,blocked=A.replay_symbol("SH600001",f,e,asof,prior)
        self.assertEqual(len(rows),1)
        self.assertEqual(blocked,[])
        self.assertAlmostEqual(rows[0]["hfq_factor"],2.31)
        self.assertEqual(rows[0]["d"],asof)
        self.assertFalse(rows[0]["formal_admission"])
        table=A.pa.Table.from_pylist(rows,schema=A.SCHEMA)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"candidate.parquet"
            A.pq.write_table(table,p,compression="zstd")
            self.assertTrue(A.pq.read_table(p).equals(table))

    def test_quarantine_exact_post_cutoff_events(self):
        f,e,asof,prior=self.fixture(1.2)
        rows,blocked=A.replay_symbol("SH600001",f,e,asof,prior)
        self.assertEqual(rows,[])
        self.assertEqual(len(blocked),1)
        self.assertEqual(blocked[0]["day"],str(asof))
        self.assertEqual(blocked[0]["status"],"RECENT_OVERLAP_CONFLICT")
        self.assertEqual(blocked[0]["recent_factor_conflicts"],["2026-09-30"])

    def test_changed_candidate_rejected(self):
        f,e,asof,prior=self.fixture()
        prior["candidates"][0]["candidate_hfq_factor"]=99.
        with self.assertRaisesRegex(ValueError,"PACKAGE_REPLAY"):
            A.replay_symbol("SH600001",f,e,asof,prior)

    def test_full_scope_and_flat_reconciliation(self):
        f,e,asof,prior=self.fixture()
        s="SH600001"
        doc={"format":"backtest_adjustment_increment_candidate_v1","cutoff":str(A.I.CUTOFF),
             "formal_market_files_written":False,"formal_factor_files_written":False,
             "event_coverage_certified":False,"historical_pit_certified":False,
             "results":{s:prior},"symbols_reviewed":1,"counts":{A.I.READY:1},
             "candidate_events":1,"candidate_symbols":1,
             "candidates":[{"symbol":s,**r} for r in prior["candidates"]]}
        self.assertEqual(A.validate_report(doc,[s]),doc["results"])
        with self.assertRaisesRegex(ValueError,"PACKAGE_SYMBOL_SCOPE"):
            A.validate_report(doc,[s,"SZ000001"])
        doc["candidates"]=[]
        with self.assertRaisesRegex(ValueError,"PACKAGE_FLAT_RECONCILIATION"):
            A.validate_report(doc,[s])

if __name__=="__main__":unittest.main()
