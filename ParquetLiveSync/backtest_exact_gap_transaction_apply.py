#!/usr/bin/env python3
"""Commit ONLY the owner-accepted 541-stockday November transaction.

Caller must disable the single Windows task and stop external readers.
No QMT calls, no new candidate construction. SHA-bound per-file atomic
replacement; not a cross-file atomic transaction. On interruption leave
task disabled and rerun with the same journal to resume.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_transaction_prepare as T

JOURNAL_SHA="f870ea17d458f6ba83190fb25791c62a1a27bae9e48cb61805d41077a1a2bb26"
PATCH_SHA="9696778a32116d416764115521480097c9cf51f185d6ffbdc3eb3008726fcab6"
DAY_SHA="eb8bbcf7d465831ea363ce91be8385c4c7c1d6d54c7f883d2beea4bfa84a0545"
STOCKDAYS=541
TASK="AStockDataTools-ParquetLiveSync"
PATCH_FOLDER="exact-five-period-patch-20261207-195835-234220"
TRANSACTION_FOLDER="exact-append-transaction-20261207-205350-756520"

def sha(path):
    path=Path(path)
    P.require(not path.is_symlink() and path.is_file(),"MISSING_OR_LINKED_FILE:"+str(path))
    with path.open("rb") as f:
        h=hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
        return h.hexdigest()

def task_disabled():
    if os.name!="nt":
        raise ValueError("WINDOWS_TASK_GUARD_REQUIRED")
    engine=Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    command="(Get-ScheduledTask -TaskName '"+TASK+"' -ErrorAction Stop).State.ToString()"
    p=subprocess.run([str(engine),"-NoProfile","-NonInteractive","-Command",command],
                     capture_output=True,text=True,timeout=30,check=True)
    P.require(p.stdout.strip()=="Disabled","SCHEDULE_MUST_REMAIN_DISABLED")

def preflight(targets,folder,entries):
    P.require(set(targets)==set(entries),"TARGET_SCOPE")
    states={}
    for k,target in targets.items():
        e=entries[k]
        P.require(e["old"]!=e["new"],"UNCHANGED_TARGET:"+k)
        backup=folder/"backups"/(k+target.suffix)
        staged=folder/(k+target.suffix)
        P.require(Path(e["backup"]).resolve()==backup.resolve() and sha(backup)==e["old"],"BACKUP_CHANGED:"+k)
        P.require(sha(staged)==e["new"],"STAGED_CHANGED:"+k)
        current=sha(target)
        P.require(current in (e["old"],e["new"]),"EXTERNAL_TARGET_CHANGE:"+k)
        states[k]="NEW" if current==e["new"] else "OLD"
    return states

def swap(targets,folder,entries,guard,emit=print):
    # All files and backups checked before the first swap.
    states=preflight(targets,folder,entries)
    for k,target in targets.items():
        guard()
        e=entries[k]
        current=sha(target)
        P.require(current in (e["old"],e["new"]),"EXTERNAL_TARGET_CHANGE:"+k)
        if current==e["new"]:
            emit("EXACT_APPEND_ALREADY_SWAPPED="+k)
            continue
        staged=folder/(k+target.suffix)
        scratch=target.with_name(target.name+".exact-gap-541.part")
        P.require(not scratch.is_symlink(),"SCRATCH_LINK")
        # Only our own deterministic scratch from a previous interrupted copy.
        if scratch.exists():
            P.require(scratch.is_file(),"SCRATCH_NOT_FILE")
            scratch.unlink()
        with staged.open("rb") as src,scratch.open("xb") as dst:
            shutil.copyfileobj(src,dst,1024*1024)
            dst.flush()
            os.fsync(dst.fileno())
        P.require(sha(scratch)==e["new"] and sha(target)==e["old"],"SWAP_PRECHECK:"+k)
        guard()
        os.replace(scratch,target)
        P.require(sha(target)==e["new"],"SWAP_POSTCHECK:"+k)
        emit("EXACT_APPEND_SWAPPED="+k)
    P.require(all(sha(targets[k])==e["new"] for k,e in entries.items()),"FINAL_SHA")
    return states

def run(root,work,folder,*,apply=False):
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import finish_paid241_cutover as F
    import backtest_targeted_market_contract as M
    base=L.storage_root(root)
    workspace=work.parent/"market_update"
    P.require(folder.resolve().parent==work.resolve() and folder.name==TRANSACTION_FOLDER
              and not folder.is_symlink(),"TRANSACTION_FOLDER_SCOPE")
    jp=folder/"journal.json"
    P.require(sha(jp)==JOURNAL_SHA,"OWNER_JOURNAL_SHA")
    doc=P.load(jp)
    P.require(doc["format"]==T.FORMAT and doc["root"]==str(base.resolve()) and doc["month"]==T.MONTH
              and doc["status"]=="PREPARED_NOT_APPLIED" and doc["stockdays"]==STOCKDAYS
              and doc["patch_receipt_sha256"]==PATCH_SHA and doc["day_sha256"]==DAY_SHA
              and doc["formal_market_files_written"] is False,"OWNER_JOURNAL_SCOPE")
    receipt=work/PATCH_FOLDER/"receipt.json"
    P.require(sha(receipt)==PATCH_SHA,"PATCH_RECEIPT_CHANGED")
    m,keys=T.validate_scope(P.load(receipt))
    P.require(len(keys)==STOCKDAYS,"PATCH_STOCKDAYS")
    for p,n in T.PERIOD_COUNTS.items():
        c=doc["counts"][p]
        P.require(c["added"]==n*STOCKDAYS and c["total_rows"]==c["old_rows"]+c["added"],"JOURNAL_COUNTS:"+p)
    targets={p:M.month_path(base,p,T.MONTH) for p in T.PERIOD_COUNTS}
    for p in D.PERIODS: targets["tx_"+p]=F.txpath(workspace,p,T.MONTH)
    targets.update(minute_ledger=workspace/"commits.json",derived_ledger=workspace/"four_cycle_commits.json")
    def guard():
        if apply: task_disabled()
        P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    guard()
    P.require(sha(M.month_path(base,"day",T.MONTH))==DAY_SHA,"INDEPENDENT_DAY_CHANGED")
    states=preflight(targets,folder,doc["entries"])
    if not apply:
        result={"status":"EXACT_APPEND_PREFLIGHT_PASS","states":states,"stockdays":STOCKDAYS,
                "formal_market_files_written":False}
        print("EXACT_APPEND_APPLY_RESULT="+json.dumps(result,sort_keys=True),flush=True)
        return result
    swap(targets,folder,doc["entries"],guard,lambda x:print(x,flush=True))
    P.require(sha(M.month_path(base,"day",T.MONTH))==DAY_SHA,"INDEPENDENT_DAY_CHANGED")
    ledger=S.state_for(root,workspace=workspace)
    derived=D._ledger(root,workspace)
    entry=ledger["periods"]["1min"][T.MONTH]
    P.require(entry["sha256"]==doc["entries"]["1min"]["new"]
              and entry["rows"]==doc["counts"]["1min"]["total_rows"]
              and "EXACT_GAP_APPEND:"+PATCH_SHA in entry["sources"],"FINAL_MINUTE_LEDGER")
    for p in D.PERIODS:
        e=derived["months"][p][T.MONTH]
        P.require(e["sha256"]==doc["entries"][p]["new"] and e["source_month_sha256"]==entry["sha256"],"FINAL_DERIVED_LEDGER:"+p)
    result={"format":T.FORMAT,"status":"EXACT_FIVE_PERIOD_APPEND_COMMITTED",
            "journal_sha256":JOURNAL_SHA,"stockdays":STOCKDAYS,
            "added_rows":{p:c["added"] for p,c in doc["counts"].items()},
            "formal_market_files_written":True,"day_unchanged":True,"scheduler_remains_disabled":True,
            "qmt_download_calls":0}
    S._save(folder/"complete.json",result)
    print("EXACT_APPEND_APPLY_RESULT="+json.dumps(result,sort_keys=True),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","work","transaction-dir"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():
        run(a.root,a.work,a.transaction_dir,apply=a.apply)

if __name__=="__main__":main()
