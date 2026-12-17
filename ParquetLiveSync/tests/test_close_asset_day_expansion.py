import sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import close_asset_day_expansion as C

class CloseoutTests(unittest.TestCase):
    def test_closeout_uses_plan_root_not_batch_directory(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"AllCycleAStockData";root.mkdir()
            module=Path(d)/"ParquetLiveSync";module.mkdir()
            extra,out=C.P.paths(root,module)
            batch=out/"day-cache-expansion"/"batch-001"
            with patch.object(C.X,"paths",return_value=(extra,batch,{},92)), patch.object(C.P,"load_plan",return_value={"plan":True}) as load:
                self.assertEqual(C.closeout_paths(root,module),(extra,out,{"plan":True}))
                load.assert_called_once_with(extra,out,C.D.PLAN)
            with patch.object(C.X,"paths",return_value=(extra,out,{},92)):
                with self.assertRaisesRegex(ValueError,"CLOSEOUT_PATH_SCOPE"):
                    C.closeout_paths(root,module)

    def test_sdk_datadir_parent_component_and_wrong_root(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);dat=p/"datadir";dat.mkdir();(p/"bin.x64").mkdir()
            sdk=SimpleNamespace(get_data_dir=lambda:str(p/"bin.x64"/".."/"datadir"))
            C.verify_sdk_datadir(sdk,dat)
            other=p/"other";other.mkdir()
            with self.assertRaisesRegex(ValueError,"SDK_DAT_ROOT_MISMATCH"):
                C.verify_sdk_datadir(sdk,other)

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
