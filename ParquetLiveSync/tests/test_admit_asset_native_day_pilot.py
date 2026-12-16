import sys,tempfile,unittest
from datetime import datetime
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import admit_asset_native_day_pilot as D

def row(y,m,d,h=15):
    return dict(ts=int(datetime(y,m,d,h,tzinfo=D.A.UTC8).timestamp()*1000),
        symbol="SH510300",open=1.,high=1.,low=1.,close=1.,volume=10.,amount=10.)

class NativeDayTests(unittest.TestCase):
    def test_annual_monthly_partition(self):
        r=[row(2025,12,31),row(2026,11,30),row(2026,12,15)]
        self.assertEqual(D.partition_days(r,"510300.SH"),{"2025":[r[0]],"2026-11":[r[1]],"2026-12":[r[2]]})
    def test_duplicate_date_weekend_and_invalid_price(self):
        for rows in ([row(2026,12,15,9),row(2026,12,15)],
                     [row(2026,12,13)],[dict(row(2026,12,15),high=.5)]):
            with self.assertRaises(ValueError):D.partition_days(rows,"510300.SH")
    def test_exclusive_creation_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"day"/"2026-12.parquet"
            D.write_new(p,b"exact")
            D.write_new(p,b"exact")
            with self.assertRaises(ValueError):D.write_new(p,b"changed")
            self.assertEqual(p.read_bytes(),b"exact")
            p2=p.with_name("2026-11.parquet")
            p2.with_name(p2.name+".day-first-part").write_bytes(b"resume")
            D.write_new(p2,b"resume")
            self.assertEqual(p2.read_bytes(),b"resume")
    def test_arrow_native_values_preserved(self):
        r=[row(2026,12,15)]
        self.assertEqual(D.ST.decode(D.render(r)).to_pylist(),r)
if __name__=="__main__":unittest.main()
