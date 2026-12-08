"""October exact exceptions and future strict 241 all-market admission."""
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import date,datetime
from unittest.mock import patch
import copy,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pyarrow as pa
import pyarrow.parquet as pq
import migrate_paid241_oct as O
import migrate_paid241_nov as M
import market_month_storage as S
import update_market as U
import market_derived_cycles as D
import qmt_backtest_bulk_private as Q
import paid241_bj_calibration as BJ

def entry():
    return {"minute_grid_contract":S.PAID_241_OCT_EXCEPTION_CONTRACT,
            "legacy_240_exceptions":[list(k) for k in S.OCT_LEGACY_EXCEPTIONS],
            "native_241_stockdays":89975,"rows":21685175,
            "previous_sha256":S.OCT_PRE_REPAIR_SHA,
            "sources":["BOOTSTRAP:approved:2026-10","PAID241_REPAIR:"+S.OCT_REPAIR_SOURCE_SHA]}

def physical(day,symbol,legacy=False):
    d=date.fromisoformat(day)
    grid=Q.GRID-{(9,30)} if legacy else Q.GRID
    return [{"ts":int(datetime(d.year,d.month,d.day,h,m,tzinfo=Q.CN).timestamp()*1000),
             "symbol":symbol,"open":10.,"high":10.,"low":10.,"close":10.,
             "volume":100.,"amount":1000.} for h,m in sorted(grid)]

def native():
    return [{"datetime_cn":datetime.fromtimestamp(r["ts"]/1000,Q.CN).isoformat(),
             "symbol":"920021.BJ",**{f:r[f] for f in S.FIELDS}}
            for r in physical("2026-11-27","BJ920021")]

def bj_gate():
    return dict(U.BJ_DAILY_GATE)

