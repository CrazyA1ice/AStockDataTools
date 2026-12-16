import sys,tempfile,unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import asset_cache_private_stage as S
import plan_asset_backfill as P

class PrivateStageTests(unittest.TestCase):
    def test_summary_keeps_validated_values_only(self):
        codes=["510300.SH","510500.SH"]
        def norm(code,frame,**kw):
            if code==codes[1]:raise ValueError("invalid")
            return frame
        rows=[{"ts":1797292800000}]
        retained={}
        r=P.summarize_frames({codes[0]:rows},codes,"1min",date(2026,12,1),P.TARGET,norm,retained=retained)
        self.assertEqual(retained,{codes[0]:rows})
        self.assertEqual(r[codes[1]]["status"],"NATIVE_VALIDATION_FAILED")
    def test_real_private_file_and_pin(self):
        code="510300.SH";digest="a"*64
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);folder=S.stage_folder(out,digest);folder.mkdir()
            samples={"etf":[code],"index":["000001.SH"]}
            findings={};stage={}
            for kind,codes in samples.items():
                findings[kind]={};stage[kind]={}
                for period in P.API:
                    start,end=P.windows(period)
                    retained={}
                    review={c:dict(status="NO_OBSERVED_CACHE_ROWS",rows=0) for c in codes}
                    if kind=="etf" and period=="day":
                        ts=int(P.datetime(2026,12,15,15,tzinfo=P.A.UTC8).timestamp()*1000)
                        row=dict(ts=ts,symbol="SH510300",**{k:1.0 for k in S.FIELDS})
                        retained={code:[row]}
                        review={code:dict(status="NATIVE_ROWS_OBSERVED",rows=1,first_date="2026-12-15",last_date="2026-12-15",observed_days=1)}
                    findings[kind][period]=dict(start=str(start),end=str(end),records=review)
                    stage[kind][period]=S.persist(folder,kind,period,codes,start,end,retained,review)
            doc=dict(status="BOUNDED_NATIVE_CACHE_PROBE",plan_sha256=digest,private_stage_format=S.FORMAT,
                private_stage=stage,findings=findings,private_stage_rows=1,formal_admission_authorized=False,
                formal_files_written=False,history_download_calls=0,source_units_certified=False,
                historical_completeness_certified=False)
            self.assertTrue(S.validate_result(out,digest,doc,samples,P.windows))
            (folder/"etf-day.parquet").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError,"CONTENT_PIN"):S.validate_result(out,digest,doc,samples,P.windows)
    def test_unrequested_and_duplicate_timestamp_blocked(self):
        with self.assertRaises(ValueError):S.partition(["510300.SH"],{"510500.SH":[]},{"510300.SH":{"status":"NO_OBSERVED_CACHE_ROWS"}})
        row=dict(ts=int(P.datetime(2026,12,15,15,tzinfo=P.A.UTC8).timestamp()*1000),symbol="SH510300",**{k:1.0 for k in S.FIELDS})
        with self.assertRaisesRegex(ValueError,"TIMESTAMP_ORDER"):S.check_rows([row,row],"510300.SH",date(2026,12,1),P.TARGET)
    def test_legacy_reuse_without_fake_stage(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);digest="b"*64
            self.assertFalse(S.validate_result(out,digest,{},None,None))
            S.stage_folder(out,digest).mkdir()
            with self.assertRaises(ValueError):S.validate_result(out,digest,{},None,None)
if __name__=="__main__":unittest.main()
