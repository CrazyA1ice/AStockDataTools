#!/usr/bin/env python3
"""Deploy only the pinned October third-append storage guard, never market data."""
import argparse, os, subprocess
from pathlib import Path
import backtest_exact_gap_transaction_apply as A
import backtest_exact_gap_source_pilot as P
from recheck_exact_open_conflicts import daily_priority_window

OLD_COMMIT="b18e6142bbd8345fde5e8d007fdf7e45f28b2837"

def deploy(module,old_worktree):
    import live_sync as LIVE
    module=module.resolve()
    old_worktree=old_worktree.resolve()
    P.require(old_worktree.parent==module.parent/"worktrees","GUARD_OLD_WORKTREE_SCOPE")
    P.require(not daily_priority_window(),"DAILY_UPDATE_PRIORITY_WINDOW")
    A.task_disabled()
    old=subprocess.check_output(["git","-C",str(old_worktree),"show",OLD_COMMIT+":ParquetLiveSync/market_month_storage.py"])
    new=Path(__file__).with_name("market_month_storage.py").read_bytes()
    production=module/"market_month_storage.py"
    P.require(production.is_file() and not production.is_symlink(),"GUARD_PRODUCTION_SCOPE")
    LIVE.WORK=module/"work"
    with LIVE.exclusive_writer():
        A.task_disabled()
        P.require(not list((LIVE.WORK/"market_update").glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
        before=production.read_bytes()
        if before==new:
            print("RESIDUAL_STORAGE_GUARD_ALREADY_DEPLOYED="+A.sha(production),flush=True)
            return
        P.require(before.replace(b"\r\n",b"\n")==old.replace(b"\r\n",b"\n"),"GUARD_ORIGINAL_CONTENT_DRIFT")
        folder=LIVE.WORK/"backtest_targeted_repair"/P.RESIDUAL_OCT_TX
        P.require(A.sha(folder/"journal.json")==P.RESIDUAL_OCT_JOURNAL_SHA,"GUARD_JOURNAL_PIN")
        backup=folder/"production-market_month_storage.before.py"
        P.require(not backup.is_symlink(),"GUARD_BACKUP_LINK")
        if backup.exists():
            P.require(backup.read_bytes()==before,"GUARD_BACKUP_CHANGED")
        else:
            with backup.open("xb") as f:
                f.write(before);f.flush();os.fsync(f.fileno())
        temp=production.with_name(production.name+".residual-guard.part")
        P.require(not temp.exists() and not temp.is_symlink(),"GUARD_TEMP_EXISTS")
        with temp.open("xb") as f:
            f.write(new);f.flush();os.fsync(f.fileno())
        P.require(production.read_bytes()==before and temp.read_bytes()==new,"GUARD_PRECHECK")
        A.task_disabled()
        os.replace(temp,production)
        P.require(production.read_bytes()==new,"GUARD_POSTCHECK")
        print("RESIDUAL_STORAGE_GUARD_DEPLOYED="+A.sha(production),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--old-worktree",type=Path,required=True)
    a=p.parse_args()
    deploy(a.module,a.old_worktree)
