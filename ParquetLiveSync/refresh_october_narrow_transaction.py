#!/usr/bin/env python3
"""Refresh ONLY the shared ledgers of the exact unapplied October transaction.

No formal writes, QMT downloads, or Parquet reconstruction. The original
journal stays immutable. A refreshed journal needs a separate explicit pin
before application. Private staged files/backups are reused by hard link;
all hashes are checked again. Never link a live formal file.
"""
import argparse
import copy
from datetime import datetime
import json
import os
from pathlib import Path
import sys

import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_transaction_apply as A
import backtest_exact_gap_transaction_prepare as T
from recheck_exact_open_conflicts import daily_priority_window

MONTH="2026-10"
SHARED=("minute_ledger","derived_ledger")

def merge_shared(old,staged,current,paths):
    """Original staged ledger must differ only at exact October entries."""
    check=copy.deepcopy(old)
    result=copy.deepcopy(current)
    for path in paths:
        def parent(doc):
            for k in path[:-1]:doc=doc[k]
            return doc
        x,y,z=parent(old),parent(staged),parent(current)
        k=path[-1]
        P.require(x[k]!=y[k],"REFRESH_NO_ORIGINAL_DELTA")
        P.require(z[k]==x[k],"REFRESH_OCTOBER_LEDGER_ENTRY_CHANGED")
        parent(check)[k]=copy.deepcopy(y[k])
        parent(result)[k]=copy.deepcopy(y[k])
    P.require(check==staged,"REFRESH_ORIGINAL_DELTA_OUTSIDE_OCTOBER")
    return result

def link_private(src,dst,expected):
    P.require(A.sha(src)==expected,"REFRESH_PRIVATE_SOURCE_SHA")
    os.link(src,dst)
    P.require(A.sha(dst)==expected,"REFRESH_PRIVATE_LINK_SHA")

def emit(status,**kw):
    print("OCTOBER_TRANSACTION_REFRESH="+json.dumps(dict(status=status,
        formal_market_files_written=False,qmt_download_calls=0,**kw),
        sort_keys=True),flush=True)

