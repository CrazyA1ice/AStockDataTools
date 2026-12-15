"""Pure exact handoff and single-key gate tests."""
import sys
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import seal_exact_minute_handoff as H

class HandoffTests(unittest.TestCase):
    def fixture(self):
        classes={};reviews={};committed=set();i=0
        for month,counts in H.EXPECTED.items():
            for prior,n in counts.items():
                for j in range(n):
                    i+=1;k=(month+"-26",f"BJ{i:06d}");classes[k]=prior
                    if prior=="QMT_DATE_UNAVAILABLE":continue
                    if prior=="EXTREMA_CONFLICT" or j==0:
                        status=H.Q.QUOTE
                    elif j==1:status="STILL_UNRESOLVED"
                    else:status="GRID_STILL_UNRESOLVED"
                    reviews[k]=dict(status=status,prior_class=prior,reason=H.OPEN_ERROR if status=="STILL_UNRESOLVED" else None)
            for j in range(35 if month=="2026-10" else 13):
                i+=1;k=(month+"-26",f"BJ{i:06d}");committed.add(k)
                reviews[k]=dict(status=H.Q.STRICT,prior_class="QMT_INCOMPLETE_GRID")
        return classes,reviews,committed
    def test_partition_and_consumer_contract(self):
        c,r,k=self.fixture();rows=H.build_rows(c,r,k)
        self.assertEqual(len(rows),2737)
        self.assertTrue(all(x["prohibit_fill"] and x["day_positive"] and not x["minute_usable"]
                            and not x["confirmed_suspension"] for x in rows))
        self.assertFalse({(x["day"],x["symbol"]) for x in rows}&k)
    def test_reject_missing_review_and_changed_class(self):
        c,r,k=self.fixture();r.pop(next(iter(r)))
        with self.assertRaisesRegex(ValueError,"REVIEW_SCOPE"):H.build_rows(c,r,k)
        c,r,k=self.fixture();next(iter(r.values()))["prior_class"]="wrong"
        with self.assertRaisesRegex(ValueError,"PRIOR_CLASS"):H.build_rows(c,r,k)
    def test_reject_unproven_opening_reason(self):
        c,r,k=self.fixture()
        next(v for v in r.values() if v["status"]=="STILL_UNRESOLVED")["reason"]="unknown"
        with self.assertRaisesRegex(ValueError,"UNEXPECTED_REVIEW"):H.build_rows(c,r,k)
    def test_opening_probe_strict_first_and_narrow_only(self):
        day=date(2026,10,14);code="920001.BJ";key=(str(day),"BJ920001")
        table=SimpleNamespace(num_rows=241,to_pylist=lambda:[{"key":key}]*241)
        U=SimpleNamespace(BJ_DAILY_GATE="gate",_native_cache_day=Mock(return_value=[]),
                          normal_qmt_day=Mock(return_value=table))
        M=SimpleNamespace(grid_type=lambda rows:"NATIVE_241",key=lambda r:r["key"])
        valid=SimpleNamespace(valid=lambda r:True)
        args=(U,M,valid,None,code,day,{}, {})
        with patch.object(H,"narrow_replay") as narrow:
            self.assertEqual(H.probe_one(*args)[0],"STRICT_PRIVATE_CANDIDATE")
            narrow.assert_not_called()
            U.normal_qmt_day.side_effect=ValueError(H.R.EXTREMA)
            with self.assertRaises(ValueError):H.probe_one(*args)
            narrow.assert_not_called()
            U.normal_qmt_day.side_effect=ValueError(H.OPEN_ERROR)
            narrow.return_value=(table,{"classification":H.ADVISORY})
            self.assertEqual(H.probe_one(*args)[0],"NARROW_OPEN_PRIVATE_CANDIDATE")
            narrow.assert_called_once()
        self.assertEqual(U._native_cache_day.call_count,3)
    def test_interrupted_intent_without_candidate_is_not_read_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);key=("2026-10-14","BJ920001")
            intent=folder/"intent.json"
            intent.write_text(json.dumps(dict(key=list(key),minute_report_sha256=H.REPORT_SHA,
                calibration_sha256="a"*64,cache_read_budget=1,qmt_download_calls=0)),encoding="utf-8")
            before=intent.read_bytes()
            rec=H.interrupted_receipt(folder,key)
            self.assertEqual(rec["status"],"INTERRUPTED_ATTEMPT_UNVERIFIED")
            self.assertIsNone(rec["cache_reads"])
            self.assertEqual(rec["recovery_cache_reads"],0)
            self.assertIsNone(rec["candidate_sha256"])
            self.assertIsNone(rec["unsealed_candidate_sha256"])
            self.assertFalse(rec["append_authorized"])
            self.assertEqual(intent.read_bytes(),before)
            H.validate_open_receipt(folder,key,rec)
            self.assertEqual(list(folder.iterdir()),[intent])
    def test_interrupted_candidate_remains_unsealed_and_tamper_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);key=("2026-10-14","BJ920001")
            intent=folder/"intent.json"
            intent.write_text(json.dumps(dict(key=list(key),minute_report_sha256=H.REPORT_SHA,
                calibration_sha256="b"*64,cache_read_budget=1,qmt_download_calls=0)),encoding="utf-8")
            candidate=folder/"1min-candidate.parquet";candidate.write_bytes(b"unsealed")
            rec=H.interrupted_receipt(folder,key)
            self.assertEqual(rec["unsealed_candidate_sha256"],H.C.digest(candidate))
            self.assertIsNone(rec["candidate_sha256"])
            H.validate_open_receipt(folder,key,rec)
            self.assertEqual(candidate.read_bytes(),b"unsealed")
            candidate.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"INTERRUPTED_EVIDENCE_CHANGED"):
                H.validate_open_receipt(folder,key,rec)
    def test_interrupted_intent_binding_rejects_wrong_key_or_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);key=("2026-10-14","BJ920001")
            intent=folder/"intent.json"
            doc=dict(key=list(key),minute_report_sha256=H.REPORT_SHA,
                calibration_sha256="c"*64,cache_read_budget=1,qmt_download_calls=0)
            for field,value in (("key",["2026-10-14","BJ999999"]),("cache_read_budget",2),
                                ("minute_report_sha256","wrong"),("qmt_download_calls",1)):
                intent.write_text(json.dumps({**doc,field:value}),encoding="utf-8")
                with self.assertRaisesRegex(ValueError,"INTENT_BINDING"):
                    H.interrupted_receipt(folder,key)
if __name__=="__main__":unittest.main()
