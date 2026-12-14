#!/usr/bin/env python3
"""Run minute-only recovery in bounded child processes.

No retry on timeout; native QMT may still be busy. The caller must hold the
scheduled updater's named mutex. Child owns the production Python writer
lock. Completed per-job receipts survive a timeout.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys
import backtest_exact_gap_source_pilot as P

def command(root,work,month,limit,interrupted):
    cmd=[sys.executable,"-u","-B",str(Path(__file__).with_name("backtest_exact_gap_source_pilot.py")),
         "--root",str(root),"--work",str(work),"--probe","--day-jobs","0",
         "--minute-jobs",str(limit),"--minute-month",month,"--checkpoint-minutes",
         "--download-budget",str(0 if interrupted else limit)]
    if interrupted:cmd.append("--interrupted-only")
    return cmd

def run_child(cmd,seconds,*,runner=subprocess.run):
    try:
        result=runner(cmd,timeout=seconds,check=False)
    except subprocess.TimeoutExpired:
        print("EXACT_GAP_WATCHDOG="+json.dumps({"status":"TIMEOUT_CHILD_TERMINATED",
              "timeout_seconds":seconds,"retry":False,"formal_market_files_written":False}),flush=True)
        return 124
    return result.returncode

def run(root,work,month,batches,limit,seconds):
    for interrupted in (True,False):
        for i in range(batches):
            _,_,jobs,report=P.plan(work)
            attempts=P.attempted(work,"minute",jobs)
            reviews=P.reviewed_minute_jobs(work,jobs,report)
            eligible=(P.interrupted_minute_jobs(jobs,attempts,reviews,month) if interrupted
                      else P.select_minute_jobs(jobs,attempts,reviews,download_budget=limit,month=month))
            if not eligible:break
            print("EXACT_GAP_WATCHDOG="+json.dumps({"status":"START","cache_only":interrupted,
                  "eligible_jobs":len(eligible),"batch":i+1,"timeout_seconds":seconds}),flush=True)
            rc=run_child(command(root,work,month,limit,interrupted),seconds)
            if rc:return rc
            _,_,jobs,report=P.plan(work)
            attempts=P.attempted(work,"minute",jobs);reviews=P.reviewed_minute_jobs(work,jobs,report)
            remaining=(P.interrupted_minute_jobs(jobs,attempts,reviews,month) if interrupted
                       else P.select_minute_jobs(jobs,attempts,reviews,download_budget=limit,month=month))
            if len(remaining)>=len(eligible):
                print("EXACT_GAP_WATCHDOG=NO_PROGRESS_STOP",flush=True)
                return 2
        if interrupted:
            _,_,jobs,report=P.plan(work)
            if P.interrupted_minute_jobs(jobs,P.attempted(work,"minute",jobs),P.reviewed_minute_jobs(work,jobs,report),month):
                print("EXACT_GAP_WATCHDOG=INTERRUPTED_REVIEW_INCOMPLETE_STOP",flush=True)
                return 2
    return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--minute-month",choices=("2026-10","2026-11"),required=True)
    p.add_argument("--batches",type=int,default=10)
    p.add_argument("--minute-jobs",type=int,default=30)
    p.add_argument("--timeout-seconds",type=int,default=300)
    a=p.parse_args()
    P.require(1<=a.batches<=12 and 1<=a.minute_jobs<=30 and 30<=a.timeout_seconds<=900,"WATCHDOG_BOUNDS")
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    sys.exit(run(a.root,a.work,a.minute_month,a.batches,a.minute_jobs,a.timeout_seconds))

if __name__=="__main__":main()