def run(root,work):
    if daily_priority_window():
        emit("DAILY_UPDATE_PRIORITY_WINDOW");return 75
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import finish_paid241_cutover as F
    import backtest_targeted_market_contract as M
    import backtest_exact_gap_closeout as C
    from deploy_october_narrow_guard import safe_file
    base=L.storage_root(root);workspace=work.parent/"market_update"
    folder=work/P.NARROW_OCT_TX;patch=work/P.NARROW_OCT_PATCH
    doc,m,keys,journal_sha,patch_sha,day_sha,stockdays=A.binding(
        work,folder,patch,P.NARROW_OCT_JOURNAL_SHA)
    P.require(doc["month"]==MONTH and doc["root"]==str(base.resolve()),
              "REFRESH_TRANSACTION_SCOPE")
    P.require(not (folder/"complete.json").exists(),"REFRESH_ALREADY_COMMITTED")
    P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    A.verify_narrow_gate(work.parent.parent/"update_market.py",
        Path(__file__).with_name("update_market.py"),T.NARROW_GATE_SHA)
    P.require(A.sha(work.parent.parent/"market_month_storage.py")==A.sha(Path(S.__file__)),
              "REFRESH_PRODUCTION_STORAGE_GUARD")
    P.require(A.sha(work/"minute-exact-review.json")==P.NARROW_NOV_REBASED_REPORT_SHA
              and A.sha(M.month_path(base,"day",MONTH))==day_sha,"REFRESH_REPORT_OR_DAY_CHANGED")
    _,_,jobs,report=P.plan(work)
    classes=C.classify_keys(work,jobs,report)
    P.require(keys=={k for k,v in classes.items() if k[0][:7]==MONTH and v=="OPEN_PRICE_CONFLICT"},
              "REFRESH_EXACT_KEYS")
    targets={p:M.month_path(base,p,MONTH) for p in T.PERIOD_COUNTS}
    for p in D.PERIODS:targets["tx_"+p]=F.txpath(workspace,p,MONTH)
    targets.update(minute_ledger=workspace/"commits.json",derived_ledger=workspace/"four_cycle_commits.json")
    P.require(set(targets)==set(doc["entries"]),"REFRESH_TARGET_SCOPE")
    fixed={k:v for k,v in targets.items() if k not in SHARED}
    states=A.preflight(fixed,folder,{k:doc["entries"][k] for k in fixed})
    P.require(all(v=="OLD" for v in states.values()),"REFRESH_FORMAL_DATA_NOT_ENTIRELY_OLD")
    current_hash={k:A.sha(v) for k,v in targets.items()}
    current_docs={"minute_ledger":S.state_for(root,workspace=workspace),
                  "derived_ledger":D._ledger(root,workspace)}
    merged={}
    for k in SHARED:
        e=doc["entries"][k];backup=folder/"backups"/(k+".json");staged=folder/(k+".json")
        P.require(Path(e["backup"]).resolve()==backup.resolve()
                  and A.sha(backup)==e["old"] and A.sha(staged)==e["new"],"REFRESH_LEDGER_SHA:"+k)
        old=P.load(backup);new=P.load(staged)
        current=current_docs[k]
        P.require(current==json.loads(safe_file(targets[k])) and A.sha(targets[k])==current_hash[k],
                  "REFRESH_CURRENT_LEDGER_CHANGED")
        paths=[("periods","1min",MONTH)] if k=="minute_ledger" else [
            ("months",p,MONTH) for p in D.PERIODS]
        merged[k]=merge_shared(old,new,current,paths)
    P.require(S.accepted_historical_contract(MONTH,current_docs["minute_ledger"]["periods"]["1min"][MONTH])
              and S.accepted_historical_contract(MONTH,merged["minute_ledger"]["periods"]["1min"][MONTH]),
              "REFRESH_OCTOBER_CONTRACT")
    P.require(all(A.sha(v)==current_hash[k] for k,v in targets.items()),"REFRESH_TARGET_CHANGED")
    if all(current_hash[k]==doc["entries"][k]["old"] for k in SHARED):
        emit("ORIGINAL_JOURNAL_STILL_VALID",journal_sha256=journal_sha,run_dir=str(folder))
        return 0
    if daily_priority_window():
        emit("DAILY_UPDATE_PRIORITY_WINDOW");return 75
    out=work/("exact-append-transaction-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir();(out/"backups").mkdir()
    entries={}
    for k,target in fixed.items():
        name=k+target.suffix;e=doc["entries"][k]
        link_private(folder/name,out/name,e["new"])
        link_private(folder/"backups"/name,out/"backups"/name,e["old"])
        entries[k]=dict(e,backup=str(out/"backups"/name))
    for k in SHARED:
        backup=out/"backups"/(k+".json");staged=out/(k+".json")
        data=safe_file(targets[k])
        with backup.open("xb") as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        P.require(A.sha(backup)==current_hash[k],"REFRESH_LEDGER_BACKUP")
        S._save(staged,merged[k])
        entries[k]=dict(old=current_hash[k],new=A.sha(staged),backup=str(backup))
    P.require(all(A.sha(v)==current_hash[k] for k,v in targets.items())
              and A.sha(folder/"journal.json")==journal_sha
              and A.sha(work/"minute-exact-review.json")==P.NARROW_NOV_REBASED_REPORT_SHA,
              "REFRESH_FINAL_SOURCE_CHANGED")
    P.require(all(v=="OLD" for v in A.preflight(targets,out,entries).values()),"REFRESH_FINAL_PREFLIGHT")
    journal=dict(doc,entries=entries,run_dir=str(out),refresh_parent_journal_sha256=journal_sha)
    S._save(out/"journal.json",journal)
    emit("REFRESHED_PRIVATE_JOURNAL_REQUIRES_EXACT_PIN",run_dir=str(out),
        journal_sha256=A.sha(out/"journal.json"),parent_journal_sha256=journal_sha,
        stockdays=stockdays,new_minute_sha256=entries["1min"]["new"],
        changed_shared_ledgers=[k for k in SHARED if current_hash[k]!=doc["entries"][k]["old"]],
        refreshed_ledger_entries={k:entries[k] for k in SHARED},
        parquet_reconstructed=False)
    return 76

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,type=Path)
    p.add_argument("--work",required=True,type=Path)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    if daily_priority_window():
        emit("DAILY_UPDATE_PRIORITY_WINDOW");return 75
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():return run(a.root,a.work)
if __name__=="__main__":sys.exit(main())
