import sys,tempfile,unittest
from pathlib import Path
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import append_asset_recent_day_pilot as R

def row(d):
    return dict(ts=int(datetime(d.year,d.month,d.day,15,tzinfo=R.A.UTC8).timestamp()*1000),
        symbol="SH510300",**{f:1.0 for f in R.ST.FIELDS})

class RecentAppendTests(unittest.TestCase):
    def test_merge_exact_overlap_and_dates(self):
        fresh=[row(d) for d in R.dates()]
        old=[row(R.C.START-R.timedelta(days=1)),fresh[0]]
        nov,dec=R.merge(old,fresh,"510300.SH")
        self.assertEqual(nov[:2],old)
        self.assertEqual(len(nov)+len(dec)-len(old),23)
        with self.assertRaises(ValueError):R.merge(old,fresh[:-1],"510300.SH")
        with self.assertRaises(ValueError):R.merge(old,[dict(fresh[0],volume=2.)]+fresh[1:],"510300.SH")
    def test_replace_only_exact_preimage(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"old.parquet";p.write_bytes(b"old")
            R.replace(p,b"old",b"new");R.replace(p,b"old",b"new")
            self.assertEqual(p.read_bytes(),b"new")
            with self.assertRaises(ValueError):R.replace(p,b"other",b"changed")
            self.assertEqual(p.read_bytes(),b"new")
if __name__=="__main__":unittest.main()
