"""Synthetic regression: external QMT stage must own its sealed calibration.

No local user data, remote QMT, production state or market Parquet is read.
"""
from __future__ import annotations

from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import local_layout as L
import qmt_1m_pipeline as P
import qmt_1m_private_month_bridge as B


class SealedStageCalibFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.stage = self.home / "external_source" / "qmt_1min_market" / "20261014_20261112"
        (self.stage / "receipts").mkdir(parents=True)
        (self.stage / "day_recovery" / "receipts").mkdir(parents=True)
        (self.stage.parent / "calibration").mkdir()
        self.calibpath = self.stage.parent / "calibration" / "latest.json"
        self.day = str(B.START)
        self.symbols = sorted(P.ANCHORS)
        self.paid_files = []
        providers = {}
        for code in self.symbols:
            owned = self.home / ("purchased_" + code.replace(".", "_") + ".parquet")
            owned.write_bytes(("original-purchased-source-" + code).encode())
            self.paid_files.append(owned)
            providers[P.category(code)] = {
                "symbol": code, "paid_source_path": str(owned),
                "paid_source_sha256": L.hash_file(owned),
            }
            source = {
                "symbol": code, "status": "private_ohlcva_source_verified",
                "market_modified": False, "traded_days": [self.day],
            }
            (self.stage / "receipts" / (code.replace(".", "_") + ".json")).write_text(
                json.dumps(source), encoding="utf-8")
        self.calib = {"calibration_passed": True, "providers": providers}
        self.calibpath.write_text(json.dumps(self.calib), encoding="utf-8")
        self.expected_sha = P.sha_bytes(P.canonical(self.calib))
        sha = P.sha_bytes(P.canonical({
            "physical_month_sha256": {},
            "used_tdx_day_overlay_sha256": {},
            "days": sorted((self.day, code) for code in self.symbols),
        }))
        plan = {
            "format": P.FORMAT, "window": [str(B.START), str(B.END)],
            "day_file_sha256": {"physical": {}, "tdx_overlay": {}},
            "calendar_sha256": sha,
            "calibration_sha256": self.expected_sha,
            "stock_count": len(self.symbols),
            "trading_days": [self.day],
        }
        (self.stage / "plan.json").write_text(json.dumps(plan), encoding="utf-8")

    def test_01_external_stage_wins_over_module_relative_empty_worktree(self):
        with patch.object(B.P, "BASE", self.home / "detached_empty_worktree"):
            self.assertEqual(B.sealed_calibration_path(self.stage), self.calibpath)
            expected, symbols, plan, calib = B.load_sealed_context(
                self.stage, min_daily_stocks=1)
        self.assertEqual(symbols, self.symbols)
        self.assertEqual(len(expected), 1)
        self.assertEqual(calib["providers"], self.calib["providers"])
        self.assertEqual(plan["calibration_sha256"], self.expected_sha)

    def test_02_stage_calibration_mutation_still_fails_original_plan_sha(self):
        updated = dict(self.calib)
        updated["calibration_passed"] = True
        updated["extra"] = "not-the-sealed-calibration"
        self.calibpath.write_text(json.dumps(updated), encoding="utf-8")
        with patch.object(B.P, "BASE", self.home / "unused_module_relative"):
            with self.assertRaisesRegex(ValueError, "Sealed paid-provider calibration changed"):
                B.load_sealed_context(self.stage, min_daily_stocks=1)

    def test_03_changed_purchased_reference_still_fails_hash(self):
        self.paid_files[0].write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "Original purchased source SHA changed"):
            B.load_sealed_context(self.stage, min_daily_stocks=1)

    def test_04_missing_stage_calibration_does_not_fallback_to_decoy(self):
        self.calibpath.unlink()
        decoy = self.home / "decoy_module_checkout" / "calibration"
        decoy.mkdir(parents=True)
        (decoy / "latest.json").write_text(json.dumps(self.calib), encoding="utf-8")
        with patch.object(B.P, "BASE", decoy.parent):
            with self.assertRaisesRegex(ValueError, "Missing/redirected SHA-bound input"):
                B.load_sealed_context(self.stage, min_daily_stocks=1)

    def test_05_linked_external_calibration_directory_fails_closed(self):
        original_is_symlink = Path.is_symlink
        root = self.stage.parent
        def synthetic_link(path):
            return path == root or original_is_symlink(path)
        with patch.object(Path, "is_symlink", synthetic_link):
            with self.assertRaisesRegex(ValueError, "Redirected private QMT calibration directory"):
                B.sealed_calibration_path(self.stage)


if __name__ == "__main__":
    unittest.main()
