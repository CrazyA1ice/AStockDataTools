"""Synthetic-only AStockDataTools project-scoped root auxiliary rehome checks."""
from __future__ import annotations

import contextlib
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

THIS = Path(__file__).resolve().parents[2]
TOOL = THIS / "tools"
if str(TOOL) not in sys.path:
    sys.path.insert(0, str(TOOL))
import rehome_astockdatatools_root_siblings as M


def git(root, *args):
    out = subprocess.run(["git", "-C", str(root), *args], check=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return out.stdout.decode("utf-8", errors="strict").strip()


class ProjectScopedRootRehomeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)/"ChatGPT"
        self.root.mkdir()
        self.project = self.root/M.OWNER
        self.project.mkdir()
        git(self.project, "init", "-q")
        git(self.project, "-c", "user.name=Example",
            "-c", "user.email=example@invalid.test",
            "commit", "--allow-empty", "-qm", "begin")
        self.before = git(self.project, "rev-parse", "HEAD")

    def plain(self, name=M.KNOWN[0]):
        source = self.root/name
        source.mkdir()
        (source/"old-private-artifact.bin").write_bytes(b"PRIVATE_FIXTURE")
        nested = source/"scratch"
        nested.mkdir()
        (nested/"untouched.txt").write_text("test-data", encoding="utf-8")
        return source

    def run_script(self, apply=False):
        return M.run(self.root, apply=apply, emit=lambda _:None)

    def test_01_default_dry_run_does_not_modify_any_directory(self):
        src=self.plain()
        report=self.run_script()
        self.assertEqual(report["status"], "PROJECT_ROOT_REHOME_PLAN_ONLY")
        self.assertEqual(report["moved_count"], 0)
        self.assertTrue(src.is_dir())
        self.assertFalse((self.project/".local").exists())
        self.assertEqual(report["root_remaining_known_siblings"],[src.name])

    def test_02_exact_known_folder_moves_into_owner_project_only(self):
        src=self.plain()
        report=self.run_script(apply=True)
        dst=self.project/".local"/"root-siblings"/src.name
        self.assertFalse(src.exists())
        self.assertEqual((dst/"old-private-artifact.bin").read_bytes(),
                         b"PRIVATE_FIXTURE")
        self.assertEqual((dst/"scratch"/"untouched.txt").read_text(),
                         "test-data")
        self.assertEqual(report["moved_count"], 1)
        self.assertEqual(report["deleted_files"],0)
        self.assertFalse(report["unrelated_projects_touched"])
        self.assertEqual(git(self.project,"rev-parse","HEAD"),self.before)
        self.assertIn(b"/.local/", (self.project/".git"/"info"/"exclude").read_bytes())
        self.assertIn(b"/worktrees/", (self.project/".git"/"info"/"exclude").read_bytes())

    def test_03_multiple_known_backup_folders_migrate_into_same_owner(self):
        names=(M.KNOWN[0],M.KNOWN[2],M.KNOWN[3])
        for name in names:self.plain(name)
        report=self.run_script(apply=True)
        self.assertEqual(report["moved_count"],3)
        self.assertEqual(report["root_remaining_known_siblings"],[])
        for name in names:
            self.assertTrue((self.project/".local"/"root-siblings"/name).is_dir())

    def test_04_unknown_project_prefixed_sibling_is_reported_not_moved(self):
        unknown=self.plain("AStockDataTools-something-else")
        self.plain()
        report=self.run_script(apply=True)
        self.assertEqual(report["moved_count"],1)
        self.assertEqual(report["unclassified_root_siblings_not_touched"],
                         [unknown.name])
        self.assertTrue(unknown.is_dir())

    def test_05_other_project_directories_are_never_modified(self):
        other=self.plain("AStockResearchLab-A999")
        self.plain()
        self.run_script(apply=True)
        self.assertTrue(other.is_dir())
        self.assertFalse((self.root/"AStockResearchLab").exists())

    def test_06_collision_blocks_before_any_file_moves(self):
        first=self.plain(M.KNOWN[0])
        second=self.plain(M.KNOWN[2])
        clash=self.project/".local"/"root-siblings"/M.KNOWN[2]
        clash.mkdir(parents=True)
        (clash/"safe.bin").write_bytes(b"NOT_ALLOWED_OVERWRITE")
        with self.assertRaisesRegex(ValueError,"REHOME_DESTINATION_ALREADY_EXISTS"):
            self.run_script(apply=True)
        self.assertTrue(first.is_dir())
        self.assertTrue(second.is_dir())
        self.assertEqual((clash/"safe.bin").read_bytes(),b"NOT_ALLOWED_OVERWRITE")

    def test_07_second_run_is_idempotent_and_preserves_first_target(self):
        self.plain()
        self.run_script(apply=True)
        again=self.run_script(apply=True)
        self.assertEqual(again["moved_count"],0)
        self.assertIn(M.KNOWN[0],again["already_moved"])

    def test_08_registered_git_worktree_move_preserves_registration_and_dirty(self):
        source=self.root/M.KNOWN[1]
        git(self.project,"worktree","add","-q","--detach",str(source))
        (source/"untracked.txt").write_bytes(b"keep me")
        result=self.run_script(apply=True)
        dest=self.project/"worktrees"/source.name
        self.assertEqual(result["moved_count"],1)
        self.assertEqual(result["moved"][0]["kind"],"REGISTERED_GIT_WORKTREE")
        self.assertFalse(source.exists())
        self.assertTrue((dest/"untracked.txt").is_file())
        self.assertIn(dest.resolve(strict=True),M.worktrees(self.project))
        self.assertEqual(git(self.project,"rev-parse","HEAD"),self.before)

    def test_09_unregistered_git_pointer_halts_without_moving(self):
        src=self.plain()
        (src/".git").write_text("gitdir: C:/other-workspace/.git/worktrees/a",
                                encoding="utf-8")
        with self.assertRaisesRegex(ValueError,
                                     "REHOME_UNREGISTERED_GIT_POINTER_BLOCKED"):
            self.run_script(apply=True)
        self.assertTrue(src.is_dir())

    def test_10_independent_backup_without_remote_remains_git_valid(self):
        src=self.root/M.KNOWN[0]
        src.mkdir()
        git(src,"init","-q")
        git(src,"-c","user.name=Example",
            "-c","user.email=example@invalid.test",
            "commit","--allow-empty","-qm","backup")
        original=git(src,"rev-parse","HEAD")
        report=self.run_script(apply=True)
        dst=self.project/".local"/"root-siblings"/src.name
        self.assertEqual(report["moved"][0]["kind"],"INDEPENDENT_GIT_BACKUP")
        self.assertEqual(git(dst,"rev-parse","HEAD"),original)

    def test_11_wrong_remote_clone_cannot_be_moved_into_stock_project(self):
        src=self.root/M.KNOWN[0]
        src.mkdir()
        git(src,"init","-q")
        git(src,"remote","add","origin",
            "https://github.com/SomeoneElse/OtherProject.git")
        with self.assertRaisesRegex(ValueError,
                "REHOME_INDEPENDENT_REMOTE_OWNER_MISMATCH"):
            self.run_script(apply=True)
        self.assertTrue(src.is_dir())

    def test_12_source_symlink_refused_when_supported(self):
        outside=self.root/"external-real"
        outside.mkdir()
        link=self.root/M.KNOWN[0]
        try:
            link.symlink_to(outside,target_is_directory=True)
        except (OSError,NotImplementedError):
            self.skipTest("OS denies synthetic symlink creation")
        with self.assertRaisesRegex(ValueError,"REHOME_SOURCE_UNSAFE"):
            self.run_script(apply=True)
        self.assertTrue(outside.is_dir())

    def test_13_intermediate_destination_symlink_refused(self):
        self.plain()
        unrelated=self.root/"elsewhere"
        unrelated.mkdir()
        link=self.project/".local"
        try:
            link.symlink_to(unrelated,target_is_directory=True)
        except (OSError,NotImplementedError):
            self.skipTest("OS denies synthetic symlink creation")
        with self.assertRaisesRegex(ValueError,"REHOME_TARGET_PARENT_UNSAFE"):
            self.run_script(apply=True)
        self.assertTrue((self.root/M.KNOWN[0]).exists())

    def test_14_missing_main_project_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError,
                                         "REHOME_MAIN_PROJECT_NOT_SAFE"):
                M.run(Path(d),emit=lambda _:None)

    def test_15_main_cli_redacts_unknown_exception_text(self):
        buf=StringIO()
        from unittest.mock import patch
        with patch.object(M,"run",side_effect=RuntimeError(
            "C:/Users/SomeAccount/private-receipt/raw_ohlc.csv")):
            with contextlib.redirect_stdout(buf):
                status=M.main(["--root",str(self.root),"--apply"])
        self.assertEqual(status,3)
        self.assertNotIn("private-receipt",buf.getvalue())
        self.assertEqual(json.loads(buf.getvalue())["reason"],
                         "REHOME_UNKNOWN_ERROR")


    def test_16_nested_git_metadata_pointer_never_moved(self):
        src=self.plain()
        pointer=src/"scratch"/".git"
        pointer.write_text("gitdir: C:/unknown/worktree-owner/.git/worktrees/abc",
                           encoding="utf-8")
        with self.assertRaisesRegex(ValueError,
                "REHOME_NESTED_GIT_METADATA_BLOCKED"):
            self.run_script(apply=True)
        self.assertTrue(src.is_dir())


if __name__ == "__main__":
    unittest.main()
