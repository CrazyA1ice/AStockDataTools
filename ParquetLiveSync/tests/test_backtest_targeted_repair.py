"""Focused historical repair/consumer contract regressions. No QMT downloads."""
from datetime import date,datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pyarrow as pa
import pyarrow.parquet as pq
import backtest_targeted_day_repair as H
import backtest_targeted_market_contract as M
import update_market as U

SYMBOL="SH600000"
def bar(d,s=SYMBOL,volume=10000.,amount=100000.):
    return {"ts":int(datetime(d.year,d.month,d.day,tzinfo=H.L.UTC8).timestamp()*1000),
            "symbol":s,"open":10.,"high":10.,"low":10.,"close":10.,"volume":volume,"amount":amount}
def write(p,rows):
    p.parent.mkdir(parents=True,exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows,schema=H.S.SCHEMA),p)

class TargetedRepairTests(unittest.TestCase):
    def test_01_selection_uses_first_twelve_not_future(self):
        ds={date(2025,1,i):{"SH600000","SH600001","SZ000001","SZ000002"} for i in range(1,13)}
        ds[date(2025,1,13)]={"SH600099","SZ000099"}
        result=H.choose(ds,1)
        expected=tuple(min((s for s in ds[date(2025,1,1)] if s.startswith(ex)),
                     key=lambda s:(sha256(("PR093-EARLY-2024:"+s).encode()).hexdigest(),s))
                      for ex in ("SH","SZ"))
        self.assertEqual(result,expected)
    def test_02_unique_same_stock_year_calibration(self):
        original={date(2016,4,d):bar(date(2016,4,d)) for d in range(11,16)}
        raw={d:{**r,"volume":r["volume"]/100} for d,r in original.items()}
        gate=H.calibrate(original,raw)
        self.assertEqual((gate["volume_factor"],gate["amount_factor"]),(100.,1.))
        raw[date(2016,4,11)]["open"]=9.
        self.assertIsNone(H.calibrate(original,raw))
    def test_03_unknown_zero_and_lifecycle_not_fabricated(self):
        observed={date(2016,4,11):bar(date(2016,4,11)),date(2016,4,15):bar(date(2016,4,15))}
        gap=date(2016,4,12)
        self.assertEqual(H.classify(gap,None,None,observed,{}),"UNKNOWN_NO_TRADED_SOURCE")
        self.assertEqual(H.classify(gap,bar(gap,volume=0.,amount=0.),None,observed,{}),
                         "SOURCE_ZERO_TURNOVER_NOT_CONFIRMED_SUSPENSION")
        self.assertEqual(H.classify(date(2016,4,8),None,None,observed,{"OpenDate":"20160411"}),
                         "PRELISTING_PROVIDER_METADATA")
        self.assertEqual(H.classify(date(2016,4,18),None,None,observed,{"ExpireDate":"20160415"}),
                         "POST_EXPIRY_PROVIDER_METADATA")
        self.assertEqual(H.classify(gap,bar(gap),None,observed,{}),"TRADED_BUT_BASIS_UNPROVEN")
    def test_04_rollup_requires_both_existing_periods(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);a,b,c=(date(2016,4,d) for d in (11,12,13))
            old={SYMBOL:{a:bar(a),c:bar(c)}};candidate={(SYMBOL,b):bar(b)}
            agg=bar(c,volume=30000.,amount=300000.)
            for p in ("week","month"):write(base/p/"2016.parquet",[agg])
            ok,reasons,hashes=H.rollup_gate(base,2016,old,candidate)
            self.assertEqual(ok,set(candidate));self.assertEqual(len(hashes),2)
            write(base/"month"/"2016.parquet",[{**agg,"amount":100000.}])
            ok,reasons,_=H.rollup_gate(base,2016,old,candidate)
            self.assertFalse(ok);self.assertIn("MONTH_NOT_RECONCILED",reasons[(SYMBOL,b)])
    def test_05_annual_append_preserves_existing_values(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)/"market";path=base/"day"/"2016.parquet"
            a,b,c=(date(2016,4,d) for d in (11,12,13))
            old=[bar(a),bar(c),bar(a,"SZ000001")]
            write(path,old);digest=H.L.hash_file(path)
            self.assertEqual(H.apply_year(base,2016,[bar(b)],digest,Path(tmp)/"private"),1)
            self.assertEqual(pq.read_table(path).to_pylist(),old+[bar(b)])
            folder=Path(tmp)/"private"/"annual_repairs"/"2016"/digest
            self.assertEqual(H.L.hash_file(folder/("before-"+digest[:16]+".parquet")),digest)
            self.assertTrue((folder/"complete.json").is_file())
    def test_06_annual_existing_key_refused(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)/"market";path=base/"day"/"2016.parquet";r=bar(date(2016,4,11))
            write(path,[r]);digest=H.L.hash_file(path)
            with self.assertRaisesRegex(ValueError,"DAY_KEY_ALREADY_EXISTS"):
                H.apply_year(base,2016,[r],digest,Path(tmp)/"private")
            self.assertEqual(H.L.hash_file(path),digest)
    def test_07_exact_minute_grid_and_duplicate(self):
        d=date(2026,10,8)
        rs=[{**bar(d),"ts":int(datetime(d.year,d.month,d.day,h,m,tzinfo=H.L.UTC8).timestamp()*1000)}
            for h,m in sorted(M.Q.GRID)]
        self.assertEqual(M.grid_type(rs),"NATIVE_241")
        self.assertEqual(M.grid_type(rs[1:]),"LEGACY_240")
        self.assertEqual(M.grid_type(rs+[rs[0]]),"DUPLICATE_MINUTES")
        self.assertEqual(M.grid_type([]),"ABSENT")
        self.assertEqual(M.grid_type(rs[2:]),"INCOMPLETE_OR_WRONG_GRID")
    def test_08_exact_daily_partition_pass(self):
        ref={"SH600000":{},"BJ920000":{},"SZ000001":{}}
        r=U.verify_daily_symbol_partition(ref,["SH600000","BJ920000"],{"SZ000001":"missing"},482)
        self.assertEqual((r["expected"],r["accepted"],r["quarantine"]),(3,2,1))
    def test_09_daily_silent_drop_duplicate_overlap_wrong_count_rejected(self):
        ref={"SH600000":{},"BJ920000":{}}
        for accepted,bad,n in [(["SH600000"],{},241),
                              (["SH600000","SH600000"],{"BJ920000":"missing"},482),
                              (["SH600000"],{"SH600000":"bad","BJ920000":"bad"},241),
                              (["SH600000","BJ920000"],{},480)]:
            with self.subTest(accepted=accepted,bad=bad,n=n):
                with self.assertRaisesRegex(ValueError,"KEY_PARTITION_MISMATCH"):
                    U.verify_daily_symbol_partition(ref,accepted,bad,n)

if __name__=="__main__":unittest.main()
