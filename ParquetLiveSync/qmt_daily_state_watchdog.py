#!/usr/bin/env python3
"""Explicit nightly trade-state subprocess watchdog, no shell -c quoting.

Preserve the existing 180-second direct-child timeout. It is not a
Windows process-tree termination guarantee; never claim that the lock
has been released just because the watchdog exited.
"""
from __future__ import annotations
import argparse,json,subprocess,sys,time
from pathlib import Path

TIMEOUT=180

def run(script,root,work,*,runner=subprocess.run,clock=time.monotonic,emit=print):
    start=clock()
    def log(tag,**data):
        emit(tag+"="+json.dumps(data,sort_keys=True))
    log("QMT_DAILY_STATE_WATCHDOG_START",timeout_seconds=TIMEOUT)
    try:
        result=runner([sys.executable,"-u","-B",str(script),"--root",str(root),
            "--work",str(work),"--apply"],timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        log("QMT_DAILY_STATE_WATCHDOG_TIMEOUT",timeout_seconds=TIMEOUT,
            elapsed_seconds=round(clock()-start,3),stage_success=False,
            process_tree_termination_verified=False)
        return 124
    log("QMT_DAILY_STATE_WATCHDOG_END",exit_code=result.returncode,
        elapsed_seconds=round(clock()-start,3))
    return result.returncode

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    return run(Path(__file__).resolve().with_name("qmt_daily_trade_state_snapshot.py"),
        a.root,a.work,emit=lambda line:print(line,flush=True))
if __name__=="__main__":sys.exit(main())
