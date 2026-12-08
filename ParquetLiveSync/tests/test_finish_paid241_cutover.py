"""Volume-only correction and protected transaction bridge regressions."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pyarrow as pa
import pyarrow.parquet as pq
import finish_paid241_cutover as F
import qmt_backtest_bulk_private as Q

DAY="2026-10-08"
def rows(symbol,legacy=False):
    return [{"ts":int(datetime(2026,10,8,h,m,tzinfo=Q.CN).timestamp()*1000),
        "symbol":symbol,"open":10.,"high":10.,"low":10.,"close":10.,
        "volume":10.,"amount":10000.}
        for h,m in sorted(Q.GRID-({(9,30)} if legacy else set()))]

def write(path,rs):
    pq.write_table(pa.Table.from_pylist(rs,schema=F.S.SCHEMA),path)

class FinishTests(unittest.TestCase):
    def test_01_exact_bj_only_volume_changed_no_fabricated_0930(self):
        with TemporaryDirectory() as d:
            p=Path(d);old=p/"old.parquet";new=p/"new.parquet"
            bj=rows("BJ920088",True);sh=rows("SH600000")
            write(old,bj+sh)
            n,c,g=F.scale_file(old,new,"1min",{(DAY,"BJ920088")},{},None)
            self.assertEqual((n,c),(481,240))
            after=pq.read_table(new).to_pylist()
            self.assertEqual(after[:240],[{**r,"volume":r["volume"]*100} for r in bj])
            self.assertEqual(after[240:],sh)
            self.assertEqual(g[(DAY,"BJ920088")][0],240)
    def test_02_derived_correction_preserves_rule_and_amount(self):
        with TemporaryDirectory() as d:
            p=Path(d);old=p/"old.parquet";new=p/"new.parquet"
            k=(DAY,"BJ920021");base=rows(k[1])
            rule={"volume_factor":1.,"amount_factor":1.}
            bars=F.D.aggregate_stock_day(base,"5min",one_minute_offset_ms=0)
            write(old,bars)
            n,c,g=F.scale_file(old,new,"5min",{k},{k:[241,2410.,2410000.]},rule)
            self.assertEqual((n,c),(48,48))
            self.assertEqual(pq.read_table(new).to_pylist(),[{**r,"volume":r["volume"]*100} for r in bars])
    def test_03_unexpected_bj_key_fails_before_formal_swap(self):
        with TemporaryDirectory() as d:
            p=Path(d);old=p/"old.parquet";new=p/"new.parquet"
            write(old,rows("BJ920000"));digest=F.sha(old)
            with self.assertRaisesRegex(ValueError,"UNEXPECTED_KEY"):
                F.scale_file(old,new,"1min",{(DAY,"BJ920001")},{},None)
            self.assertEqual(F.sha(old),digest)
    def test_04_derived_double_scaling_is_blocked(self):
        with TemporaryDirectory() as d:
            p=Path(d);old=p/"old.parquet";new=p/"new.parquet"
            k=(DAY,"BJ920021");bars=F.D.aggregate_stock_day(rows(k[1]),"5min",one_minute_offset_ms=0)
            write(old,[{**r,"volume":r["volume"]*100} for r in bars])
            with self.assertRaisesRegex(ValueError,"ORIGINAL_UNIT_DRIFT"):
                F.scale_file(old,new,"5min",{k},{k:[241,2410.,2410000.]},
                             {"volume_factor":1.,"amount_factor":1.})
    def test_05_transaction_requires_real_sha_overlap_and_correct_scope(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"tx.json"
            F.S._save(p,F.txdoc("5min","2026-11",None,"actual",None,10,"proof"))
            F.validate_prior(p,"5min","2026-11",{"actual"})
            with self.assertRaisesRegex(ValueError,"UNRELATED_PRIOR"):
                F.validate_prior(p,"5min","2026-11",{None,"wrong"})
            with self.assertRaisesRegex(ValueError,"UNRELATED_PRIOR"):
                F.validate_prior(p,"15min","2026-11",{"actual"})

if __name__=="__main__": unittest.main()
