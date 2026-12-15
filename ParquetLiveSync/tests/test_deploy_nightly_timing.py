import subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import qmt_daily_state_watchdog as W
import deploy_nightly_timing as D

class TimingDeployTests(unittest.TestCase):
    def test_watchdog_exact_command_and_exit(self):
        seen=[];lines=[]
        def runner(cmd,**kw):
            seen.append((cmd,kw));return SimpleNamespace(returncode=7)
        self.assertEqual(W.run(Path("state.py"),Path("root"),Path("work"),runner=runner,emit=lines.append),7)
        self.assertEqual(seen[0][0],[sys.executable,"-u","-B","state.py","--root","root","--work","work","--apply"])
        self.assertEqual(seen[0][1],{"timeout":180})
        self.assertIn('"exit_code": 7',lines[-1])
    def test_watchdog_timeout_not_success(self):
        def runner(cmd,**kw):raise subprocess.TimeoutExpired(cmd,180)
        lines=[]
        self.assertEqual(W.run(Path("state.py"),Path("root"),Path("work"),runner=runner,emit=lines.append),124)
        self.assertIn('"stage_success": false',lines[-1])
        self.assertIn('"process_tree_termination_verified": false',lines[-1])
    def test_merge_preserves_local_disjoint_edit(self):
        base=b"a\nb\nc\nd\ne\nf\ng\n"
        local=base.replace(b"a\n",b"local\n")
        incoming=base.replace(b"g\n",b"new\n")
        with tempfile.TemporaryDirectory() as tmp:
            out=D.merge("x.py",local,base,incoming,Path(tmp))
            self.assertEqual(out,b"local\nb\nc\nd\ne\nf\nnew\n")
    def test_merge_conflict_and_unexpected_new_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            with self.assertRaisesRegex(ValueError,"LOCAL_MERGE_CONFLICT"):
                D.merge("x.py",b"local\n",b"base\n",b"new\n",p)
            with self.assertRaisesRegex(ValueError,"NEW_FILE_CONFLICT"):
                D.merge(D.NEW,b"local",None,b"new",p)
            self.assertEqual(D.merge(D.NEW,None,None,b"new",p),b"new")
    def test_noop_preserves_local_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(D.merge("x.ps1",b"\xef\xbb\xbfhello\r\n",b"old\n",b"hello\n",Path(tmp)),b"\xef\xbb\xbfhello\r\n")

    def test_cache_batch_deploy_scope_is_exact_single_file(self):
        base,files,label,backup=D.component_scope("cache-batch")
        self.assertEqual(base,"55f7135150560e318a343dd2f5ac4bf1abbeb9ba")
        self.assertEqual(files,("update_market.py",))
        self.assertEqual(label,"DAILY_CACHE_BATCH")
        self.assertEqual(backup,"daily-cache-batch-deploy")
        self.assertEqual(D.component_scope("timing")[1],D.FILES)
        with self.assertRaises(ValueError):D.component_scope("all")
if __name__=="__main__":unittest.main()
