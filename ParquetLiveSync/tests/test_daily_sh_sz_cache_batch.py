"""Offline full-stage parity with exact original DAY admission and bounded fallback."""
from datetime import date
from pathlib import Path
from unittest.mock import patch
import json,sys,tempfile,unittest
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import update_market as U
import qmt_backtest_bulk_private as Q
from test_market_updater import stock_day

DAY=date(2026,11,13)
REF={"open":10.,"high":10.2,"low":9.8,"close":10.,"volume":48000.,"amount":48000.}
CAL={"providers":{"SH_OTHER":{"category":"SH_OTHER","offset_ms":0,
      "volume":{"factor":100.},"amount":{"factor":1.}}}}
def frame(code):
    rows=stock_day(str(DAY),code)
    return pd.DataFrame([{**{f:r[f] for f in U.FIELDS},"time":str(U.P.stamp_ms(r["datetime_cn"]))} for r in rows])

def cfg(size):
    return {"native_cache_batch_size":size,"sample_stocks":0,"minute_cross_checks":{},"max_failure_fraction":.02}

class BatchStageTests(unittest.TestCase):
    def test_config_switch(self):
        self.assertEqual(U.cache_batch_size({}),1)
        self.assertEqual(U.config_file()["native_cache_batch_size"],20)
        for x in (False,True,0,2,21,20.0,"20"):
            with self.assertRaises(ValueError):U.cache_batch_size({"native_cache_batch_size":x})
    def test_bounded_batches_and_order(self):
        symbols=[f"SH{600000+i:06d}" for i in range(41)]
        calls=[]
        def read(xt,codes,period,start,end):
            self.assertEqual((period,start,end),("1m",DAY,DAY))
            calls.append(codes);return {c:frame(c) for c in codes}
        stats=dict(requests=0,failed_requests=0,hits=0,fallbacks=0,read_seconds=0.,normalize_seconds=0.)
        with patch.object(Q,"read_qmt",side_effect=read):
            got=list(U.sh_sz_cached_days(object(),symbols,DAY,stats))
        self.assertEqual([s for s,_ in got],symbols)
        self.assertEqual([len(g) for g in calls],[20,20,1])
        self.assertEqual(stats["hits"],41)
        self.assertEqual(stats["fallbacks"],0)
    def test_full_stage_exact_parity_with_one_missing_cache(self):
        reference={s:dict(REF) for s in ("SH600000","SH600001","SH600002")}
        calls=[]
        def read(xt,codes,period,start,end):
            return {c:frame(c) for c in codes if c!="600001.SH"}
        def old(xt,code,day):
            calls.append(code);return stock_day(str(DAY),code)
        with tempfile.TemporaryDirectory() as d:
            with patch.object(Q,"read_qmt",side_effect=read),patch.object(U,"fetch_one",side_effect=old),patch.object(U.X,"sample_check",return_value={"results":{}}):
                a,ma=U.stage_day(Path(d),DAY,reference,CAL,cfg(1),reader=object(),workspace=Path(d)/"a",progress=lambda _:None)
                self.assertEqual(len(calls),3);calls.clear()
                b,mb=U.stage_day(Path(d),DAY,reference,CAL,cfg(20),reader=object(),workspace=Path(d)/"b",progress=lambda _:None)
                self.assertEqual(calls,["600001.SH"])
            self.assertTrue(U.pq.read_table(a).equals(U.pq.read_table(b)))
            self.assertEqual(ma["exact_symbol_partition"],mb["exact_symbol_partition"])
            self.assertEqual(mb["native_cache_batch"]["hits"],2)
            self.assertEqual(mb["native_cache_batch"]["fallbacks"],1)
    def test_extra_response_and_invalid_grid_fallback(self):
        symbols=["SH600000","SH600001"]
        for response in ({"600000.SH":frame("600000.SH"),"999999.SH":frame("999999.SH")},
                         {"600000.SH":frame("600000.SH").iloc[:240]}):
            stats=dict(requests=0,failed_requests=0,hits=0,fallbacks=0,read_seconds=0.,normalize_seconds=0.)
            with patch.object(Q,"read_qmt",return_value=response):
                self.assertEqual(list(U.sh_sz_cached_days(object(),symbols,DAY,stats)),[(s,None) for s in symbols])
            self.assertEqual(stats["fallbacks"],2)
    def test_batch_day_admission_failure_still_quarantines_without_fallback(self):
        reference={s:dict(REF) for s in ("SH600000","SH600001")}
        reference["SH600001"]["volume"]=1.
        config=cfg(20);config["max_failure_fraction"]=.5
        with tempfile.TemporaryDirectory() as d:
            with patch.object(Q,"read_qmt",side_effect=lambda xt,codes,*args:{c:frame(c) for c in codes}),patch.object(U,"fetch_one",side_effect=AssertionError("unexpected fallback")),patch.object(U.X,"sample_check",return_value={"results":{}}):
                _,doc=U.stage_day(Path(d),DAY,reference,CAL,config,reader=object(),workspace=Path(d)/"a",progress=lambda _:None)
            self.assertEqual(set(doc["quarantined"]),{"SH600001"})
            self.assertEqual(doc["stock_days_accepted"],1)
            self.assertEqual(doc["native_cache_batch"]["hits"],2)
if __name__=="__main__":unittest.main()
