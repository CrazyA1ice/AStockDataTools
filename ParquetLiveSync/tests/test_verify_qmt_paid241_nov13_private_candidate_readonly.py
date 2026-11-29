"""Synthetic-only Nov13 API recovery provenance re-verification tests."""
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

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_1m_probe as Q
import qmt_local_dat_241_native_readonly as N
import qmt_paid241_nov13_api_refetch_guarded as R
import verify_qmt_paid241_nov13_private_candidate_readonly as M


def fixture_rows(code, count=241):
    return [
        {"symbol": code,
         "datetime_cn": datetime(2026, 11, 13, h, m, tzinfo=N.CN).isoformat(),
         "open": 10., "high": 10.1, "low": 9.9, "close": 10.,
         "volume": 2., "amount": 200.}
        for h, m in sorted(A.P.GRID)[-count:]
    ]


class Frame:
    def __init__(self, rows):
        self.rows = rows
        self.columns = ["time", *N.FIELDS]

    def iterrows(self):
        for idx, row in enumerate(self.rows):
            stamp = N.parse_timestamp(row["datetime_cn"])
            yield idx, {"time": int(stamp.timestamp() * 1000),
                        **{name: row[name] for name in N.FIELDS}}


class FakeSDK:
    def __init__(self, test, rows, *, mutate_source=False):
        self.test = test
        self.rows = rows
        self.mutate_source = mutate_source
        self.read_calls = 0

    def get_local_data(self, **kwargs):
        self.read_calls += 1
        self.test.assertEqual(kwargs["period"], "1m")
        self.test.assertFalse(kwargs["fill_data"])
        self.test.assertEqual(kwargs["data_dir"], str(self.test.dat))
        self.test.assertEqual(kwargs["stock_list"], [self.test.code])
        if self.mutate_source:
            self.test.source.write_bytes(b"concurrently changed after initial SHA")
        return {self.test.code: Frame(self.rows)}


class QMTRefetchEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dat = self.root / "datadir"
        self.work = self.root / "isolated-probe"
        self.code = "600000.SH"
        self.source = self.dat / "SH" / "60" / "600000.DAT"
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b"post-download DAT distinct from preimage")
        self.rows = fixture_rows(self.code)
        folder = self.work / "600000_SH"
        folder.mkdir(parents=True)
        self.old_bytes = b"strictly retained original 169 suffix DAT snapshot"
        self.old_sha = __import__("hashlib").sha256(self.old_bytes).hexdigest()
        self.new_sha = N.fingerprint(self.source)["sha256"]
        (folder / ("preimage-" + self.old_sha + ".DAT")).write_bytes(self.old_bytes)
        receipt = Q.write_private(self.work / "candidates", self.code,
                                  self.rows, R.DAY, R.DAY)
        self.candidate_sha = receipt["sha256"]

    def check(self, *, sdk=None, before_sha=None, after_sha=None,
              candidate_sha=None):
        output = []
        result = M.verify(
            self.dat, self.work, self.code,
            before_sha=before_sha or self.old_sha,
            after_sha=after_sha or self.new_sha,
            candidate_sha=candidate_sha or self.candidate_sha,
            reader=sdk or FakeSDK(self, self.rows),
            emit=output.append)
        self.assertEqual(len(output), 1)
        self.assertEqual(json.loads(output[0].split("=", 1)[1]), result)
        self.assertFalse(result["QMT_history_download_called"])
        self.assertFalse(result["market_files_written"])
        self.assertFalse(result["legacy_month_replacement_authorized"])
        return result

    def test_01_three_sha_real_file_verification_and_241_values(self):
        sdk = FakeSDK(self, self.rows)
        result = self.check(sdk=sdk)
        self.assertEqual(sdk.read_calls, 1)
        self.assertEqual(result["native_241_bar_count"], 241)
        self.assertTrue(result["physical_DAT_241_clock_verified"])
        self.assertTrue(result["all_241_private_candidate_vs_local_DAT_OHLCVA_verified"])
        self.assertFalse(result["independent_official_day_verified"])
        self.assertFalse(result["purchased_241_semantics_verified"])

    def test_02_original_backup_sha_tamper_denied(self):
        folder = self.work / "600000_SH"
        file = folder / ("preimage-" + self.old_sha + ".DAT")
        file.write_bytes(b"tampered preimage")
        with self.assertRaisesRegex(ValueError,
                                     "REVERIFY_ORIGINAL_BACKUP_SHA_INVALID"):
            self.check()

    def test_03_private_candidate_sha_tamper_denied(self):
        path = next((self.work / "candidates").glob("*.jsonl"))
        path.write_text(path.read_text() + "{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError,
                                     "REVERIFY_PRIVATE_CANDIDATE_SHA_INVALID"):
            self.check()

    def test_04_source_DAT_change_denied_even_if_candidate_same(self):
        self.source.write_bytes(b"later QMT cache refresh")
        with self.assertRaisesRegex(ValueError, "REVERIFY_SOURCE_SHA_NOT_PINNED"):
            self.check()

    def test_05_valid_candidate_different_price_than_live_DAT_denied(self):
        changed = [dict(row) for row in self.rows]
        changed[23]["open"] += 1.
        changed[23]["high"] += 1.
        # Make valid OHLC and a new immutable SHA-labelled candidate.
        changed[23]["low"] = 10.
        changed[23]["close"] = 10.
        changed[23]["high"] = 11.
        other = Q.write_private(self.work / "candidates",
                                self.code, changed, R.DAY, R.DAY)
        with self.assertRaisesRegex(ValueError,
                                     "REVERIFY_CANDIDATE_VS_QMT_VALUES_CHANGED"):
            self.check(candidate_sha=other["sha256"])

    def test_06_169_source_candidate_cannot_pass_as_complete_241(self):
        short = Q.write_private(self.work / "candidates",
                                self.code, fixture_rows(self.code,169), R.DAY, R.DAY)
        with self.assertRaisesRegex(ValueError,
                                     "REVERIFY_CANDIDATE_241_GRID_INVALID"):
            self.check(candidate_sha=short["sha256"])

    def test_07_non_allowlisted_stock_rejected(self):
        with self.assertRaisesRegex(ValueError,"REFETCH_CODES_NOT_ALLOWLISTED"):
            M.verify(self.dat, self.work, "999999.SH",
                     before_sha=self.old_sha, after_sha=self.new_sha,
                     candidate_sha=self.candidate_sha,
                     reader=FakeSDK(self,self.rows))

    def test_08_unknown_error_not_revealed_to_user(self):
        io = StringIO()
        with patch.object(M, "verify", side_effect=RuntimeError(
                "C:/private/qmt/cache/file.dat OHLC 10.23")):
            with redirect_stdout(io):
                rc = M.main(["--data-dir", str(self.dat),
                             "--work", str(self.work),
                             "--code", self.code,
                             "--before-sha", self.old_sha,
                             "--after-sha", self.new_sha,
                             "--candidate-sha", self.candidate_sha])
        self.assertEqual(rc,3)
        result = json.loads(io.getvalue())
        self.assertEqual(result["failure_code"],"REVERIFY_UNKNOWN_REVIEW_REQUIRED")
        self.assertNotIn("C:/private",io.getvalue())
        self.assertFalse(result["QMT_history_download_called"])

    def test_09_wrong_sha_argument_format_refused(self):
        with self.assertRaisesRegex(ValueError,"REVERIFY_SHA_ARGUMENT_INVALID"):
            self.check(before_sha="bad-sha")

    def test_10_QMT_cache_change_during_read_denied(self):
        sdk=FakeSDK(self,self.rows,mutate_source=True)
        with self.assertRaisesRegex(
                ValueError,"REVERIFY_SOURCE_OR_EVIDENCE_CHANGED_DURING_READ"):
            self.check(sdk=sdk)

    def test_11_live_LOCAL_169_grid_cannot_certify_241_private_candidate(self):
        with self.assertRaisesRegex(ValueError,"REVERIFY_PHYSICAL_LOCAL_NOT_241"):
            self.check(sdk=FakeSDK(self,fixture_rows(self.code,169)))

    def test_12_candidate_with_wrong_security_code_refused(self):
        other = Q.write_private(self.work / "candidates", self.code,
                                fixture_rows("600001.SH"), R.DAY, R.DAY)
        with self.assertRaisesRegex(ValueError, "REVERIFY_CANDIDATE_SCHEMA_INVALID"):
            self.check(candidate_sha=other["sha256"])


    def test_13_regular_recovered_code_requires_explicit_ledger_allowlist(self):
        previous = self.code
        self.code = "000002.SZ"
        self.source.parent.mkdir(parents=True, exist_ok=True)
        new_source = self.dat/"SZ"/"60"/"000002.DAT"
        new_source.parent.mkdir(parents=True)
        self.source.rename(new_source)
        self.source = new_source
        (self.work/previous.replace(".", "_")).rename(
            self.work/self.code.replace(".", "_"))
        self.rows = fixture_rows(self.code)
        receipt = Q.write_private(self.work/"candidates", self.code,
                                  self.rows, R.DAY, R.DAY)
        with self.assertRaisesRegex(ValueError, "REFETCH_CODES_NOT_ALLOWLISTED"):
            M.verify(self.dat, self.work, self.code,
                     before_sha=self.old_sha, after_sha=self.new_sha,
                     candidate_sha=receipt["sha256"],
                     reader=FakeSDK(self, self.rows), emit=lambda _:None)
        status = M.verify(self.dat, self.work, self.code,
                          before_sha=self.old_sha, after_sha=self.new_sha,
                          candidate_sha=receipt["sha256"],
                          allowlist=(self.code,),
                          reader=FakeSDK(self, self.rows), emit=lambda _:None)
        self.assertEqual(status["native_241_bar_count"], 241)
        self.assertFalse(status["purchased_241_semantics_verified"])
        self.assertFalse(status["QMT_history_download_called"])


if __name__ == "__main__":
    unittest.main()
