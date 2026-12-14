from datetime import date, datetime, timedelta
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_st_coverage_pilot as A

class CoveragePilotTests(unittest.TestCase):
    def test_board_selection_excludes_existing_and_bj(self):
        old={f"{prefix}{i:03}" for prefix in ("SH600","SZ000","SZ300","SH688") for i in range(10)}
        excluded={"SH600000","SZ000000","SZ300000","SH688000"}
        new=(old-{"SH600001"})|{"BJ920001"}
        result=A.choose(old,new,excluded)
        self.assertEqual(len(result),16)
        self.assertEqual(len(set(result)),16)
        self.assertTrue(set(result)<=old&new-excluded)
        self.assertEqual({g:sum(A.board(s)==g for s in result) for g in A.GROUPS},
                         {g:4 for g in A.GROUPS})
        with self.assertRaisesRegex(ValueError,"ST_PILOT_BOARD_SCOPE"):
            A.choose(old,{"SH600003"},set())

    def fixture(self):
        days=sorted(A.dates(date(2025,1,2),date(2025,1,13)))
        original={}
        for d in days:
            original[d]={"ts":int(datetime(d.year,d.month,d.day,tzinfo=A.L.UTC8).timestamp()*1000),
                         "open":10.,"high":10.1,"low":9.9,"close":10.,"volume":200000.,"amount":2000000.}
        raw={d:{**r,"tradestatus":"1","isST":"0","preclose":10.} for d,r in original.items()}
        return days,original,raw,{d:"a"*64 for d in days}

    def test_reconcile_exact_dates_and_unknown(self):
        d,original,raw,hashes=self.fixture()
        raw[d[0]]["isST"]="1"
        raw[d[1]]["isST"]=""
        del raw[d[2]]
        outside=date(2025,1,14)
        raw[outside]={**raw[d[0]],"isST":"1"}
        rows,c,gate,conflict=A.reconcile("SH600001",raw,original,hashes,"b"*64)
        self.assertIsNotNone(gate)
        self.assertFalse(conflict)
        self.assertEqual(c["ST_TRUE"],1)
        self.assertEqual(c["ST_UNKNOWN"],1)
        self.assertEqual(c["PROVIDER_DATE_ABSENT"],1)
        self.assertEqual(len(rows),len(d)-2)
        self.assertNotIn(outside,{r["d"] for r in rows})
        self.assertTrue(all(r["formal_day_sha256"]=="a"*64 for r in rows))

    def test_trade_status_conflict_blocks_entire_job(self):
        d,original,raw,hashes=self.fixture()
        raw[d[0]]["tradestatus"]="0"
        rows,c,gate,conflict=A.reconcile("SH600001",raw,original,hashes,"b"*64)
        self.assertTrue(conflict)
        self.assertEqual(rows,[])
        self.assertEqual(c["JOB_UNCALIBRATED_OR_CONFLICTING"],len(d))

    def test_insufficient_anchors_and_date_boundaries(self):
        d,original,raw,hashes=self.fixture()
        rows,c,gate,conflict=A.reconcile("SH600001",{d[0]:raw[d[0]]},original,hashes,"b"*64)
        self.assertEqual(rows,[])
        self.assertIsNone(gate)
        self.assertEqual(c["PROVIDER_DATE_ABSENT"],len(d)-1)
        self.assertEqual(A.dates(date(2026,12,4),date(2026,12,7)),{date(2026,12,4),date(2026,12,7)})

if __name__=="__main__":unittest.main()
