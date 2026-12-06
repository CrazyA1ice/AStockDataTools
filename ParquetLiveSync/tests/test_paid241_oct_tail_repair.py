"""Offline tests for final residual keys and independent BJ calibration."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import date
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import paid241_oct_tail_repair as R
import paid241_bj_calibration as BJ
import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O

D=R.DAYS

def gate(code,volume=100.,amount=1.,offset=0):
    return {"stock":code,"native_sha256":"a"*64,"gate":{
        "category":"BJ","symbol":code,"offset_ms":offset,
        "overlap_pairs":241,"price_fit":1.,
        "volume":{"factor":volume,"positive_pairs":241,"inlier_fraction":1.},
        "amount":{"factor":amount,"positive_pairs":241,"inlier_fraction":1.}}}

def receipt(*entries):
    return {"format":BJ.FORMAT,"anchor_day":"2026-09-30",
            "paid_reference_sha256":O.PAID_SHA,"market_files_written":False,
            "anchors":list(entries)}

class TailTests(unittest.TestCase):
    def test_01_exact_single_stockday_SZ_retry(self):
        keys={(D[0],"SZ301139"),(D[2],"SZ301139"),(D[0],"SZ000582")}
        jobs=R.jobs(keys,singleton=True)
        self.assertEqual(len(jobs),3)
        self.assertEqual({(d,B.normal_stock(c)) for ds,cs in jobs for d in ds for c in cs},
                         {(d,B.normal_stock(s)) for d,s in keys})
        self.assertTrue(all(len(ds)==len(cs)==1 for ds,cs in jobs))

    def test_02_BJ_group_contiguous_bounded(self):
        keys={(d,f"BJ{i:06d}") for d in D for i in range(41)}
        jobs=R.jobs(keys)
        self.assertEqual([len(cs) for ds,cs in jobs],[20,20,1])
        self.assertTrue(all(ds==list(D) for ds,cs in jobs))

    def test_03_three_BJ_anchor_factors_agree(self):
        result=BJ.validated(receipt(*(gate(f"92000{i}.BJ") for i in range(3))))
        self.assertEqual(result["categories"]["BJ"]["gate"]["volume"]["factor"],100.)

    def test_04_BJ_anchor_factor_disagreement_blocks(self):
        with self.assertRaisesRegex(ValueError,"FACTORS_DISAGREE"):
            BJ.validated(receipt(gate("920000.BJ"),gate("920001.BJ"),
                                 gate("920002.BJ",volume=1.)))

    def test_05_insufficient_anchors_or_shift_blocks(self):
        with self.assertRaisesRegex(ValueError,"THREE_ANCHORS"):
            BJ.validated(receipt(gate("920000.BJ")))
        with self.assertRaisesRegex(ValueError,"ANCHOR_INVALID"):
            BJ.validated(receipt(gate("920000.BJ"),gate("920001.BJ"),
                                 gate("920002.BJ",offset=60000)))

    def test_06_no_cross_exchange_or_noncontiguous_requests(self):
        for purpose,codes,days in (("bj",["000001.SZ"],[D[0]]),
                ("sz",["000001.SZ"],list(D)),("bj",["920000.BJ"],[D[0],D[2]]),
                ("bj_anchor",["920000.BJ"],[D[1]])):
            with self.assertRaises(ValueError):
                R.attempt_keys(purpose,codes,days)

    def test_07_attempt_record_precedes_download_and_blocks_replay(self):
        with TemporaryDirectory() as t:
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            work.mkdir(parents=True)
            calls=[]
            class SDK:
                def download_history_data2(self,*a,**k):
                    calls.append(k)
                    assert list((work/"repair_241_attempts"/"oct_tail").glob("*.json"))
            sdk=SDK()
            with patch.object(B,"read_calendar_before_download",
                              return_value=[date.fromisoformat(D[0])]):
                a=R.Attempts(work,"sha","identity",sdk,lambda _:None)
                self.assertTrue(a.once("sz","000001.SZ",[D[0]]))
                b=R.Attempts(work,"sha","identity",sdk,lambda _:None)
                self.assertFalse(b.once("sz","000001.SZ",[D[0]]))
            self.assertEqual(len(calls),1)

    def test_08_cache_success_never_downloads(self):
        class Attempts:
            seen=set()
            def once(self,*args):
                raise AssertionError("must not download covered key")
        keys={(D[0],"SZ000001")}
        with patch.object(R.N,"cache_one",return_value=[{
               "day":D[0],"stock":"000001.SZ",
               "status":"PRIVATE_241_RECOVERED_AND_CALIBRATED"}]):
            self.assertEqual(R.recover_keys("r","w",keys,({}, "s"),object(),
                              Attempts(),"sz",lambda _:None),keys)

    def test_10_legacy_reference_requires_exact_239_and_sha(self):
        doc=receipt(*(gate(f"92000{i}.BJ") for i in range(3)))
        doc.update(reference_kind=BJ.LEGACY_KIND,anchor_day="2026-10-08",
                   legacy_reference_sha256=BJ.LEGACY_SHA)
        for entry in doc["anchors"]:
            entry["gate"]["overlap_pairs"]=239
        self.assertEqual(BJ.validated(doc)["categories"]["BJ"]["gate"]["volume"]["factor"],100.)
        doc["anchors"][0]["gate"]["overlap_pairs"]=241
        with self.assertRaisesRegex(ValueError,"ANCHOR_INVALID"):
            BJ.validated(doc)
        doc["anchors"][0]["gate"]["overlap_pairs"]=239
        doc["legacy_reference_sha256"]="wrong"
        with self.assertRaisesRegex(ValueError,"IDENTITY_INVALID"):
            BJ.validated(doc)

    def test_11_oct8_BJ_anchor_is_allowed_only_as_specific_reference(self):
        self.assertEqual(R.attempt_keys("bj_anchor",["920001.BJ"],[D[0]]),
                         {("bj_anchor","920001.BJ",D[0])})
        with self.assertRaisesRegex(ValueError,"ANCHOR_SCOPE"):
            R.attempt_keys("bj_anchor",["920001.BJ"],[D[1]])

    def test_12_cache_first_seals_three_before_optional_qmt_requests(self):
        codes=["920000.BJ","920001.BJ","920002.BJ","920003.BJ","920004.BJ"]
        with TemporaryDirectory() as t:
            work=Path(t)/"AStockDataTools"/"ParquetLiveSync"/"work"/"qmt_backtest_bulk"
            work.mkdir(parents=True)
            def read(reader,stocks,*args):
                code=stocks[0]
                if code==codes[0]:
                    raise Exception("cache miss")
                if code==codes[4]:
                    raise AssertionError("no fourth successful anchor needed")
                return {code:object()}
            def fit(code,source,original,**kwargs):
                return gate(code,volume=1.)["gate"]
            with patch.object(B,"plan_purchased",return_value={"paid_source_sha256":O.PAID_SHA}), \
                 patch("minute_paid_calibration.source_day_rows",return_value=({},Path("p"),O.PAID_SHA)), \
                 patch.object(BJ,"choose_anchors",return_value=codes), \
                 patch.object(B,"read_qmt",side_effect=read) as reads, \
                 patch("qmt_1m_probe.normalize_frame",return_value=[{"bar":1}]), \
                 patch.object(B,"eligible_minute_days",return_value=({BJ.CAL_DAY:[1]},{})), \
                 patch("qmt_1m_pipeline.overlap_calibrate",side_effect=fit):
                cal,sha=BJ.get_or_create("root",work,codes,reader=object(),
                       download_once=lambda *a: self.fail("must not download with sufficient cache"),
                       emit=lambda _:None)
            self.assertEqual(reads.call_count,4)
            self.assertEqual(cal["categories"]["BJ"]["gate"]["volume"]["factor"],1.)
            self.assertEqual(sha,B.sha_file(BJ.path_for(work)))
            self.assertEqual(len(O._load(BJ.path_for(work))["anchors"]),3)

    def test_09_explicit_download_flags_required(self):
        with self.assertRaisesRegex(ValueError,"EXPLICIT_DOWNLOAD_FLAGS"):
            R.run("r","w","s","b",download=True)

if __name__=="__main__":
    unittest.main()
