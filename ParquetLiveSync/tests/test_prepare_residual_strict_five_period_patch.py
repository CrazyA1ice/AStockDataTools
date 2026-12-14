import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import prepare_residual_strict_five_period_patch as P
import recheck_exact_residual_minutes as R

class PatchTests(unittest.TestCase):
    def fixture(self):
        month="2026-11";classes={};records=[];i=0
        for prior,n in R.EXPECTED[month].items():
            for _ in range(n):
                i+=1;key=(month+"-26",f"BJ{i:06d}");classes[key]=prior
                if prior in R.TARGETS:
                    records.append(dict(day=key[0],symbol=key[1],prior_class=prior,
                        status=P.STRICT if prior=="QMT_INCOMPLETE_GRID" else P.QUOTE,
                        grid="EXACT_241",raw_rows=241))
        doc=dict(format=R.FORMAT,month=month,bindings=dict(report_sha256=R.REPORT_SHA,
            day_sha256="day",minute_sha256="minute",gate_sha256=P.GATE_SHA,
            calibration_sha256="cal"),candidate_sha256=P.PINS[month][2],records=records,
            private_candidates=48,append_authorized=False,formal_market_files_written=False,qmt_download_calls=0)
        return doc,classes
    def test_strict_and_quote_keys_disjoint(self):
        doc,classes=self.fixture()
        strict,quote=P.receipt_keys(doc,"2026-11","day","minute",classes,"cal")
        self.assertEqual((len(strict),len(quote),len(strict&quote)),(13,35,0))
    def test_tampered_status_and_scope_rejected(self):
        doc,classes=self.fixture()
        for mutate in (lambda d:d["records"][0].update(status=P.STRICT),
                       lambda d:d["records"].append(copy.deepcopy(d["records"][0])),
                       lambda d:d.update(append_authorized=True),
                       lambda d:d["bindings"].update(report_sha256="changed"),
                       lambda d:d.update(candidate_sha256="changed")):
            changed=copy.deepcopy(doc);mutate(changed)
            with self.assertRaises(ValueError):
                P.receipt_keys(changed,"2026-11","day","minute",classes,"cal")
    def test_envelope_measures_traded_buckets(self):
        rows=[dict(high=10.02,low=9,volume=0),dict(high=10,low=8.98,volume=1),
              dict(high=10.004,low=9,volume=1)]
        self.assertEqual(P.envelope(rows,dict(high=10,low=9)),
            dict(outside_bars=2,outside_positive_turnover_bars=1))
    def test_strict_does_not_use_quote_exception(self):
        key=("2026-11-26","BJ920001");rows=[dict(key=key)]*241
        M=SimpleNamespace(grid_type=lambda rows:"NATIVE_241",key=lambda r:r["key"])
        def verify(*a):raise ValueError(R.EXTREMA)
        U=SimpleNamespace(verify_materialized_ohlc=verify)
        E=SimpleNamespace(exception_detail=lambda *a:dict(classification=R.QUOTE,traded_field_differences=[]))
        with self.assertRaisesRegex(ValueError,"extrema"):
            P.verify_rows(U,E,M,key,rows,{},True)
        P.verify_rows(U,E,M,key,rows,{},False)
        E.exception_detail=lambda *a:dict(classification=R.QUOTE,traded_field_differences=["high"])
        with self.assertRaisesRegex(ValueError,"TRADED_DAY"):
            P.verify_rows(U,E,M,key,rows,{},False)
    def test_derived_price_change_rejected(self):
        key=("2026-11-26","BJ920001")
        rows=[dict(key=key,ts=i,open=9,high=10,low=8,close=9) for i in range(241)]
        M=SimpleNamespace(key=lambda r:r["key"])
        rule=dict(timestamp_shift_from_1min_last_ms=0,volume_factor=1,amount_factor=1)
        def bars(*a,**kw):return [dict(key=key,ts=i,open=9,high=11,low=8,close=9) for i in range(48)]
        D=SimpleNamespace(PERIODS=("5min",),aggregate_stock_day=bars)
        with self.assertRaisesRegex(ValueError,"DERIVED_PRICE_CHANGED"):
            P.aggregate(D,M,key,rows,{"5min":rule},{})
if __name__=="__main__":unittest.main()
