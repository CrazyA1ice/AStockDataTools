"""Synthetic-only read-only native 241 vs old 240 pilot regression tests."""
from __future__ import annotations

from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import audit_paid241_native_legacy_240_values_readonly as M
import local_layout as L
import market_month_storage as S
import qmt_local_dat_241_native_readonly as N
import probe_paid241_nov_missing_native_cache_readonly as A


def native(day, *, code="600000.SH", auction_traded=True):
    rows = []
    for h, m in sorted(A.P.GRID):
        dt = datetime(day.year, day.month, day.day, h, m, tzinfo=N.CN)
        v = 0. if (h, m) == (9, 30) and not auction_traded else 2.
        rows.append({
            "ts": int(dt.timestamp()*1000),
            "open": 10., "high": 10.2, "low": 9.8, "close": 10.,
            "volume": v, "amount": v*100.,
        })
    return rows


def old_from_native(bars, *, code="600000.SH"):
    original = [{"ts": r["ts"], "symbol": L.normal_symbol(code),
                 **{f: r[f] for f in N.FIELDS}} for r in bars]
    result, kind = S._fold_241_day(original, 0, "2026-11")
    return [{k: v for k, v in x.items() if k != "symbol"} for x in result], kind


class StockFrame:
    def __init__(self, bars):
        self.bars = bars
        self.columns = tuple(N.FIELDS) + ("time",)

    def iterrows(self):
        for i, row in enumerate(self.bars):
            yield i, {"time": row["ts"],
                      **{field: row[field] for field in N.FIELDS}}


class ReadonlyValuePilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dat = self.root / "datadir"
        self.ws = self.root / "workspace"
        self.ws.mkdir()
        (self.ws / "daily").mkdir()
        self.day = M.DAYS[0]
        self.month = self.root / "prior-240-month.parquet"
        self.month.write_bytes(b"OLD_SHA_SNAPSHOT_NOT_MODIFIED")
        self.old_sha = L.hash_file(self.month)
        for code in M.ANCHORS:
            file = A.source_path(self.dat, code)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"fake local DAT is untouched")
        self.native_by_code = {
            c: [bar for d in M.DAYS for bar in native(d,code=c)]
            for c in M.ANCHORS}

    def reader(self, **kwargs):
        self.assertEqual(kwargs["period"], "1m")
        self.assertFalse(kwargs["fill_data"])
        self.assertEqual(kwargs["start_time"], "20261116000000")
        self.assertEqual(kwargs["end_time"], "20261125235959")
        self.assertEqual(kwargs["data_dir"], str(self.dat))
        code = kwargs["stock_list"][0]
        return {code: StockFrame(self.native_by_code[code])}

    def test_01_exact_fold_diagnostic_never_grants_source_certification(self):
        raw = native(self.day)
        old, kind = old_from_native(raw)
        self.assertEqual(kind, "REAL_AUCTION_FOLDED_TO_0931")
        report = M.compare_day(raw, old, self.day, "600000.SH")
        self.assertEqual(report["status"],
            "FOLDED_241_VS_LEGACY_240_WITHIN_PILOT_TOLERANCE")
        self.assertEqual(report["native_241_bar_count"], 241)
        self.assertEqual(report["legacy_240_bar_count"], 240)
        self.assertEqual(set(report["per_field_mismatched_minute_bars"]),
                         set(N.FIELDS))
        self.assertFalse(report["independent_official_day_verified"])
        self.assertFalse(report["purchased_price_or_amount_scaling_verified"])

    def test_02_real_auction_remains_in_native_not_synthesized(self):
        raw = native(self.day)
        old, kind = old_from_native(raw)
        self.assertEqual(raw[0]["volume"],2.)
        self.assertEqual(old[0]["volume"],4.)
        self.assertEqual(M.compare_day(raw, old, self.day,"600000.SH")[
            "fold_kind"],"REAL_AUCTION_FOLDED_TO_0931")
        self.assertEqual(len(raw),241)

    def test_03_zero_auction_placeholder_remains_distinct(self):
        raw = native(self.day,auction_traded=False)
        old, kind = old_from_native(raw)
        self.assertEqual(kind,"ZERO_PLACEHOLDER")
        output = M.compare_day(raw,old,self.day,"600000.SH")
        self.assertEqual(output["status"],
            "FOLDED_241_VS_LEGACY_240_WITHIN_PILOT_TOLERANCE")
        self.assertEqual(output["fold_kind"],"ZERO_PLACEHOLDER")

    def test_04_differing_old_close_reports_counts_without_values(self):
        raw = native(self.day)
        old, kind = old_from_native(raw)
        old[44]["close"] += .5
        result = M.compare_day(raw,old,self.day,"600000.SH")
        self.assertEqual(result["status"],"FOLDED_241_VS_LEGACY_240_VALUES_DIFFER")
        self.assertEqual(result["per_field_mismatched_minute_bars"]["close"],1)
        self.assertNotIn("max_price",result)
        self.assertNotIn("close",str(result.get("stock","")))

    def test_05_incomplete_169_native_not_241_by_comparison(self):
        raw = native(self.day)[72:]
        old, _ = old_from_native(native(self.day))
        out = M.compare_day(raw, old, self.day, "600000.SH")
        self.assertEqual(out["status"],"QMT_NATIVE_NOT_EXACT_241")

    def test_06_invalid_legacy_clock_kept_uncompared(self):
        raw = native(self.day)
        old, _ = old_from_native(raw)
        old[0]["ts"] -= 60000
        out = M.compare_day(raw, old, self.day, "600000.SH")
        self.assertEqual(out["status"],
            "LEGACY_240_LABEL_GRID_DIFFERENT_NOT_COMPARED")

    def test_07_native_sdk_error_stays_unavailable_not_missing_bars(self):
        old, _ = old_from_native(native(self.day))
        self.assertEqual(M.compare_day(None,old,self.day,"600000.SH")["status"],
                         "QMT_NATIVE_DAT_OR_SDK_UNAVAILABLE")

    def test_08_read_synthetic_daily_arrow_receipt_and_240_anchors(self):
        raw = native(self.day)
        old, _ = old_from_native(raw)
        physical = self.ws/"daily"/(self.day.isoformat()+".parquet")
        doc_rows = [{
            "symbol":"SH600000", "ts":r["ts"],
            **{x:r[x] for x in N.FIELDS}} for r in old]
        pq.write_table(pa.Table.from_pylist(doc_rows,schema=S.SCHEMA),physical)
        digest=L.hash_file(physical)
        receipt = {
            "format":"one_command_qmt_market_update_v1",
            "date":self.day.isoformat(),
            "sha256":digest,"rows":240,"stock_days_accepted":1}
        (self.ws/"daily"/(self.day.isoformat()+".json")).write_text(
            json.dumps(receipt),encoding="utf-8")
        result = M._read_legacy_anchors(self.ws,self.day.isoformat(),digest)
        self.assertEqual(len(result["600000.SH"]),240)
        self.assertEqual(result["000001.SZ"],[])
        self.assertEqual(physical.is_file(),True)
        self.assertEqual(M.compare_day(raw,result["600000.SH"],
                                       self.day,"600000.SH")["status"],
            "FOLDED_241_VS_LEGACY_240_WITHIN_PILOT_TOLERANCE")

    def test_09_tampered_daily_receipt_sha_denied(self):
        physical=self.ws/"daily"/(self.day.isoformat()+".parquet")
        physical.write_bytes(b"untrusted bad parquet")
        doc={"format":"one_command_qmt_market_update_v1",
             "date":self.day.isoformat(),"sha256":"0"*64,
             "rows":240,"stock_days_accepted":1}
        (self.ws/"daily"/(self.day.isoformat()+".json")).write_text(
            json.dumps(doc),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"LEGACY_DAY_SHA_CHANGED"):
            M._read_legacy_anchors(self.ws,self.day.isoformat(),"0"*64)

    def test_10_qmt_native_three_files_sha_before_after(self):
        observed=M._native_for_anchors(self.dat,reader=self.reader)
        self.assertEqual(set(observed),set(M.ANCHORS))
        self.assertTrue(all(len(v)==241*8 for v in observed.values()))
        for code in M.ANCHORS:
            self.assertEqual(A.source_path(self.dat,code).read_bytes(),
                             b"fake local DAT is untouched")

    def test_11_qmt_DAT_mutation_mid_read_is_hard_abort(self):
        path=A.source_path(self.dat,M.ANCHORS[0])
        def malicious(**kwargs):
            path.write_bytes(b"changed by concurrency")
            return self.reader(**kwargs)
        with self.assertRaisesRegex(ValueError,"DAT_CHANGED_DURING_READ"):
            M._native_for_anchors(self.dat,reader=malicious)

    def test_12_generic_vendor_error_is_unavailable_source(self):
        def fault(**kw):
            raise Exception("private path C:/market/sensitive")
        results=M._native_for_anchors(self.dat,reader=fault)
        self.assertEqual(results,{x:None for x in M.ANCHORS})

    def test_13_run_on_8_dates_is_diagnostic_only_and_old_month_immutable(self):
        original = self.month.read_bytes()
        def old(day):
            return {
                code: old_from_native(native(
                    next(d for d in M.DAYS if d.isoformat()==day),code=code),
                    code=code)[0] for code in M.ANCHORS}
        with patch.object(M.R,"_load_ledger",return_value=(
                 {"sha256":self.old_sha},
                 {d.isoformat():"x"*64 for d in M.DAYS},self.month)), \
             patch.object(M,"_read_legacy_anchors",side_effect=lambda _ws,d,_sha:old(d)), \
             patch.object(M.R,"verify_legacy_snapshot_unchanged",return_value=True):
            records=[]
            result=M.run(self.root,self.ws,self.dat,reader=self.reader,
                         emit=records.append)
        self.assertEqual(len(records),1)
        self.assertEqual(result["stock_day_diagnostic_counts"][
            "FOLDED_241_VS_LEGACY_240_WITHIN_PILOT_TOLERANCE"],24)
        self.assertFalse(result["migration_apply_authorized"])
        self.assertFalse(result["official_day_source_verified"])
        self.assertEqual(self.month.read_bytes(),original)
        prefix, payload = records[0].split("=", 1)
        self.assertEqual(prefix, "QMT_PAID241_NOV_NATIVE_LEGACY_VALUES_DIAGNOSTIC")
        published = json.loads(payload)
        self.assertEqual(published, result)
        # Only safe STATUS/count data may be exported; the literal field
        # name "open" is an expected counter key, not a leaked price.
        allowed = {
            "status", "fold_kind", "legacy_240_bar_count",
            "native_241_bar_count", "per_field_mismatched_minute_bars",
            "volume_scale_probe",
            "independent_official_day_verified",
            "purchased_price_or_amount_scaling_verified",
        }
        self.assertEqual(set(published["per_date"]),
                         {d.isoformat() for d in M.DAYS})
        for stocks in published["per_date"].values():
            self.assertEqual(set(stocks), set(M.ANCHORS))
            for details in stocks.values():
                self.assertEqual(set(details), allowed)
                counts = details["per_field_mismatched_minute_bars"]
                self.assertEqual(set(counts), set(N.FIELDS))
                self.assertTrue(all(type(n) is int and n == 0
                                    for n in counts.values()))
                scale = details["volume_scale_probe"]
                self.assertEqual(scale["status"],
                                 "HIGH_FIT_WHITELISTED_RATIO_DIAGNOSTIC_ONLY")
                self.assertEqual(scale["candidate_factor"], 1.)
                self.assertEqual(set(scale), {
                    "status", "direction", "positive_pairs",
                    "unpaired_zero_minute_count",
                    "ratio_hypothesis_not_source_certification",
                    "candidate_factor", "best_fit_count", "runner_up_fit_count",
                    "scaled_mismatched_240_minute_count",
                })
                self.assertEqual(scale["direction"],
                    "legacy_240_volume_equals_folded_native_volume_times_factor")
                self.assertTrue(scale["ratio_hypothesis_not_source_certification"])
                self.assertEqual(scale["scaled_mismatched_240_minute_count"], 0)
                self.assertEqual(details["legacy_240_bar_count"], 240)
                self.assertEqual(details["native_241_bar_count"], 241)
                self.assertFalse(details["independent_official_day_verified"])
                self.assertFalse(details["purchased_price_or_amount_scaling_verified"])

    def test_14_cli_failure_sanitizes_vendor_path(self):
        stream=StringIO()
        with patch.object(M,"run",side_effect=RuntimeError(
                "C:/private/price_10.5/stock/600000.SH")):
            with redirect_stdout(stream):
                rc=M.main(["--root","C:/private/market",
                           "--workspace","C:/private/ws",
                           "--data-dir","C:/private/qmt"])
        self.assertEqual(rc,3)
        obj=json.loads(stream.getvalue())
        self.assertEqual(obj["failure_code"],
                         "VALUE_PILOT_UNKNOWN_REVIEW_REQUIRED")
        self.assertNotIn("C:/private",stream.getvalue())
        self.assertFalse(obj["migration_apply_authorized"])


    def test_15_realistic_old_volume_100x_native_inferred_not_applied(self):
        raw = native(self.day)
        old, _ = old_from_native(raw)
        for row in old:
            row["volume"] *= 100
        audit = M.compare_day(raw, old, self.day, "600000.SH")
        self.assertEqual(audit["status"], "FOLDED_241_VS_LEGACY_240_VALUES_DIFFER")
        self.assertEqual(audit["per_field_mismatched_minute_bars"]["volume"], 240)
        self.assertTrue(all(audit["per_field_mismatched_minute_bars"][k] == 0
                            for k in N.FIELDS if k != "volume"))
        hypothesis = audit["volume_scale_probe"]
        self.assertEqual(hypothesis["candidate_factor"], 100.)
        self.assertEqual(hypothesis["best_fit_count"], 240)
        self.assertEqual(hypothesis["runner_up_fit_count"], 0)
        self.assertEqual(hypothesis["scaled_mismatched_240_minute_count"], 0)
        self.assertTrue(hypothesis["ratio_hypothesis_not_source_certification"])
        self.assertEqual(raw[0]["volume"], 2.)

    def test_16_volume_one_over_100_hypothesis(self):
        original = native(self.day)
        old, _ = old_from_native(original)
        for item in old:
            item["volume"] /= 100.
        found = M.compare_day(original, old, self.day, "600000.SH")
        self.assertEqual(found["volume_scale_probe"]["candidate_factor"], .01)

    def test_17_ambiguous_mixed_volume_factors_not_certified(self):
        original = native(self.day)
        old, _ = old_from_native(original)
        for i, item in enumerate(old):
            item["volume"] *= 100. if i % 2 == 0 else 10.
        found = M.compare_day(original, old, self.day, "600000.SH")
        self.assertEqual(found["volume_scale_probe"]["status"],
                         "RATIO_UNRESOLVED_OR_NOT_SINGLE_FACTOR")
        self.assertIsNone(found["volume_scale_probe"]["candidate_factor"])
        self.assertFalse(found["purchased_price_or_amount_scaling_verified"])

    def test_18_volume_positive_zero_disagreement_blocks_ratio(self):
        original = native(self.day)
        old, _ = old_from_native(original)
        old[22]["volume"] = 0.
        found = M.compare_day(original, old, self.day, "600000.SH")
        self.assertEqual(found["volume_scale_probe"]["status"],
                         "INSUFFICIENT_OR_ZERO_PATTERN_DISAGREEMENT")
        self.assertEqual(found["volume_scale_probe"]["unpaired_zero_minute_count"], 1)
        self.assertIsNone(found["volume_scale_probe"]["candidate_factor"])

    def test_19_insufficient_sample_cannot_infer_volume_factor(self):
        original = native(self.day)
        old, _ = old_from_native(original)
        for i in range(190):
            old[i]["volume"] = 0.
        found = M.diagnose_volume_factor(
            old_from_native(original)[0], old)
        self.assertEqual(found["status"],
                         "INSUFFICIENT_OR_ZERO_PATTERN_DISAGREEMENT")
        self.assertIsNone(found["candidate_factor"])

    def test_20_bad_nonfinite_legacy_volume_cannot_be_normalized(self):
        original = native(self.day)
        old, _ = old_from_native(original)
        old[4]["volume"] = float("nan")
        with self.assertRaisesRegex(ValueError, "VALUE_PILOT_FACTOR_INVALID_VOLUME"):
            M.diagnose_volume_factor(old_from_native(original)[0], old)


if __name__=="__main__":
    unittest.main()
