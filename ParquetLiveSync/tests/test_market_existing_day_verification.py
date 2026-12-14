"""Read-only existing-target proof and fail-closed log admission tests."""
import copy
from datetime import date
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import market_existing_day_verification as E
import market_daily_verification as V

class ExistingTargetTests(unittest.TestCase):
    def proof(self):
        day="2026-12-07"
        labels={"week":"2026-12-04","month":"2026-11-30"}
        cutoffs={p:day for p in (*E.MINUTES,"day")}|labels
        return {"format":E.FORMAT,"status":"PASS","target":day,
                "cutoffs":cutoffs,"closed_labels":labels,"physical_sha_verified":True,
                "derived_source_sha_aligned":True,"daily_receipt_sha256":"a"*64,
                "accepted":5577,"expected":5577,"quarantined":0,
                "files":{p:{"sha256":"b"*64,"rows":10} for p in cutoffs},
                "formal_market_files_written":False,"cross_validation":"UNVERIFIED"}
    def log(self,doc):
        return ("MARKET_CATCHUP_TARGET_CHINA=2026-12-07\n"
                "MARKET_CATCHUP_LAST_ACCEPTED=2026-12-07\n"
                "MARKET_CATCHUP_ALREADY_AT_TARGET=TRUE\n"
                "MARKET_CATCHUP_EXISTING_VERIFICATION="+json.dumps(doc)+"\n")
    def test_closed_labels(self):
        self.assertEqual(E.closed_labels(["2026-11-30","2026-12-04","2026-12-07"],date(2026,12,7)),
                         {"week":"2026-12-04","month":"2026-11-30"})
        with self.assertRaisesRegex(ValueError,"TARGET_NOT_LATEST"):
            E.closed_labels(["2026-11-30","2026-12-04"],date(2026,12,7))
    def test_full_current_receipt_pass_but_cross_unverified(self):
        r=V.assess("EIGHT_PERIODS",0,self.log(self.proof()),expected_sources={"tencent"})
        self.assertEqual(r["data_validation"],"PASS")
        self.assertEqual(r["cross_validation"],"UNVERIFIED")
        self.assertEqual(r["verification_scope"],"EXISTING_COMMITTED_TARGET_READONLY")
    def test_quarantine_partial(self):
        p=self.proof();p.update(accepted=5576,quarantined=1,status="PARTIAL")
        self.assertEqual(V.assess("EIGHT_PERIODS",0,self.log(p))["data_validation"],"PARTIAL")
    def test_untrusted_or_failed_proof(self):
        for key,value in (("physical_sha_verified",False),("derived_source_sha_aligned",False),
                          ("daily_receipt_sha256","bad"),("accepted",True),("target","2026-12-04"),
                          ("files",{}),("cutoffs",{})):
            p=self.proof();p[key]=value
            self.assertEqual(V.assess("EIGHT_PERIODS",0,self.log(p))["data_validation"],"UNVERIFIED",key)
        self.assertEqual(V.assess("EIGHT_PERIODS",1,self.log(self.proof()))["data_validation"],"FAIL")
        self.assertEqual(V.assess("EIGHT_PERIODS",0,"MARKET_CATCHUP_ALREADY_AT_TARGET=TRUE")["data_validation"],"UNVERIFIED")
    def test_explicit_disagreement_not_masked(self):
        log=self.log(self.proof())+"MARKET_SOURCE_SAMPLE=tencent status=PRICE_DISAGREES agreed=0/1\n"
        self.assertEqual(V.assess("EIGHT_PERIODS",0,log)["cross_validation"],"FAIL")
    def test_receipt_partition_and_bj_gate(self):
        target=date(2026,12,7);d=str(target);m=d[:7];gate={"volume_factor":100}
        rec={"format":"f","date":d,"minute_grid_contract":"c","stock_days_accepted":1,
             "expected_stock_days":1,"quarantined":{},"rows":241,"sha256":"h",
             "expected_stockdays_by_market":{"BJ":1},"bj_daily_gate":gate}
        entry={"days":[d],"sources":["DAILY:"+d+":h"]}
        derived={"months":{p:{m:{"processed_days":[d]}} for p in E.MINUTES if p!="1min"}}
        self.assertEqual(E.daily_partition(rec,target,entry,derived,gate,"c","f"),(1,1,0))
        for key,value in (("rows",240),("bj_daily_gate",{}),("quarantined",{"x":"bad"})):
            x=copy.deepcopy(rec);x[key]=value
            with self.assertRaises(ValueError):E.daily_partition(x,target,entry,derived,gate,"c","f")

if __name__=="__main__":unittest.main()
