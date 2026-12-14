"""Historical exact DAY queue tests, no QMT or physical market writes."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_day_gap_queue as Q

def report(year,calendar,symbols,records):
    return {"format":"backtest_pr125_pr127_targeted_day_v1","year":year,
            "calendar_qmt_verified":True,"calendar":calendar,
            "sample_symbols":symbols,"records":records}

def row(symbol,day,classification="UNKNOWN_NO_TRADED_SOURCE"):
    return dict(symbol=symbol,day=day,classification=classification)

class DayQueueTests(unittest.TestCase):
    def test_notice_keys_excluded_not_deleted(self):
        s="SH600898"
        dates=["2025-01-10","2025-01-13","2025-02-10","2025-02-11"]
        d=report(2025,dates,[s],[row(s,x) for x in dates[1:]])
        out=Q.build({"2025":d},set())
        self.assertEqual(out["counts"],{"SUSPENDED_EXCHANGE_ISSUER_NOTICE":1,"DELISTED_EXCHANGE_NOTICE":2})
        self.assertEqual(out["jobs"],[])
        self.assertEqual(len(d["records"]),3)

    def test_rank_interior_without_treating_terminal_as_nontrading(self):
        dates=["2024-01-"+str(i).zfill(2) for i in range(2,12)]
        a,b,c="SH600001","SZ000001","SH600002"
        d=report(2024,dates,[a,b,c],[row(a,dates[0]),row(a,dates[3]),row(a,dates[4]),
                                     row(b,dates[-1]),row(c,dates[5])])
        out=Q.build({"2024":d},{("2024",c)})
        self.assertEqual(out["counts"],{"UNRESOLVED":5})
        self.assertEqual([j["symbol"] for j in out["priority_jobs"]],[a])
        j=out["priority_jobs"][0]
        self.assertEqual((j["interior_keys"],j["outside_observed_span_keys"],j["observed_days"]),(2,1,7))

    def test_conflicting_notice_stays_unresolved(self):
        s="SH600898"
        dates=["2025-01-10","2025-01-13","2025-02-10","2025-02-11"]
        d=report(2025,dates,[s],[row(s,dates[1]),row(s,dates[3])])
        out=Q.build({"2025":d},set())
        self.assertEqual(out["counts"],{"UNRESOLVED":2})

    def test_duplicate_gap_refused(self):
        s="SH600000";d="2024-01-02"
        with self.assertRaisesRegex(ValueError,"DAY_QUEUE_DUPLICATE_KEY"):
            Q.build({"2024":report(2024,[d],[s],[row(s,d),row(s,d)])},set())

if __name__=="__main__":unittest.main()