class OctCutoverTests(unittest.TestCase):
    def test_01_exact_october_exception_contract_not_general_240(self):
        self.assertTrue(S.accepted_historical_contract("2026-10",entry()))
        self.assertFalse(S.accepted_historical_contract("2026-11",entry()))
        for field,value in (("rows",21685176),("native_241_stockdays",89980),
                            ("legacy_240_exceptions",[]),("sources",[])):
            e=entry();e[field]=value
            self.assertFalse(S.accepted_historical_contract("2026-10",e))
        self.assertFalse(S.accepted_historical_contract("2026-10",{}))
    def test_02_bootstrap_skips_migrated_october_and_does_not_repeat_history(self):
        state={"periods":{"1min":{"2026-10":entry(),
                 "2026-11":{"minute_grid_contract":S.PAID_241_CONTRACT,
                            "sources":["BOOTSTRAP:approved:2026-11"]}}},
               "qmt_calibration_sha256":"a"*64,"original_day_bootstrap_attempted":True}
        with patch.object(S,"recover_intent",return_value=state), \
             patch.object(U.B,"resolve",side_effect=AssertionError("no historical rebuild")):
            self.assertEqual(U.bootstrap("root",progress=lambda _:None)[0]["status"],
                             "ALREADY_BOOTSTRAPPED")
    def test_03_legacy_exception_rows_unchanged(self):
        with TemporaryDirectory() as t:
            a=Path(t)/"a.parquet";b=Path(t)/"b.parquet"
            rows=[r for d,s in sorted(O.EXCEPTIONS) for r in physical(d,s,legacy=True)]
            pq.write_table(pa.Table.from_pylist(rows,schema=S.SCHEMA),a)
            pq.write_table(pa.Table.from_pylist(rows,schema=S.SCHEMA),b)
            self.assertEqual(O.retained_values(a),O.retained_values(b))
            rows[0]["amount"]+=1
            pq.write_table(pa.Table.from_pylist(rows,schema=S.SCHEMA),b)
            self.assertNotEqual(O.retained_values(a),O.retained_values(b))
    def test_04_derived_replace_real_BJ_keep_legacy_original_values(self):
        with TemporaryDirectory() as t:
            folder=Path(t);candidate=folder/"source.parquet"
            day="2026-10-08";bj="BJ920021";legacy="SZ301139"
            real=physical(day,bj);old=physical(day,legacy,legacy=True)
            with pq.ParquetWriter(candidate,S.SCHEMA) as w:
                w.write_table(pa.Table.from_pylist(real,schema=S.SCHEMA))
                w.write_table(pa.Table.from_pylist(old,schema=S.SCHEMA))
            targets={p:folder/("old-"+p+".parquet") for p in D.PERIODS}
            preserved={}
            rules={p:{"timestamp_shift_from_1min_last_ms":0,"volume_factor":1.,"amount_factor":1.}
                   for p in D.PERIODS}
            for p,path in targets.items():
                bar=D.aggregate_stock_day(old,p,one_minute_offset_ms=0)[0]
                bar["amount"]=123456.
                preserved[p]=bar
                pq.write_table(pa.Table.from_pylist([bar],schema=S.SCHEMA),path)
            out,counts,kept=M.make_cycles(candidate,folder,rules,{(day,bj),(day,legacy)},
                targets,lambda _:None,legacy_keys={(day,legacy)},expected_stockdays=2,month_label="OCT")
            self.assertEqual(counts,{"5min":48,"15min":16,"30min":8,"60min":4})
            self.assertEqual(kept,{p:1 for p in D.PERIODS})
            for p,path in out.items():
                rows=pq.read_table(path).to_pylist()
                self.assertEqual([r for r in rows if r["symbol"]==legacy],[preserved[p]])
                self.assertEqual(sum(r["volume"] for r in rows if r["symbol"]==bj),24100.)
    def test_05_BJ_rejects_legacy_minute_factor_and_preserves_DAILY_shares(self):
        rows=native();ref={"open":10.,"high":10.,"low":10.,"close":10.,"volume":2410000.,"amount":241000.}
        with self.assertRaisesRegex(ValueError,"BJ_DAILY_REQUIRES"):
            U.normal_qmt_day(rows,"920021.BJ",date(2026,11,27),ref,{},bj_gate=None)
        with self.assertRaisesRegex(ValueError,"BJ_DAILY_REQUIRES"):
            U.normal_qmt_day(rows,"920021.BJ",date(2026,11,27),ref,{},bj_gate={**bj_gate(),"volume_factor":1.})
        t=U.normal_qmt_day(rows,"920021.BJ",date(2026,11,27),ref,{},bj_gate=bj_gate())
        self.assertEqual(t.num_rows,241)
        self.assertEqual(t["volume"][0].as_py(),10000.)
        self.assertEqual(t["symbol"][0].as_py(),"BJ920021")
        self.assertIn(("BJ920021",date(2026,11,27)),D.grouped_source(t))
    def test_06_only_zero_turnover_quote_exception_admitted(self):
        rows=native()
        rows[0].update(open=9.,high=9.,low=9.,close=9.,volume=0.,amount=0.)
        ref={"open":10.,"high":10.,"low":10.,"close":10.,"volume":2400000.,"amount":240000.}
        advisories=[]
        t=U.normal_qmt_day(rows,"920021.BJ",date(2026,11,27),ref,{},bj_gate=bj_gate(),
                   allow_zero_turnover_quote_only=True,day_advisory=advisories)
        self.assertEqual(t["open"][0].as_py(),9.)
        self.assertEqual(advisories[0]["classification"],"ZERO_TURNOVER_QUOTE_ONLY")
        ref["amount"]=120000.
        with self.assertRaises(ValueError):
            U.normal_qmt_day(rows,"920021.BJ",date(2026,11,27),ref,{},bj_gate=bj_gate(),
                             allow_zero_turnover_quote_only=True)
    def test_07_daily_fetch_cache_before_download(self):
        rows=native()
        with patch("qmt_backtest_bulk_private.read_qmt",return_value={"920021.BJ":object()}), \
             patch("qmt_1m_probe.normalize_frame",return_value=rows), \
             patch.object(U.P,"fetch_qmt",side_effect=AssertionError("no download for full cache")):
            self.assertEqual(U.fetch_one(object(),"920021.BJ",date(2026,11,27)),rows)
        with patch("qmt_backtest_bulk_private.read_qmt",return_value={}), \
             patch("qmt_1m_probe.normalize_frame",side_effect=ValueError("missing")), \
             patch.object(U.P,"fetch_qmt",return_value=rows) as download:
            self.assertEqual(U.fetch_one(object(),"920021.BJ",date(2026,11,27)),rows)
            download.assert_called_once()

if __name__=="__main__":
    unittest.main()
