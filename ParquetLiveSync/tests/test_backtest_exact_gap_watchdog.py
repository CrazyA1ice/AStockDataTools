"""No QMT or formal file writes; exercise timeout and interrupted planning."""
import sys
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backtest_exact_gap_watchdog as W
import backtest_exact_gap_source_pilot as P

class WatchdogTests(unittest.TestCase):
    def test_interrupted_intent_only(self):
        a=("2026-10","BJ920000");b=("2026-10","BJ920001")
        c=("2026-10","BJ920002");d=("2026-11","BJ920000")
        jobs={k:{1,2} for k in (a,b,c,d)}
        self.assertEqual(P.interrupted_minute_jobs(jobs,{a,b,d},{b},"2026-10"),[a])
    def test_cache_only_command_has_no_download_budget(self):
        cmd=W.command(Path("root"),Path("work"),"2026-10",30,True)
        self.assertIn("--interrupted-only",cmd)
        self.assertIn("--checkpoint-minutes",cmd)
        self.assertEqual(cmd[cmd.index("--download-budget")+1],"0")
        cmd=W.command(Path("root"),Path("work"),"2026-10",30,False)
        self.assertNotIn("--interrupted-only",cmd)
        self.assertEqual(cmd[cmd.index("--download-budget")+1],"30")
    def test_timeout_not_retried(self):
        calls=[]
        def runner(cmd,**kw):
            calls.append((cmd,kw))
            raise subprocess.TimeoutExpired(cmd,kw["timeout"])
        self.assertEqual(W.run_child(["fake"],60,runner=runner),124)
        self.assertEqual(len(calls),1)
    def test_child_exit_preserved(self):
        self.assertEqual(W.run_child(["fake"],60,runner=lambda *a,**k:SimpleNamespace(returncode=7)),7)

if __name__=="__main__":unittest.main()
