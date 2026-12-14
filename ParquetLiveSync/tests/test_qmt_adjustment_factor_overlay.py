from datetime import date, datetime
from pathlib import Path
import json
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qmt_adjustment_factor_overlay as F
import backtest_adjustment_increment_candidate as I

class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.base={date(1900,1,1):1.,date(2025,6,1):2.}
        self.event=date(2026,10,8)
        self.events={date(2025,6,1):2.,self.event:1.05}
        self.asof=date(2026,11,1)

    def test_parity_with_accepted_gate(self):
        for f,e in ((self.base,self.events),(self.base,{**self.events,date(2025,6,1):1.5}),
                    ({date(1900,1,1):1.},{self.event:1.05}),(self.base,{})):
            original=I.review(f,{d:{"dr":v} for d,v in e.items()},self.asof)
            new=F.candidate_chain(f,e,self.asof)
            self.assertEqual(original["status"],new["status"])
            self.assertEqual([x["candidate_hfq_factor"] for x in original["candidates"]],
                             [x["hfq_factor"] for x in new["candidates"]])

    def test_recompute_not_double_count(self):
        old=F.candidate_chain(self.base,self.events,self.asof)
        new=F.candidate_chain(self.base,{**self.events,date(2026,11,8):1.1},date(2026,11,9))
        old.update(snapshot_asof="2026-11-01",snapshot_sha256="a"*64)
        new.update(snapshot_asof="2026-11-09",snapshot_sha256="b"*64)
        result,status=F.transition(old,new)
        self.assertEqual(status,F.READY)
        self.assertEqual(len(result["candidates"]),2)
        self.assertAlmostEqual(result["candidates"][-1]["hfq_factor"],2*1.05*1.1)
        self.assertEqual(F.transition(result,result)[1],"UNCHANGED")

    def test_conflict_and_disappearing_event_fail_closed(self):
        old=F.candidate_chain(self.base,self.events,self.asof)
        old.update(snapshot_asof="2026-11-01",snapshot_sha256="a"*64)
        changed={**old,"snapshot_sha256":"b"*64}
        r,status=F.transition(old,changed)
        self.assertEqual(status,"SAME_DAY_SNAPSHOT_CONFLICT")
        self.assertEqual(r["candidates"],[])
        self.assertEqual(r["previous_candidates"],old["candidates"])
        absent={"status":"EMPTY_SNAPSHOT_UNKNOWN","candidates":[],"snapshot_asof":"2026-11-02","snapshot_sha256":None}
        r,status=F.transition(old,absent)
        self.assertEqual(status,"PRIOR_CANDIDATE_CHANGED_OR_MISSING")
        self.assertEqual(r["candidates"],[])
        self.assertEqual(F.transition(old,{**absent,"snapshot_asof":"2026-10-31"})[1],"OLDER_SNAPSHOT_IGNORED")

    def test_exact_event_clock_and_disabled(self):
        t=int(datetime(2026,10,8,tzinfo=F.L.UTC8).timestamp()*1000)
        row={"symbol":"600001.SH","item":"divid_factors","asof":str(self.asof),
             "payload_json":json.dumps({"_index":"20261008","time":t,"dr":1.05})}
        self.assertEqual(F.parse_events([row],"SH600001",self.asof),{self.event:1.05})
        with self.assertRaisesRegex(ValueError,"OVERLAY_EVENT_VALUE"):
            F.parse_events([row,row],"SH600001",self.asof)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(F.refresh(Path(d)/"qmt_extra",Path(d),"600001.SH",self.asof,None),{"status":"NOT_ENABLED"})

if __name__=="__main__":unittest.main()
