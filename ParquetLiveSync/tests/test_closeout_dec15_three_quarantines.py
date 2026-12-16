import hashlib,json,sys,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import closeout_dec15_three_quarantines as C

class Dec15Tests(unittest.TestCase):
    def test_empty_cache_retains_quarantine(self):
        def admit(*args):self.fail("unexpected admission")
        rows,tables=C.review({},lambda f:dict(grid="EMPTY_CACHE"),admit)
        self.assertEqual(len(rows),3);self.assertFalse(tables)
        self.assertTrue(all(r["status"]=="SOURCE_DATE_UNAVAILABLE" and not r["minute_usable"]
            and not r["confirmed_suspension"] and r["prohibit_fill"] for r in rows))
    def test_only_exact_grid_admitted_privately(self):
        frames={C.CODES[0]:"EXACT_241",C.CODES[1]:"ONLY_0930_MISSING"}
        rows,tables=C.review(frames,lambda f:dict(grid=f or "EMPTY_CACHE"),
            lambda c,f:SimpleNamespace(num_rows=241))
        self.assertEqual(len(tables),1)
        self.assertEqual([r["status"] for r in rows],["STRICT_241_PRIVATE_CANDIDATE",
            "INCOMPLETE_OR_INVALID_GRID","SOURCE_DATE_UNAVAILABLE"])
        self.assertFalse(rows[0]["minute_usable"])
    def test_unrequested_response_and_failed_gate(self):
        with self.assertRaisesRegex(ValueError,"RESPONSE_SCOPE"):
            C.review({"600000.SH":None},lambda x:{},lambda *a:None)
        def bad(*a):raise ValueError("strict DAY mismatch")
        rows,tables=C.review({C.CODES[0]:1},lambda f:dict(grid="EXACT_241" if f else "EMPTY_CACHE"),bad)
        self.assertEqual(rows[0]["status"],"STRICT_REVIEW_BLOCKED")
        self.assertFalse(tables)
    def intent(self):
        return dict(format=C.FORMAT,day=C.DAY,run_receipt_sha256=C.RUN_SHA,
            daily_candidate_sha256=C.DAILY_SHA,gate_sha256=C.GATE_SHA,
            symbols=list(C.SYMBOLS),qmt_download_calls=0,calibration_sha256="a"*64,
            minute_ledger_sha256="b"*64)
    def test_interrupted_intent_does_not_invent_cache_outcome(self):
        raw=json.dumps(self.intent()).encode()
        result=C.interrupted_receipt(raw)
        self.assertEqual(result["intent_sha256"],hashlib.sha256(raw).hexdigest())
        self.assertIsNone(result["original_cache_calls"])
        self.assertEqual(result["new_cache_calls"],0)
        self.assertEqual(result["status_counts"],{"INTERRUPTED_ATTEMPT_UNVERIFIED":3})
        self.assertTrue(all(not r["minute_usable"] and r["prohibit_fill"]
            and not r["confirmed_suspension"] for r in result["records"]))
    def test_bad_intent_refused(self):
        for field,value in (("symbols",["SH600000"]),("qmt_download_calls",1),
            ("minute_ledger_sha256","bad"),("gate_sha256","a"*64)):
            d=self.intent();d[field]=value
            with self.assertRaisesRegex(ValueError,"DEC15_INTENT_SCOPE"):
                C.interrupted_receipt(json.dumps(d).encode())
if __name__=="__main__":unittest.main()
