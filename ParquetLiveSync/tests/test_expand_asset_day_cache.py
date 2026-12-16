import sys,tempfile,unittest,hashlib
from pathlib import Path
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import expand_asset_day_cache as X

class ExpansionTests(unittest.TestCase):
    def test_cohorts_cover_missing_except_pilot_once(self):
        plan={"assets":{},"samples":{}}
        for k in X.A.KINDS:
            codes=["%06d.SH"%i for i in range(45)]
            plan["assets"][k]=[dict(symbol=c,classification="NO_LOCAL_FILES" if i else "ALL_PERIOD_FILES_PRESENT_NOT_COMPLETENESS") for i,c in enumerate(codes)]
            plan["samples"][k]=[codes[1]]
        groups=X.cohorts(plan)
        self.assertEqual(len(groups),3)
        for k in X.A.KINDS:
            self.assertEqual([len(g[k]) for g in groups],[20,20,3])
            self.assertEqual([c for g in groups for c in g[k]],["%06d.SH"%i for i in range(2,45)])
    def test_native_preview_and_existing_target_gate(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);extra=base/"extra";extra.mkdir();folder=base/"work";folder.mkdir();(folder/"native").mkdir()
            group={"etf":["510300.SH"],"index":["000300.SH"]}
            ident=X.identity(1,group)
            rows=[dict(ts=int(datetime(2025,12,31,15,tzinfo=X.A.UTC8).timestamp()*1000),symbol="SH510300",**{f:1. for f in X.ST.FIELDS})]
            raw=X.D.render(rows);name="etf-510300.SH.parquet";(folder/"native"/name).write_bytes(raw)
            doc=dict(**ident,records={"etf":{"510300.SH":dict(status="NATIVE_DAY_CANDIDATE",file=name,sha256=hashlib.sha256(raw).hexdigest(),rows=1)},
                "index":{"000300.SH":{"status":"NO_OBSERVED_CACHE_ROWS"}}},formal_files_written=False,historical_completeness_certified=False,qmt_cache_calls=2)
            X.P.write_once(folder/"capture.json",doc)
            manifest,bodies=X.make_preview(extra,folder,ident,doc)
            self.assertEqual(manifest["rows"],1);self.assertEqual(manifest["candidate_symbols"],1)
            path=extra/"etf/day/510300.SH/2025.parquet";X.D.write_new(path,bodies["etf/day/510300.SH/2025.parquet"])
            with self.assertRaisesRegex(ValueError,"DAY_TARGET_NOT_EMPTY"):X.make_preview(extra,folder,ident,doc)
            self.assertEqual(X.make_preview(extra,folder,ident,doc,resume=True)[0],manifest)
            (folder/"native"/name).write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError,"NATIVE_PIN"):X.make_preview(extra,folder,ident,doc,resume=True)
if __name__=="__main__":unittest.main()
