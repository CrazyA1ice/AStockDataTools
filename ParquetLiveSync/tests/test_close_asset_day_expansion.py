import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import close_asset_day_expansion as C

class CloseoutTests(unittest.TestCase):
    def test_dat_preimages_exact_immutable(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);dat=p/"dat";day=dat/"SH"/"86400";day.mkdir(parents=True)
            f=day/"510300.DAT";f.write_bytes(b"native")
            out=p/"work";out.mkdir()
            r=C.dat_preimages(dat,out,["510300.SH"])
            self.assertEqual(r["510300.SH"]["sha256"],C.P.sha(f))
            self.assertEqual(Path(r["510300.SH"]["backup"]).read_bytes(),b"native")
            f.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"DAT_BACKUP_DRIFT"):C.dat_preimages(dat,out,["510300.SH"])
    def test_ambiguous_or_missing_dat_blocks(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);day=p/"dat"/"SH"/"86400";day.mkdir(parents=True)
            out=p/"work";out.mkdir()
            with self.assertRaisesRegex(ValueError,"DAT_EXACT_MATCH"):C.dat_preimages(p/"dat",out,["510300.SH"])
            for name in ("510300.DAT","510300.SH.DAT"):(day/name).write_bytes(b"native")
            with self.assertRaisesRegex(ValueError,"DAT_EXACT_MATCH"):C.dat_preimages(p/"dat",out,["510300.SH"])
if __name__=="__main__":unittest.main()
