"""SHA-bound synthetic legacy daily 240 vs QMT native 241 membership tests."""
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

import reconcile_paid241_native_dat_legacy_stockdays_readonly as M
import census_paid241_nov_native_dat_readonly as C
import local_layout as L
import market_month_storage as S
import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N


def old_daily_rows(day, code="SH600000", count=240):
    grid = sorted(A.P.GRID)[1:][:count]
    rows = []
    for h, m in grid:
        clock = datetime(day.year, day.month, day.day, h, m, tzinfo=N.CN)
        rows.append({
            "ts": int(clock.timestamp() * 1000), "symbol": code,
            "open": 10., "high": 10.2, "low": 9.8, "close": 10.,
            "volume": 2., "amount": 200.,
        })
    return rows


class LegacyStockDayTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        self.ws = self.home / "market_update"
        (self.ws / "daily").mkdir(parents=True)
        self.day = A.DAYS[0]
        self.old_month = self.home / "old_november_240.parquet"
        self.old_month.write_bytes(b"original-sha-bound-november-physical-month")
        self.month_sha = L.hash_file(self.old_month)
        self.legacy = {d.isoformat(): {"SH600000"} for d in A.DAYS}
        self.ledger_ids = {}
        for day in A.DAYS:
            self.write_day(day)
        self.old = {
            "sha256": self.month_sha,
            "days": list(self.legacy),
            "sources": list(self.ledger_ids.values()),
            "minute_grid_contract": None,
        }

    def write_day(self, day, *, raw=None, rows_override=None):
        daystr = day.isoformat()
        raw = old_daily_rows(day) if raw is None else raw
        physical = self.ws / "daily" / (daystr + ".parquet")
        pq.write_table(pa.Table.from_pylist(raw, schema=S.SCHEMA),
                       physical)
        sha = L.hash_file(physical)
        receipt = {
            "format": "one_command_qmt_market_update_v1",
            "date": daystr, "sha256": sha,
            "rows": len(raw) if rows_override is None else rows_override,
            "stock_days_accepted": 1,
        }
        (self.ws / "daily" / (daystr + ".json")).write_text(
            json.dumps(receipt), encoding="utf-8")
        self.ledger_ids[daystr] = "DAILY:" + daystr + ":" + sha
        return physical, receipt, sha

    def fake_state(self, root, *, workspace):
        """Match S.state_for(root, *, workspace=...) exactly in the fixture."""
        self.assertEqual(Path(root), self.home)
        self.assertEqual(Path(workspace), self.ws)
        return {"periods": {"1min": {M.MONTH: self.old}}}

    def load(self):
        with patch.object(S, "state_for", side_effect=self.fake_state), \
             patch.object(S, "target_path", return_value=self.old_month):
            return M.load_legacy_days(self.home, self.ws)

    def test_01_existing_receipt_sha_and_stockday_exact_240_read(self):
        code, n = M._stock_keys(self.day.isoformat(), self.ws,
                                 self.ledger_ids[self.day.isoformat()][-64:])
        self.assertEqual(code, {"SH600000"})
        self.assertEqual(n, 240)

    def test_02_duplicate_symbol_timestamp_hard_fails(self):
        data = old_daily_rows(self.day)
        data[1]["ts"] = data[0]["ts"]
        self.write_day(self.day, raw=data)
        with self.assertRaisesRegex(ValueError,
                "RECONCILE_LEGACY_DUPLICATE_STOCK_MINUTE"):
            M._stock_keys(self.day.isoformat(), self.ws,
                          self.ledger_ids[self.day.isoformat()][-64:])

    def test_03_daily_239_rows_never_accepted_as_240(self):
        self.write_day(self.day, raw=old_daily_rows(self.day, count=239))
        with self.assertRaisesRegex(ValueError, "DAILY_RECEIPT_INVALID"):
            M._stock_keys(self.day.isoformat(), self.ws,
                          self.ledger_ids[self.day.isoformat()][-64:])

    def test_04_original_daily_sha_tamper_is_fatal(self):
        path, receipt, sha = self.write_day(self.day)
        path.write_bytes(b"altered")
        with self.assertRaisesRegex(ValueError, "DAILY_SHA_CHANGED"):
            M._stock_keys(self.day.isoformat(), self.ws, sha)

    def test_05_daily_workspace_symlink_is_fatal(self):
        with patch.object(Path, "is_symlink", autospec=True,
                          side_effect=lambda path: path == self.ws/"daily"):
            with self.assertRaisesRegex(ValueError, "DAILY_DIRECTORY_INVALID"):
                M._stock_keys(self.day.isoformat(), self.ws,
                              self.ledger_ids[self.day.isoformat()][-64:])

    def test_06_unknown_symbol_in_legacy_parquet_rejected(self):
        raw = old_daily_rows(self.day,code="INVALID")
        self.write_day(self.day,raw=raw)
        with self.assertRaisesRegex(ValueError, "STOCK_CODE_INVALID"):
            M._stock_keys(self.day.isoformat(), self.ws,
                          self.ledger_ids[self.day.isoformat()][-64:])

    def test_07_outside_daily_timestamp_not_accepted(self):
        rows = old_daily_rows(self.day)
        rows[0]["ts"] -= 86400000
        self.write_day(self.day, raw=rows)
        with self.assertRaisesRegex(ValueError, "MINUTE_KEY_INVALID"):
            M._stock_keys(self.day.isoformat(), self.ws,
                          self.ledger_ids[self.day.isoformat()][-64:])

    def test_08_daily_read_rechecks_physical_sha_after_parquet_scan(self):
        sha = self.ledger_ids[self.day.isoformat()][-64:]
        normal_hash = L.hash_file
        target = self.ws / "daily" / (self.day.isoformat() + ".parquet")
        calls = [0]
        def bumped_hash(path):
            if Path(path) == target:
                calls[0] += 1
                if calls[0] == 2:
                    return "0" * 64
            return normal_hash(path)
        with patch.object(M.L, "hash_file", side_effect=bumped_hash):
            with self.assertRaisesRegex(ValueError, "DAILY_SHA_CHANGED"):
                M._stock_keys(self.day.isoformat(), self.ws, sha)

    def test_09_all_nine_legacy_receipts_load_verified(self):
        days, rows, sha = self.load()
        self.assertEqual(rows, 9 * 240)
        self.assertEqual(days, self.legacy)
        self.assertEqual(sha, self.month_sha)

    def test_10_changed_original_month_sha_fails_closed(self):
        self.old_month.write_bytes(b"changed original physical month")
        with self.assertRaisesRegex(ValueError, "MONTH_SHA_CHANGED"):
            self.load()

    def test_11_missing_legacy_registered_date_fails(self):
        self.old["days"].remove(self.day.isoformat())
        with self.assertRaisesRegex(ValueError, "DATES_UNREGISTERED"):
            self.load()

    def test_12_missing_legacy_daily_source_identity_rejected(self):
        self.old["sources"] = self.old["sources"][1:]
        with self.assertRaisesRegex(ValueError, "MISSING_LEGACY_DAILY_SOURCE_ID"):
            self.load()

    def test_13_wrong_source_receipt_rejected(self):
        path = self.ws / "daily" / (self.day.isoformat() + ".json")
        bad = json.loads(path.read_text())
        bad["format"] = "untrusted"
        path.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, "DAILY_RECEIPT_INVALID"):
            self.load()

    def _mock_census(self, observed):
        def census(_root, *, max_stocks, reader, detail_limit,
                   on_stock, progress):
            for code, result in observed.items():
                on_stock(code, result)
            return {
                "stock_count_checked": len(observed),
                "stock_sampling": ("FULL_LOCAL_DAT_UNIVERSE"
                                   if max_stocks == 0
                                   else "DETERMINISTIC_SPREAD_PLUS_ANCHORS"),
            }
        return census

    def _result(self, status, *, code="600000.SH"):
        return {
            "stock": code,
            "read_status": "LOCAL_CLOCK_CENSUS_FINISHED_NOT_ADMITTED",
            "days": [{
                "day": d.isoformat(), "grid_status": status,
                "bars": 241 if status == M.NATIVE_EXACT else 169,
                "observed_grid_is_strict_suffix": status != M.NATIVE_EXACT,
                "missing_official_grid_bars": (
                    0 if status == M.NATIVE_EXACT else 72),
            } for d in A.DAYS],
        }

    def _report(self, observed, *, max_stocks=0):
        with patch.object(M, "load_legacy_days",
                          return_value=(self.legacy,2160,self.month_sha)), \
             patch.object(M.C, "run",
                          side_effect=self._mock_census(observed)), \
             patch.object(M, "verify_legacy_snapshot_unchanged",
                          return_value=True):
            logs = []
            report = M.run(self.home, self.ws, self.home,
                           reader=lambda **kw:None,max_stocks=max_stocks,
                           progress=logs.append)
        self.assertEqual(len(logs),1)
        self.assertTrue(logs[0].startswith(
            "QMT_PAID241_LEGACY_NATIVE_COVERAGE_READONLY_SUMMARY="))
        self.assertFalse(report["legacy_month_replacement_authorized"])
        self.assertFalse(report["market_files_written"])
        return report

    def test_14_full_241_stockday_grid_never_certifies_values(self):
        report=self._report({"600000.SH":self._result(M.NATIVE_EXACT)})
        self.assertEqual(report["legacy_240_stock_days"],9)
        self.assertEqual(report["legacy_stockdays_with_exact_native_241_grid_only"],9)
        self.assertEqual(report["legacy_stockdays_not_yet_native_241"],0)
        self.assertFalse(report["official_day_ohlcva_verified"])
        self.assertFalse(report["purchased_241_semantics_verified"])

    def test_15_missing_native_dat_stocks_remain_uncovered(self):
        report=self._report({})
        self.assertEqual(report["legacy_stockdays_without_checked_DAT"],9)
        self.assertEqual(report["legacy_stockdays_not_yet_native_241"],9)

    def test_16_native_169_suffix_not_silently_repaired(self):
        report=self._report({
            "600000.SH":self._result(
                "NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED")})
        self.assertEqual(report["per_date"]["2026-11-13"][
            "legacy_stockdays_with_169_strict_suffix"],1)
        self.assertEqual(report["legacy_stockdays_with_exact_native_241_grid_only"],0)

    def test_17_sample_mode_never_claims_full_source_universe(self):
        report=self._report({"600000.SH":self._result(M.NATIVE_EXACT)},
                            max_stocks=30)
        self.assertFalse(report["all_native_dat_files_scanned"])
        self.assertFalse(report["full_month_source_values_certified"])

    def test_18_sdk_failure_is_not_genuine_no_rows(self):
        item={
            "read_status": "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED",
            "days": [],
        }
        report=self._report({"600000.SH":item})
        self.assertEqual(report["per_date"]["2026-11-13"][
            "native_dat_grid_status_of_legacy_stocks"][
                "NATIVE_LOCAL_SDK_OR_SCHEMA_REVIEW_REQUIRED"],1)

    def test_19_duplicate_native_stock_observation_fails(self):
        item=self._result(M.NATIVE_EXACT)
        def duplicate(_root,*,max_stocks,reader,detail_limit,on_stock,progress):
            on_stock("600000.SH",item)
            on_stock("600000.SH",item)
            return {"stock_count_checked":2,"stock_sampling":"FULL_LOCAL_DAT_UNIVERSE"}
        with patch.object(M, "load_legacy_days",
                          return_value=(self.legacy,2160,self.month_sha)), \
             patch.object(M.C, "run",side_effect=duplicate), \
             patch.object(M, "verify_legacy_snapshot_unchanged",
                          return_value=True):
            with self.assertRaisesRegex(ValueError, "DUPLICATE_NATIVE_STOCK"):
                M.run(self.home,self.ws,self.home,reader=lambda **_:None,
                      progress=lambda _:None)

    def test_20_bad_callback_receipt_does_not_overwrite_legacy(self):
        report=self._report({})
        self.assertEqual(report["legacy_240_month_sha256"],self.month_sha)
        self.assertEqual(self.old_month.read_bytes(),
                         b"original-sha-bound-november-physical-month")

    def test_21_cli_failure_uses_allowlist_and_leaks_no_private_path(self):
        stream=StringIO()
        with patch.object(M, "run",side_effect=Exception(
                "D:/private/market/600000.SH 10.5 price")):
            with redirect_stdout(stream):
                rc=M.main(["--root","D:/private/market",
                           "--workspace","D:/private/w",
                           "--data-dir","D:/private/datadir"])
        self.assertEqual(rc,3)
        report=json.loads(stream.getvalue())
        self.assertEqual(report["failure_code"],
                         "RECONCILE_UNKNOWN_ERROR_REVIEW_REQUIRED")
        self.assertNotIn("D:/private",stream.getvalue())
        self.assertFalse(report["legacy_month_replacement_authorized"])


    def test_22_post_scan_physical_legacy_snapshot_unchanged(self):
        with patch.object(M, "_load_ledger",
                          return_value=(self.old,
                                        {x:k[-64:] for x,k in
                                         self.ledger_ids.items()},
                                        self.old_month)):
            self.assertTrue(M.verify_legacy_snapshot_unchanged(
                self.home, self.ws, self.month_sha))

    def test_23_post_scan_one_daily_source_changes_fails_closed(self):
        victim = self.ws / "daily" / (self.day.isoformat() + ".parquet")
        victim.write_bytes(b"changed by hypothetical concurrent actor")
        with patch.object(M, "_load_ledger",
                          return_value=(self.old,
                                        {x:k[-64:] for x,k in
                                         self.ledger_ids.items()},
                                        self.old_month)):
            with self.assertRaisesRegex(ValueError, "DAILY_SHA_CHANGED"):
                M.verify_legacy_snapshot_unchanged(
                    self.home, self.ws, self.month_sha)

    def test_24_post_scan_month_changed_is_blocked(self):
        self.old_month.write_bytes(b"modified meanwhile")
        with patch.object(M, "_load_ledger",
                          return_value=(self.old,
                                        {x:k[-64:] for x,k in
                                         self.ledger_ids.items()},
                                        self.old_month)):
            with self.assertRaisesRegex(ValueError, "MONTH_SHA_CHANGED"):
                M.verify_legacy_snapshot_unchanged(
                    self.home, self.ws, self.month_sha)


    def test_25_non_suffix_partial_nov13_is_named_not_hidden_in_total(self):
        part = self._result("NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED")
        part["days"][0].update({
            "bars": 200, "observed_grid_is_strict_suffix": False,
            "first_minute_label": "09:31", "last_minute_label": "15:00",
            "missing_official_grid_bars": 41,
            "missing_official_grid_intervals": [
                {"start": "09:30", "end": "09:30", "count": 1}],
            "offgrid_bars": 0,
        })
        report = self._report({"600000.SH": part})
        day = report["per_date"]["2026-11-13"]
        self.assertEqual(day["legacy_nov13_non_suffix_partial_count"], 1)
        self.assertEqual(day["legacy_stockdays_with_169_strict_suffix"], 0)
        self.assertEqual(len(day["legacy_nov13_non_suffix_partial_examples"]), 1)
        witness = day["legacy_nov13_non_suffix_partial_examples"][0]
        self.assertEqual(witness["stock"], "600000.SH")
        self.assertEqual(witness["bars"], 200)
        self.assertEqual(witness["first_minute_label"], "09:31")
        self.assertNotIn("open", witness)
        self.assertNotIn("volume", witness)
        self.assertNotIn("amount", witness)
        self.assertFalse(report["legacy_month_replacement_authorized"])

    def test_26_known_169_suffix_not_mistaken_for_anomalous_stock(self):
        result = self._result("NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED")
        report = self._report({"600000.SH": result})
        d = report["per_date"]["2026-11-13"]
        self.assertEqual(d["legacy_stockdays_with_169_strict_suffix"], 1)
        self.assertEqual(d["legacy_nov13_non_suffix_partial_count"], 0)
        self.assertEqual(d["legacy_nov13_non_suffix_partial_examples"], [])
        self.assertEqual(
            report["per_date"]["2026-11-16"]["legacy_nov13_non_suffix_partial_count"],
            0)

    def test_27_non_suffix_diagnostic_never_promotes_241_coverage(self):
        part = self._result("NATIVE_LOCAL_PARTIAL_OR_OFFGRID_NOT_CERTIFIED")
        part["days"][0]["observed_grid_is_strict_suffix"] = False
        report = self._report({"600000.SH": part})
        self.assertEqual(report["legacy_stockdays_with_exact_native_241_grid_only"], 0)
        self.assertEqual(report["legacy_stockdays_not_yet_native_241"], 9)
        self.assertFalse(report["purchased_241_semantics_verified"])


if __name__=="__main__":
    unittest.main()
