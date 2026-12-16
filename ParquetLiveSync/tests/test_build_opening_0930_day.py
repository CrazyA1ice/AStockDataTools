import sys,tempfile,unittest
from pathlib import Path
from datetime import datetime,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import build_opening_0930_day as B
import extract_opening_0930_pilot as P

def raw(code):
    return [dict(ts=int(datetime.combine(P.DAY,time(m//60,m%60),P.UTC8).timestamp()*1000),
        symbol=code,open=10.,high=10.,low=10.,close=10.,volume=100.,amount=1000.) for m in P.GRID]

class DailyOpeningTests(unittest.TestCase):
    def test_partition_exact_and_quarantine_excluded(self):
        rows=[{"symbol":"SH600000"},{"symbol":"SZ000001"}]
        bad={"BJ920001":"missing"}
        meta=dict(stock_days_accepted=2,expected_stock_days=3,quarantined=bad,
            exact_symbol_partition=dict(expected=3,accepted=2,quarantine=1,
                accepted_symbol_sha256=B.symbols_sha(["SH600000","SZ000001"]),
                expected_symbol_sha256=B.symbols_sha(["SH600000","SZ000001","BJ920001"])))
        self.assertEqual(B.partition(rows,meta),meta["exact_symbol_partition"])
        for wrong in ([rows[0],rows[0]],[rows[0],{"symbol":"BJ920001"}],
                      [rows[0],{"symbol":"SZ000002"}]):
            with self.assertRaises(ValueError):B.partition(wrong,meta)
    def test_exact_midpoint_parity(self):
        rows=[{"symbol":"SH%06d"%i} for i in range(120)]
        sample=[rows[i] for i in P.sample_indexes(120,60)]
        self.assertTrue(B.sample_parity(rows,sample))
        sample[0]={"symbol":"bad"}
        with self.assertRaisesRegex(ValueError,"PILOT_PARITY"):B.sample_parity(rows,sample)
    def test_real_arrow_multiple_groups(self):
        import pyarrow as pa
        import pyarrow.parquet as pq
        schema=pa.schema([("ts",pa.int64()),("symbol",pa.string()),*[(f,pa.float64()) for f in P.FIELDS]])
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"test.parquet"
            data=raw("SH600000")+raw("SZ000001")
            pq.write_table(pa.Table.from_pylist(data,schema=schema),path,row_group_size=241)
            with pq.ParquetFile(path) as pf:
                result=B.extract_all(pf,P.DAY,2)
            self.assertEqual(result,[P.extract(data[:241]),P.extract(data[241:])])
            pq.write_table(pa.Table.from_pylist(data,schema=schema),path,row_group_size=240)
            with pq.ParquetFile(path) as pf:
                with self.assertRaises(ValueError):B.extract_all(pf,P.DAY,2)
if __name__=="__main__":unittest.main()
