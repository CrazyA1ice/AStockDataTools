"""Real temporary-file tests for resumable SHA-guarded swaps."""
import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_transaction_apply as A

class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.folder=self.root/"stage"
        self.folder.mkdir()
        (self.folder/"backups").mkdir()
        self.targets={}
        self.entries={}
        for k in ("one","two"):
            target=self.root/(k+".parquet")
            backup=self.folder/"backups"/target.name
            staged=self.folder/target.name
            target.write_bytes(("old"+k).encode())
            backup.write_bytes(target.read_bytes())
            staged.write_bytes(("new"+k).encode())
            self.targets[k]=target
            self.entries[k]={"backup":str(backup),"old":A.sha(backup),"new":A.sha(staged)}

    def test_swap_and_idempotent_resume(self):
        for _ in range(2):
            A.swap(self.targets,self.folder,self.entries,lambda:None,lambda x:None)
            self.assertEqual(A.preflight(self.targets,self.folder,self.entries),{"one":"NEW","two":"NEW"})

    def test_tampered_backup_stops_before_any_swap(self):
        Path(self.entries["two"]["backup"]).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"BACKUP_CHANGED"):
            A.swap(self.targets,self.folder,self.entries,lambda:None)
        self.assertEqual(A.sha(self.targets["one"]),self.entries["one"]["old"])

    def test_external_target_stops_before_any_swap(self):
        self.targets["two"].write_bytes(b"external")
        with self.assertRaisesRegex(ValueError,"EXTERNAL_TARGET_CHANGE"):
            A.swap(self.targets,self.folder,self.entries,lambda:None)
        self.assertEqual(A.sha(self.targets["one"]),self.entries["one"]["old"])

    def test_interrupted_after_first_swap_resumes(self):
        def guard():
            if A.sha(self.targets["one"])==self.entries["one"]["new"]:
                raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError,"interrupted"):
            A.swap(self.targets,self.folder,self.entries,guard,lambda x:None)
        self.assertEqual(A.preflight(self.targets,self.folder,self.entries),{"one":"NEW","two":"OLD"})
        A.swap(self.targets,self.folder,self.entries,lambda:None,lambda x:None)
        self.assertEqual(A.preflight(self.targets,self.folder,self.entries),{"one":"NEW","two":"NEW"})

    def test_tampered_staged_file_blocks(self):
        (self.folder/"two.parquet").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"STAGED_CHANGED"):
            A.swap(self.targets,self.folder,self.entries,lambda:None)
        self.assertEqual(A.sha(self.targets["one"]),self.entries["one"]["old"])

if __name__=="__main__":
    unittest.main()
