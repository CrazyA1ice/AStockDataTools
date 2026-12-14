"""Guard deployment permits line ending differences and nothing else."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import deploy_october_narrow_guard as G

OLD=b"# guard\nx=1\n"
NEW=b"# guard\nx=2\n"

class GuardDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base=Path(self.tmp.name)
        self.prod=base/"prod.py";self.new=base/"new.py";self.backup=base/"backup.py"
        self.new.write_bytes(NEW)
        self.prod.write_bytes(OLD.replace(b"\n",b"\r\n"))
        patches=patch.multiple(G,OLD=G.blob(OLD),NEW=G.blob(NEW))
        patches.start();self.addCleanup(patches.stop)

    def test_crlf_only_exact_backup_and_idempotency(self):
        original=self.prod.read_bytes()
        self.assertNotEqual(G.blob(original),G.OLD)
        self.assertEqual(G.inspect(original)["lf_blob"],G.OLD)
        self.assertEqual(G.replace_guard(self.prod,self.new,self.backup),"DEPLOYED")
        self.assertEqual(self.backup.read_bytes(),original)
        self.assertEqual(self.prod.read_bytes(),NEW)
        self.assertEqual(G.replace_guard(self.prod,self.new,self.backup),"ALREADY_DEPLOYED")
        self.assertEqual(self.backup.read_bytes(),original)

    def test_actual_change_not_overwritten(self):
        altered=OLD.replace(b"x=1",b"x=3")
        self.prod.write_bytes(altered)
        with self.assertRaisesRegex(ValueError,"DIFFERS_BEYOND_CRLF"):
            G.replace_guard(self.prod,self.new,self.backup)
        self.assertEqual(self.prod.read_bytes(),altered)
        self.assertFalse(self.backup.exists())

    def test_other_line_edits_and_bom_not_normalized(self):
        for data in (b"\xef\xbb\xbf"+OLD, OLD+b"\n", OLD.replace(b"\n",b"\r")):
            self.assertEqual(G.inspect(data)["status"],"UNKNOWN")

    def test_existing_unrelated_backup_refused(self):
        original=self.prod.read_bytes()
        self.backup.write_bytes(b"unrelated")
        with self.assertRaisesRegex(ValueError,"BACKUP_BYTES_DIFFER"):
            G.replace_guard(self.prod,self.new,self.backup)
        self.assertEqual(self.prod.read_bytes(),original)

    def test_new_guard_requires_exact_bytes(self):
        self.new.write_bytes(NEW.replace(b"\n",b"\r\n"))
        with self.assertRaisesRegex(ValueError,"UNEXPECTED_NEW_GUARD_BYTES"):
            G.replace_guard(self.prod,self.new,self.backup)
        self.assertFalse(self.backup.exists())

if __name__=="__main__":unittest.main()
