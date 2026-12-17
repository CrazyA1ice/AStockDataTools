import sys,tempfile,unittest
from datetime import datetime,date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import catchup_asset_recent_day as T

def row(d):
    return dict(ts=int(datetime(d.year,d.month,d.day,15,tzinfo=T.A.UTC8).timestamp()*1000),
        symbol="SH510300",**{f:1.0 for f in T.ST.FIELDS})

class CatchupTests(unittest.TestCase):
    def test_merge_keeps_old_and_reports_missing(self):
        anchor=row(date(2026,11,27));prior=row(date(2026,11,26))
        fresh=[anchor,row(date(2026,12,1)),row(date(2026,12,2))]
        old={"2026-11":(b"old",[prior,anchor])}
        parts,missing=T.merge(old,anchor,fresh,"510300.SH")
        self.assertNotIn("2026-11",parts)
        self.assertEqual(parts["2026-12"],(fresh[1:],2))
        self.assertIn("2026-11-30",missing)
        with self.assertRaises(ValueError):T.merge(old,anchor,[dict(anchor,volume=2.)]+fresh[1:],"510300.SH")
    def test_old_backup_and_target_scope(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);extra=p/"extra";folder=p/"work";(folder/"old").mkdir(parents=True)
            target=extra/"etf/day/510300.SH";target.mkdir(parents=True)
            raw=T.D.render([row(date(2026,11,13))]);(target/"2026-11.parquet").write_bytes(raw)
            control,error=T.prepare_old(extra,folder,"etf","510300.SH")
            self.assertIsNone(error);self.assertEqual(control["last_date"],"2026-11-13")
            self.assertEqual(T.read_old(folder,"510300.SH",control)[0]["2026-11"][0],raw)
            (target/"2026.parquet").write_bytes(raw)
            self.assertEqual(T.prepare_old(extra,folder,"etf","510300.SH")[1],"DAY_LAYOUT_REVIEW")
    def test_index_and_preserve_dat(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);day=p/"dat/SH/86400";day.mkdir(parents=True)
            out=p/"work";(out/"dat-preimages").mkdir(parents=True)
            f=day/"510300.DAT";f.write_bytes(b"original")
            idx=T.dat_index(p/"dat",["510300.SH","000300.SH"])
            self.assertEqual(idx["510300.SH"],[f]);self.assertEqual(idx["000300.SH"],[])
            r=T.preserve_dat(out,"510300.SH",idx["510300.SH"])
            self.assertEqual(T.P.sha(Path(r["backup"])),r["sha256"])
            f.write_bytes(b"changed")
            with self.assertRaises(ValueError):T.preserve_dat(out,"510300.SH",idx["510300.SH"])
if __name__=="__main__":unittest.main()
