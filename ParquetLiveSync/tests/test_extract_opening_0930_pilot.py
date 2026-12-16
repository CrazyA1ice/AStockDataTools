import sys,unittest
from pathlib import Path
from datetime import datetime,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import extract_opening_0930_pilot as P

def rows():
    return [dict(ts=int(datetime.combine(P.DAY,time(m//60,m%60),P.UTC8).timestamp()*1000),
        symbol="SH600000",open=10.,high=10.,low=10.,close=10.,volume=100.,amount=1000.) for m in P.GRID]

class OpeningTests(unittest.TestCase):
    def test_single_price_candidate_not_execution(self):
        r=P.extract(rows())
        self.assertEqual(r["opening_price_candidate"],10.)
        self.assertEqual(r["opening_volume_candidate"],100.)
        self.assertFalse(r["auction_0925_verified"])
        self.assertFalse(r["execution_authorized"])
    def test_zero_and_mixed_turnover_never_candidate(self):
        for v,a,status in ((0.,0.,"ZERO_TURNOVER_QUOTE_ONLY"),(0.,100.,"MIXED_TURNOVER_UNVERIFIED")):
            data=rows();data[0].update(volume=v,amount=a)
            r=P.extract(data)
            self.assertEqual(r["quality_status"],status)
            self.assertIsNone(r["opening_price_candidate"])
            self.assertIsNone(r["opening_volume_candidate"])
            self.assertEqual(r["source_amount"],a)
    def test_range_not_inferred_clearing_price(self):
        data=rows();data[0].update(high=10.1,close=10.1)
        r=P.extract(data)
        self.assertEqual(r["quality_status"],"POSITIVE_TURNOVER_PRICE_RANGE")
        self.assertIsNone(r["opening_price_candidate"])
        self.assertEqual(r["opening_volume_candidate"],100.)
    def test_grid_and_identity_fail_closed(self):
        data=rows();data[0]["ts"]=data[1]["ts"]
        with self.assertRaisesRegex(ValueError,"GRID_LABELS"):P.extract(data)
        data=rows();data[1]["symbol"]="SH600001"
        with self.assertRaisesRegex(ValueError,"SYMBOL"):P.extract(data)
        with self.assertRaisesRegex(ValueError,"GRID_COUNT"):P.extract(rows()[1:])
    def test_sample_bounded_and_schema(self):
        self.assertEqual(len(set(P.sample_indexes(5574,60))),60)
        import pyarrow as pa
        table=pa.Table.from_pylist([P.extract(rows())],schema=P.schema())
        self.assertEqual(table.num_rows,1)
        self.assertEqual(table["auction_0925_verified"].to_pylist(),[False])
if __name__=="__main__":unittest.main()
