#!/usr/bin/env python3
"""Commit an explicitly SHA-pinned, prepared November or pinned October append transaction.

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
import re
from pathlib import Path
import shutil
import subprocess
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_transaction_prepare as T

JOURNAL_SHA="f870ea17d458f6ba83190fb25791c62a1a27bae9e48cb61805d41077a1a2bb26"
PATCH_SHA="9696778a32116d416764115521480097c9cf51f185d6ffbdc3eb3008726fcab6"
DAY_SHA="eb8bbcf7d465831ea363ce91be8385c4c7c1d6d54c7f883d2beea4bfa84a0545"
STOCKDAYS=541
OCT_JOURNAL_SHA="cbd97bd42961c6c268ab4f01124883e54a5df93b3f8ae24b6a8e34bde7dc598b"
OCT_TRANSACTION_FOLDER="exact-append-transaction-20261208-120430-784045"
DEC_JOURNAL_SHA="22a1132a30bca68207f716d535834229ef57a2587a56f278a52fc35e5656c4fe"
DEC_PATCH_SHA="4d190a16b7ca0f3a152e9c056a9dc6636edb17f51cfadc8160003c666ae58839"
DEC_DAY_SHA="b5d21b6f85d29d1db51b3dd6eb706cf776c52058422b8589d91a4e4e23426224"
DEC_TRANSACTION_FOLDER="exact-append-transaction-20261210-233657-874149"
DEC_PATCH_FOLDER="exact-five-period-patch-20261210-233648-924131"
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

def verify_narrow_gate(production,loaded,expected):
    """Keep the deployed raw SHA pin; permit only LF/CRLF checkout differences."""
    production=Path(production);loaded=Path(loaded)
    raw_production=sha(production);raw_loaded=sha(loaded)
    prod_bytes=production.read_bytes();loaded_bytes=loaded.read_bytes()
    P.require(hashlib.sha256(prod_bytes).hexdigest()==raw_production
              and hashlib.sha256(loaded_bytes).hexdigest()==raw_loaded,
              "NARROW_HISTORY_GATE_READ_CHANGED")
    same=prod_bytes.replace(b"\r\n",b"\n")==loaded_bytes.replace(b"\r\n",b"\n")
    print("NARROW_HISTORY_GATE_CHECK="+json.dumps(dict(
        production_sha256=raw_production,loaded_sha256=raw_loaded,
        expected_production_sha256=expected,lf_bytes_identical=same),
        sort_keys=True),flush=True)
    P.require(raw_production==expected and same,"NARROW_HISTORY_PRODUCTION_GATE_CHANGED")
    return raw_production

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

def verify_october_refresh_binding(doc,journal_sha):
    """Refuse any unpinned refresh parent or shared-ledger pre/post image."""
    if journal_sha==P.NARROW_OCT_REFRESH_JOURNAL_SHA:
        P.require(doc.get("refresh_parent_journal_sha256")==P.NARROW_OCT_JOURNAL_SHA,
                  "REFRESH_PARENT_JOURNAL_PIN")
        for k,(old,new) in P.NARROW_OCT_REFRESH_LEDGERS.items():
            e=doc.get("entries",{}).get(k,{})
            P.require((e.get("old"),e.get("new"))==(old,new),"REFRESH_SHARED_LEDGER_PIN:"+k)


def binding(work,folder,patch_dir=None,journal_sha=None):
    """Explicit owner journal digest, or the historical first-batch pin."""
    if patch_dir is None and journal_sha is None:
        patch_dir=work/PATCH_FOLDER
        journal_sha=JOURNAL_SHA
        P.require(folder.name==TRANSACTION_FOLDER,"FIRST_TRANSACTION_SCOPE")
    P.require(patch_dir is not None and isinstance(journal_sha,str)
              and re.fullmatch(r"[0-9a-f]{64}",journal_sha),"EXPLICIT_JOURNAL_PIN_REQUIRED")
    residual_oct=patch_dir.name==P.RESIDUAL_OCT_PATCH
    residual_nov=patch_dir.name==P.RESIDUAL_NOV_PATCH
    residual=residual_oct or residual_nov
    for path,prefix in ((folder,"exact-append-transaction-"),(patch_dir,"residual-strict-five-period-" if residual else "exact-five-period-patch-")):
        P.require(path.resolve().parent==work.resolve() and path.name.startswith(prefix)
                  and not path.is_symlink(),"TRANSACTION_OR_PATCH_SCOPE")
    jp=folder/"journal.json"
    P.require(sha(jp)==journal_sha,"OWNER_JOURNAL_SHA")
    doc=P.load(jp)
    pp=patch_dir/"receipt.json"
    patch_sha=sha(pp)
    P.require(doc.get("patch_receipt_sha256")==patch_sha,"PATCH_RECEIPT_CHANGED")
    month=doc.get("month")
    P.require(month in (T.MONTH,T.OCT,T.DEC),"OWNER_JOURNAL_MONTH")
    patch_doc=P.load(pp)
    if residual:
        validate=T.validate_residual_november_scope if residual_nov else T.validate_residual_october_scope
        proof_check=P.residual_nov_proof if residual_nov else P.residual_oct_proof
        m,keys=validate(patch_doc,month,patch_dir.name,patch_sha)
        P.require(proof_check(dict(repair_kind=doc.get("repair_kind"),month=month,
            journal_sha256=journal_sha,patch_receipt_sha256=patch_sha,
            old_minute_sha256=doc["entries"]["1min"]["old"],new_minute_sha256=doc["entries"]["1min"]["new"],
            day_sha256=m["day_sha256"],transaction_folder=folder.name,patch_folder=patch_dir.name,
            committed_keys=[list(k) for k in sorted(keys)]))
            and doc.get("append_authorized") is False
            and doc.get("production_guard_required") is (not residual_nov)
            and doc.get("minute_report_sha256")==(T.RESIDUAL_NOV_REPORT_SHA if residual_nov else T.RESIDUAL_OCT_REPORT_SHA)
            and doc.get("source_receipt_sha256")==patch_doc["source_receipt_sha256"]
            and doc.get("source_candidate_sha256")==patch_doc["source_candidate_sha256"],
            "RESIDUAL_HISTORY_OWNER_PIN")
    else:
        m,keys=T.validate_scope(patch_doc,month)
    if patch_doc.get("repair_kind")==T.NARROW_HISTORY_KIND:
        P.require(P.narrow_history_proof(dict(repair_kind=P.NARROW_KIND,month=month,
                  journal_sha256=journal_sha,patch_receipt_sha256=patch_sha,
                  old_minute_sha256=doc["entries"]["1min"]["old"],
                  new_minute_sha256=doc["entries"]["1min"]["new"],day_sha256=m["day_sha256"],
                  transaction_folder=folder.name,patch_folder=patch_dir.name,
                  committed_keys=[list(k) for k in sorted(keys)])),"NARROW_HISTORY_OWNER_PIN")
    if month==T.OCT and patch_doc.get("repair_kind")==T.NARROW_HISTORY_KIND:
        verify_october_refresh_binding(doc,journal_sha)
    if month==T.OCT and not residual and patch_doc.get("repair_kind")!=T.NARROW_HISTORY_KIND:
        P.require(journal_sha==OCT_JOURNAL_SHA and folder.name==OCT_TRANSACTION_FOLDER
                  and patch_dir.name==T.OCT_PATCH_FOLDER,"OCTOBER_OWNER_PIN")
        T.validate_october(m,keys)
    if month==T.DEC:
        P.require(journal_sha==DEC_JOURNAL_SHA and patch_sha==DEC_PATCH_SHA
                  and folder.name==DEC_TRANSACTION_FOLDER and patch_dir.name==DEC_PATCH_FOLDER
                  and keys=={T.DEC_KEY} and m["day_sha256"]==DEC_DAY_SHA,"DECEMBER_OWNER_PIN")
    stockdays=len(keys);day_sha=doc.get("day_sha256")
    P.require(doc.get("format")==T.FORMAT and doc.get("month")==month
              and doc.get("status")=="PREPARED_NOT_APPLIED"
              and doc.get("formal_market_files_written") is False
              and doc.get("stockdays")==stockdays and day_sha==m["day_sha256"],"OWNER_JOURNAL_SCOPE")
    P.require(Path(doc["run_dir"]).resolve()==folder.resolve(),"JOURNAL_RUN_DIR")
    P.require(all(doc["entries"][p]["old"]==m["formal_sha256"][p] for p in T.PERIOD_COUNTS),"PATCH_BASE_SHA")
    for p,n in T.PERIOD_COUNTS.items():
        c=doc["counts"][p]
        P.require(c["added"]==n*stockdays and c["total_rows"]==c["old_rows"]+c["added"],"JOURNAL_COUNTS:"+p)
    return doc,m,keys,journal_sha,patch_sha,day_sha,stockdays

def run(root,work,folder,*,apply=False,patch_dir=None,journal_sha=None):
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import finish_paid241_cutover as F
    import backtest_targeted_market_contract as M
    base=L.storage_root(root)
    workspace=work.parent/"market_update"
    doc,m,keys,journal_sha,patch_sha,day_sha,stockdays=binding(work,folder,patch_dir,journal_sha)
    P.require(doc["root"]==str(base.resolve()),"OWNER_JOURNAL_ROOT")
    month=doc["month"]
    patch_dir=patch_dir or work/PATCH_FOLDER
    patch_doc=P.load(patch_dir/"receipt.json")
    narrow=patch_doc.get("repair_kind")==T.NARROW_HISTORY_KIND
    residual_nov=patch_dir.name==P.RESIDUAL_NOV_PATCH
    residual=patch_dir.name==P.RESIDUAL_OCT_PATCH or residual_nov
    targets={p:M.month_path(base,p,month) for p in T.PERIOD_COUNTS}
    for p in D.PERIODS: targets["tx_"+p]=F.txpath(workspace,p,month)
    targets.update(minute_ledger=workspace/"commits.json",derived_ledger=workspace/"four_cycle_commits.json")
    def guard():
        if apply: task_disabled()
        P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    guard()
    P.require(sha(M.month_path(base,"day",month))==day_sha,"INDEPENDENT_DAY_CHANGED")
    states=preflight(targets,folder,doc["entries"])
    if narrow or residual:
        import pyarrow.parquet as pq
        import backtest_exact_gap_closeout as C
        import update_market as U
        import backtest_targeted_day_repair as H
        verify_narrow_gate(work.parent.parent/"update_market.py",Path(U.__file__),T.NARROW_GATE_SHA)
        report_path=work/"minute-exact-review.json"
        _,_,jobs,report=P.plan(work)
        current_report_sha=sha(report_path)
        original_report_sha=patch_doc["minute_report_sha256"]
        if month==T.OCT and not residual:
            P.require(any(P.narrow_nov_proof(p) for p in P.rebase_chain(report)),
                      "NARROW_OCTOBER_NOVEMBER_REBASE_REQUIRED")
            P.require(sha(work/("minute-exact-review-pre-append-"+original_report_sha+".json"))==original_report_sha,
                      "NARROW_OCTOBER_ORIGINAL_REPORT_CHANGED")
        expected_report_sha=(T.RESIDUAL_NOV_REPORT_SHA if residual_nov else
                             T.RESIDUAL_OCT_REPORT_SHA if residual else
                             P.NARROW_NOV_REBASED_REPORT_SHA if month==T.OCT else original_report_sha)
        if current_report_sha==expected_report_sha:
            classes=C.classify_keys(work,jobs,report)
            if residual_nov:
                T.validate_residual_november_report(report,classes,keys,current_report_sha,
                    sha(work/("minute-exact-review-pre-append-"+T.RESIDUAL_OCT_REPORT_SHA+".json")))
            elif residual:
                P.require(all(classes.get(k)=="QMT_INCOMPLETE_GRID" for k in keys)
                    and any(P.narrow_oct_proof(p) for p in P.rebase_chain(report)),
                    "RESIDUAL_OCTOBER_CLASSIFICATION_SCOPE")
            else:
                P.require(keys=={k for k,v in classes.items() if k[0][:7]==month and v=="OPEN_PRICE_CONFLICT"},
                          "NARROW_HISTORY_EXACT_CLASSIFICATION_SCOPE")
        else:
            proof_check=P.residual_history_proof if residual else P.narrow_history_proof
            P.require(all(v=="NEW" for v in states.values())
                      and any(proof_check(p) and {tuple(k) for k in p["committed_keys"]}==keys
                              for p in P.rebase_chain(report)),"NARROW_HISTORY_REPORT_CHANGED")
        refs,actual_day=M.day_rows(base,month)
        P.require(actual_day==day_sha,"NARROW_HISTORY_DAY_CHANGED")
        for p,n in T.PERIOD_COUNTS.items():
            file=patch_dir/month/(p+".parquet")
            P.require(sha(file)==m["patches"][p]["sha256"],"NARROW_HISTORY_PATCH_SHA:"+p)
            actual=M.minute_groups(folder/(p+".parquet"),keys)
            expected=pq.read_table(file).to_pylist()
            fields=("open","high","low","close","volume","amount")
            signature=lambda rows:sorted((M.key(r),r["ts"],*(r[f] for f in fields)) for r in rows)
            P.require(set(actual)==keys and all(len(v)==n for v in actual.values())
                      and signature([r for v in actual.values() for r in v])==signature(expected),
                      "NARROW_HISTORY_STAGED_VALUES:"+p)
            if p=="1min":
                for k,rows in actual.items():
                    rows.sort(key=lambda r:r["ts"])
                    P.require(M.grid_type(rows)=="NATIVE_241" and H.valid(refs.get(k,{}) or {}),"NARROW_HISTORY_GRID_DAY")
                    if residual:
                        U.verify_materialized_ohlc(rows,refs[k])
                        continue
                    try:U.verify_materialized_ohlc(rows,refs[k])
                    except ValueError as exc:
                        P.require(str(exc)=="Independent official DAY materialized OHLC discrepancy: open",
                                  "NARROW_HISTORY_NOT_OPEN_ONLY")
                    else:raise ValueError("NARROW_HISTORY_STRICT_NOW_PASSES")
                    U.verify_materialized_ohlc(rows,refs[k],first_traded_open=True)
        P.require(sha(M.month_path(base,"day",month))==day_sha,"NARROW_HISTORY_DAY_CHANGED")
    if month==T.DEC:
        import pyarrow.parquet as pq
        patch=P.load(patch_dir/"receipt.json")
        original=workspace/"daily"/(T.DEC_KEY[0]+".json")
        original_sha=sha(original)
        original_doc=P.load(original)
        P.require(original_sha==patch["original_daily_receipt_sha256"]
                  and original_doc.get("quarantined")=={T.DEC_KEY[1]:T.DEC_REASON}
                  and original_doc["sha256"]==patch["original_daily_candidate_sha256"]
                  and sha(original.with_suffix(".parquet"))==original_doc["sha256"],
                  "DECEMBER_ORIGINAL_RECEIPT_DRIFT")
        P.require(sha(work.parent.parent/"update_market.py")==patch["production_gate_sha256"],
                  "DECEMBER_PRODUCTION_GATE_CHANGED")
        for p,n in T.PERIOD_COUNTS.items():
            file=patch_dir/month/(p+".parquet")
            P.require(sha(file)==m["patches"][p]["sha256"],"DECEMBER_PATCH_SHA:"+p)
            actual=M.minute_groups(folder/(p+".parquet"),keys)
            expected=pq.read_table(file).to_pylist()
            fields=("open","high","low","close","volume","amount")
            signature=lambda rows:sorted((r["ts"],*(r[f] for f in fields)) for r in rows)
            P.require(set(actual)==keys and len(actual[T.DEC_KEY])==n
                      and signature(actual[T.DEC_KEY])==signature(expected),
                      "DECEMBER_STAGED_KEY_VALUES:"+p)
    if residual_nov:
        verify_residual_november_other_month(base,work,folder,S,D,M)
        staged=S._json(folder/"minute_ledger.json")["periods"]["1min"][month]
        P.require(staged.get("minute_grid_contract")==S.PAID_241_CONTRACT
            and staged.get("sha256")==P.RESIDUAL_NOV_NEW_SHA
            and staged.get("rows")==27598838
            and "EXACT_GAP_APPEND:"+P.RESIDUAL_NOV_PATCH_SHA in staged.get("sources",[]),
            "RESIDUAL_NOVEMBER_STAGED_CONTRACT")
    if month==T.OCT:
        staged=S._json(folder/"minute_ledger.json")["periods"]["1min"][month]
        P.require(S.accepted_historical_contract(month,staged)
                  and staged["sha256"]==doc["entries"]["1min"]["new"],"OCTOBER_STAGED_CONTRACT")
        if narrow or residual:
            legacy=set(S.OCT_LEGACY_EXCEPTIONS)
            before=M.minute_groups(folder/"backups"/"1min.parquet",legacy)
            after=M.minute_groups(folder/"1min.parquet",legacy)
            P.require(set(before)==set(after)==legacy
                      and all(len(before[k])==len(after[k])==240
                              and sorted(before[k],key=lambda r:r["ts"])==sorted(after[k],key=lambda r:r["ts"])
                              for k in legacy),"NARROW_OCTOBER_LEGACY_CHANGED")
        # A detached worktree is not the scheduled runner. Require the exact
        # production module bytes before any October swap.
        production=work.parent.parent/"market_month_storage.py"
        P.require(sha(production)==sha(Path(S.__file__)),"OCTOBER_PRODUCTION_GUARD_NOT_DEPLOYED")
    if not apply:
        result={"status":"EXACT_APPEND_PREFLIGHT_PASS","states":states,"stockdays":stockdays,
                "formal_market_files_written":False}
        print("EXACT_APPEND_APPLY_RESULT="+json.dumps(result,sort_keys=True),flush=True)
        return result
    # Do not begin a fresh historical swap during the daily priority window.
    # A partially swapped exact journal remains resumable with the task disabled.
    if (narrow or residual) and all(v=="OLD" for v in states.values()):
        from recheck_exact_open_conflicts import daily_priority_window
        P.require(not daily_priority_window(),"DAILY_UPDATE_PRIORITY_WINDOW")
    swap(targets,folder,doc["entries"],guard,lambda x:print(x,flush=True))
    P.require(sha(M.month_path(base,"day",month))==day_sha,"INDEPENDENT_DAY_CHANGED")
    ledger=S.state_for(root,workspace=workspace)
    derived=D._ledger(root,workspace)
    entry=ledger["periods"]["1min"][month]
    P.require(entry["sha256"]==doc["entries"]["1min"]["new"]
              and entry["rows"]==doc["counts"]["1min"]["total_rows"]
              and "EXACT_GAP_APPEND:"+patch_sha in entry["sources"],"FINAL_MINUTE_LEDGER")
    P.require(S.accepted_historical_contract(month,entry),"FINAL_HISTORICAL_CONTRACT")
    for p in D.PERIODS:
        e=derived["months"][p][month]
        P.require(e["sha256"]==doc["entries"][p]["new"] and e["source_month_sha256"]==entry["sha256"],"FINAL_DERIVED_LEDGER:"+p)
    if residual_nov:
        verify_residual_november_other_month(base,work,folder,S,D,M)
    result={"format":T.FORMAT,"status":"EXACT_FIVE_PERIOD_APPEND_COMMITTED",
            "journal_sha256":journal_sha,"stockdays":stockdays,
            "added_rows":{p:c["added"] for p,c in doc["counts"].items()},
            "formal_market_files_written":True,"day_unchanged":True,"scheduler_remains_disabled":True,
            "qmt_download_calls":0}
    if month==T.DEC:
        P.require(sha(original)==original_sha,"DECEMBER_ORIGINAL_RECEIPT_CHANGED")
        for p,n in T.PERIOD_COUNTS.items():
            actual=M.minute_groups(targets[p],keys)
            P.require(set(actual)==keys and len(actual[T.DEC_KEY])==n,"DECEMBER_FINAL_KEYS:"+p)
        result.update(repaired_keys=[list(T.DEC_KEY)],original_daily_receipt_unchanged=True,
                      original_daily_receipt_sha256=original_sha,repair_kind="CONFIRMED_ZERO_TURNOVER_OPEN_CLOSE")
    if narrow or residual:
        result.update(repair_kind=T.RESIDUAL_OCT_KIND if residual else T.NARROW_HISTORY_KIND,
                      repaired_keys=[list(k) for k in sorted(keys)])
    S._save(folder/"complete.json",result)
    print("EXACT_APPEND_APPLY_RESULT="+json.dumps(result,sort_keys=True),flush=True)
    return result

def verify_residual_november_other_month(base,work,folder,S,D,M):
    """The deployed October guard and every non-November ledger entry stay intact."""
    P.require(sha(work.parent.parent/"market_month_storage.py")==sha(Path(S.__file__))
        == "4dffc4a2e8df70460836332bfb636b0fa0ef67a7da0f7e2b1b264fdb0e83904c",
        "RESIDUAL_NOVEMBER_PRODUCTION_STORAGE_GUARD")
    workspace=work.parent/"market_update"
    old=S._json(folder/"backups"/"minute_ledger.json")
    new=S._json(folder/"minute_ledger.json")
    # Compare whole ledger after removing only the November 1min record.
    for ledger in (old,new):
        ledger["periods"]["1min"].pop(T.MONTH)
    P.require(old==new,"RESIDUAL_NOVEMBER_UNRELATED_MINUTE_LEDGER")
    oct_entry=old["periods"]["1min"][T.OCT]
    P.require(S.accepted_historical_contract(T.OCT,oct_entry)
        and oct_entry["sha256"]==P.RESIDUAL_OCT_NEW_SHA
        and sha(M.month_path(base,"1min",T.OCT))==P.RESIDUAL_OCT_NEW_SHA
        and sha(M.month_path(base,"day",T.OCT))==T.OCT_DAY_SHA,
        "RESIDUAL_NOVEMBER_OCTOBER_SOURCE")
    old=S._json(folder/"backups"/"derived_ledger.json")
    new=S._json(folder/"derived_ledger.json")
    for ledger in (old,new):
        for p in D.PERIODS:ledger["months"][p].pop(T.MONTH)
    P.require(old==new,"RESIDUAL_NOVEMBER_UNRELATED_DERIVED_LEDGER")
    for p in D.PERIODS:
        e=old["months"][p][T.OCT]
        P.require(e["source_month_sha256"]==P.RESIDUAL_OCT_NEW_SHA
            and sha(M.month_path(base,p,T.OCT))==e["sha256"],
            "RESIDUAL_NOVEMBER_OCTOBER_DERIVED:"+p)

def check_residual_november_unapplied(root,work,folder,patch_dir,journal_sha):
    """Recovery-only: prove all old targets and production contract before re-enabling."""
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import finish_paid241_cutover as F
    import backtest_targeted_market_contract as M
    base=L.storage_root(root);workspace=work.parent/"market_update"
    doc,m,keys,journal_sha,patch_sha,day_sha,stockdays=binding(work,folder,patch_dir,journal_sha)
    P.require(doc["month"]==T.MONTH and journal_sha==P.RESIDUAL_NOV_JOURNAL_SHA
        and doc["root"]==str(base.resolve()),"RECOVERY_NOVEMBER_SCOPE")
    task_disabled()
    P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    targets={p:M.month_path(base,p,T.MONTH) for p in T.PERIOD_COUNTS}
    for p in D.PERIODS:targets["tx_"+p]=F.txpath(workspace,p,T.MONTH)
    targets.update(minute_ledger=workspace/"commits.json",derived_ledger=workspace/"four_cycle_commits.json")
    P.require(set(targets)==set(doc["entries"]),"RECOVERY_TARGET_SCOPE")
    P.require(all(sha(v)==doc["entries"][k]["old"] for k,v in targets.items()),
        "RECOVERY_TRANSACTION_NOT_ENTIRELY_UNAPPLIED")
    P.require(sha(work/"minute-exact-review.json")==T.RESIDUAL_NOV_REPORT_SHA
        and sha(M.month_path(base,"day",T.MONTH))==day_sha,"RECOVERY_SOURCE_CHANGED")
    verify_narrow_gate(work.parent.parent/"update_market.py",Path(__file__).with_name("update_market.py"),T.NARROW_GATE_SHA)
    verify_residual_november_other_month(base,work,folder,S,D,M)
    state=S.state_for(root,workspace=workspace)
    entry=state["periods"]["1min"][T.MONTH]
    P.require(entry.get("minute_grid_contract")==S.PAID_241_CONTRACT
        and entry["sha256"]==P.NARROW_NOV_NEW_SHA and entry["rows"]==27595705,
        "RECOVERY_OLD_MINUTE_CONTRACT")
    derived=D._ledger(root,workspace)
    for p in D.PERIODS:
        e=derived["months"][p][T.MONTH]
        P.require(e["sha256"]==doc["entries"][p]["old"] and e["source_month_sha256"]==entry["sha256"],
            "RECOVERY_OLD_DERIVED:"+p)
    P.require(all(sha(v)==doc["entries"][k]["old"] for k,v in targets.items()),
        "RECOVERY_TARGET_CHANGED")
    print("NOVEMBER_SAFE_TO_RESUME="+json.dumps(dict(
        status="ALL_TARGETS_OLD_AND_PRODUCTION_GUARD_ACCEPTS_OLD_CONTRACT",
        journal_sha256=journal_sha,targets_verified=len(targets),formal_market_files_written=False),
        sort_keys=True),flush=True)

def check_october_unapplied(root,work,folder,patch_dir,journal_sha):
    """Recovery-only proof that daily updates may safely resume on old data.

    Refuse partially committed transactions or changed shared ledgers.
    Never enable the task here: caller must act on the successful receipt.
    """
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import finish_paid241_cutover as F
    import backtest_targeted_market_contract as M
    base=L.storage_root(root);workspace=work.parent/"market_update"
    doc,m,keys,journal_sha,patch_sha,day_sha,stockdays=binding(work,folder,patch_dir,journal_sha)
    P.require(doc["month"]==T.OCT and journal_sha in (P.NARROW_OCT_JOURNAL_SHA,P.NARROW_OCT_REFRESH_JOURNAL_SHA,P.RESIDUAL_OCT_JOURNAL_SHA)
              and doc["root"]==str(base.resolve()),"RECOVERY_OCTOBER_SCOPE")
    task_disabled()
    P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    targets={p:M.month_path(base,p,T.OCT) for p in T.PERIOD_COUNTS}
    for p in D.PERIODS:targets["tx_"+p]=F.txpath(workspace,p,T.OCT)
    targets.update(minute_ledger=workspace/"commits.json",derived_ledger=workspace/"four_cycle_commits.json")
    P.require(set(targets)==set(doc["entries"]),"RECOVERY_TARGET_SCOPE")
    states={k:sha(v)==doc["entries"][k]["old"] for k,v in targets.items()}
    P.require(all(states.values()),"RECOVERY_TRANSACTION_NOT_ENTIRELY_UNAPPLIED")
    report_pin=T.RESIDUAL_OCT_REPORT_SHA if journal_sha==P.RESIDUAL_OCT_JOURNAL_SHA else P.NARROW_NOV_REBASED_REPORT_SHA
    P.require(sha(work/"minute-exact-review.json")==report_pin
              and sha(M.month_path(base,"day",T.OCT))==day_sha,"RECOVERY_SOURCE_CHANGED")
    prod=work.parent.parent/"market_month_storage.py"
    P.require(sha(prod)==sha(Path(S.__file__)),"RECOVERY_PRODUCTION_STORAGE_GUARD")
    verify_narrow_gate(work.parent.parent/"update_market.py",Path(__file__).with_name("update_market.py"),T.NARROW_GATE_SHA)
    state=S.state_for(root,workspace=workspace)
    entry=state["periods"]["1min"][T.OCT]
    P.require(S.accepted_historical_contract(T.OCT,entry)
              and entry["sha256"]==doc["entries"]["1min"]["old"],"RECOVERY_OLD_MINUTE_CONTRACT")
    derived=D._ledger(root,workspace)
    for p in D.PERIODS:
        e=derived["months"][p][T.OCT]
        P.require(e["sha256"]==doc["entries"][p]["old"]
                  and e["source_month_sha256"]==entry["sha256"],"RECOVERY_OLD_DERIVED:"+p)
    P.require(all(sha(v)==doc["entries"][k]["old"] for k,v in targets.items()),
              "RECOVERY_TARGET_CHANGED")
    print("OCTOBER_SAFE_TO_RESUME="+json.dumps(dict(
        status="ALL_TARGETS_OLD_AND_PRODUCTION_GUARD_ACCEPTS_OLD_CONTRACT",
        journal_sha256=journal_sha,targets_verified=len(targets),
        formal_market_files_written=False),sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","work","transaction-dir"):p.add_argument("--"+name,type=Path,required=True)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--apply",action="store_true")
    mode.add_argument("--check-unapplied",action="store_true")
    p.add_argument("--patch-dir",type=Path)
    p.add_argument("--journal-sha256")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():
        if a.check_unapplied:
            check=check_residual_november_unapplied if a.journal_sha256==P.RESIDUAL_NOV_JOURNAL_SHA else check_october_unapplied
            check(a.root,a.work,a.transaction_dir,a.patch_dir,a.journal_sha256)
        else:
            run(a.root,a.work,a.transaction_dir,apply=a.apply,patch_dir=a.patch_dir,journal_sha=a.journal_sha256)

if __name__=="__main__":main()
