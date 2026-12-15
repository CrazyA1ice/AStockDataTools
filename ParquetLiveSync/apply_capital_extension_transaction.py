#!/usr/bin/env python3
"""Exact offline 002188 raw observation commit and scoped daily compatibility.

Default preflight only. Apply requires explicit journal SHA and idle/disabled
scheduled writers, verifies existing production importer against the prior
checkout, preserves all original bytes and can resume the exact transaction.
No SDK/cache read, download, broad financial policy or historical overwrite.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,subprocess,sys
from pathlib import Path
from datetime import datetime

import stage_capital_extension_transaction as S
import financial_conflict_offline_preview as O
import financial_conflict_evidence_pilot as F
from recheck_exact_open_conflicts import daily_priority_window

require=F.require
FILES=("capital_extension_daily_guard.py","qmt_extra_financial_cache_import.py")
PRIOR="f61496742550db420900dd013e1fac2a2958e6d0"

def sha_bytes(b):return hashlib.sha256(b).hexdigest()
def normalized(b):return b.replace(b"\r\n",b"\n")
def load(path):return json.loads(path.read_text(encoding="utf-8-sig"))

def create_bytes(path,body):
    require(not path.exists() and not path.is_symlink(),"CAPITAL_CREATE_EXISTS")
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:
        f.write(body);f.flush();os.fsync(f.fileno())

def atomic_new(path,body):
    """No replacement of a pre-existing target except an identical result."""
    if path.exists():
        require(path.is_file() and not path.is_symlink() and path.read_bytes()==body,
            "CAPITAL_TARGET_CONTENT_CHANGED")
        return
    require(not path.is_symlink(),"CAPITAL_TARGET_LINK")
    part=path.with_name(path.name+".capital-extension-part")
    if part.exists():
        require(part.is_file() and not part.is_symlink() and part.read_bytes()==body,
            "CAPITAL_PARTIAL_ARTIFACT")
    else:create_bytes(part,body)
    require(not path.exists(),"CAPITAL_TARGET_APPEARED")
    os.replace(part,path)

def replace_exact(path,old,new):
    if path.read_bytes()==new:return
    require(path.read_bytes()==old,"CAPITAL_REPLACE_PREIMAGE")
    part=path.with_name(path.name+".capital-extension-part")
    if part.exists():require(part.is_file() and not part.is_symlink() and part.read_bytes()==new,"CAPITAL_REPLACE_PART")
    else:create_bytes(part,new)
    require(path.read_bytes()==old,"CAPITAL_REPLACE_RACE")
    os.replace(part,path)

def check_tasks(module):
    # The regular combined updater and optional standalone finance job.
    # Also reject any other active scheduled action pointing at this project.
    script=r'''$ErrorActionPreference='Stop'; $r=$args[0]; $t=@(Get-ScheduledTask | Where-Object { $_.TaskName -in @('AStockDataTools-ParquetLiveSync','AStockDataTools-QMT-Financial-Daily') -or @($_.Actions | Where-Object { ([string]$_.Arguments).IndexOf($r,[StringComparison]::OrdinalIgnoreCase) -ge 0 }).Count -gt 0 }); if(@($t | Where-Object {$_.State -eq 'Running'}).Count -gt 0){exit 2}; if(@($t | Where-Object {$_.TaskName -in @('AStockDataTools-ParquetLiveSync','AStockDataTools-QMT-Financial-Daily') -and $_.State -ne 'Disabled'}).Count -gt 0){exit 3}; exit 0'''
    # Use -Command with embedded quoted path to avoid Windows PowerShell
    # consuming the first argument as another command.
    quoted="'"+str(module.parent).replace("'","''")+"'"
    script=script.replace("$args[0]",quoted)
    require(subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",script],
        check=False).returncode==0,"CAPITAL_SCHEDULED_WRITER_NOT_DISABLED_OR_RUNNING")

def import_path(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    return m

def module_bytes(module,checkout,stage):
    guard=module/FILES[0];imp=module/FILES[1]
    old_checkout=stage.parent.parent/"capital-extension-stage-f614967"/"ParquetLiveSync"/FILES[1]
    # Read exact tracked predecessor directly; do not trust a mutable checkout.
    prior=subprocess.check_output(["git","-C",str(checkout.parent),"show",PRIOR+":ParquetLiveSync/"+FILES[1]])
    proposed={n:(checkout/n).read_bytes() for n in FILES}
    for p in (guard,imp):require(not p.is_symlink(),"CAPITAL_MODULE_LINK")
    require(imp.is_file(),"CAPITAL_IMPORTER_MISSING")
    old=imp.read_bytes()
    require(normalized(old)==normalized(prior) or old==proposed[FILES[1]],
        "CAPITAL_PRODUCTION_IMPORTER_DIVERGED")
    require(not guard.exists() or guard.read_bytes()==proposed[FILES[0]],"CAPITAL_GUARD_DIVERGED")
    return old,proposed

def inventory_check(E,extra,old,target,pin):
    current=O.old_inventory(E,extra,O.TARGET,E.FIN_TABLES)
    new={str(target.relative_to(extra)),str(pin.relative_to(extra))}
    require({k:v for k,v in current.items() if k not in new}==old,
        "CAPITAL_OLD_INVENTORY_CHANGED")
    return current

def run(root,module,apply,journal_sha):
    if daily_priority_window():return 75
    module=module.resolve();checkout=Path(__file__).resolve().parent
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    G=import_path("_capital_extension_guard_preview",checkout/FILES[0])
    extra=E._storage(root);workspace=module/"work"/"qmt_extra"
    require(Path(E.__file__).resolve()==module/"qmt_extra_data.py" and E.WORK.resolve()==workspace
        and E.LIVE.WORK.resolve()==workspace.parent,"CAPITAL_CANONICAL_SCOPE")
    stage=workspace/"capital-extension-stage-20261215"
    ledger=workspace/"financial-cache-progress.json";journal=stage/"journal.json"
    candidate=workspace/"financial-conflict-offline-preview-20261215"/S.CANDIDATE
    marker=G.activation_path(workspace);receipt=stage/"apply-receipt.json"
    for p in (stage,ledger,journal,candidate,marker,receipt):E._path_check(p)
    require(journal_sha==G.JOURNAL_SHA,"CAPITAL_OWNER_JOURNAL")
    with E.LIVE.exclusive_writer():
        if daily_priority_window():return 75
        d=G.read_journal(workspace)
        require(F.sha(candidate)==G.CANDIDATE_SHA and F.sha(workspace/"financial-conflict-offline-preview-20261215"/"receipt.json")==S.PREVIEW_SHA,
            "CAPITAL_PREVIEW_CHANGED")
        rec,fresh=O.read_evidence(workspace/"financial-conflict-pilot-20261215",O.TARGET,E.FIN_TABLES)
        require(rec["source_sha256"]==S.SOURCE_SHA,"CAPITAL_SOURCE_PIN")
        arrow=E.snapshot_table(O.ASOF,O.TARGET,"Capital",fresh["Capital"])
        require(E._read_closed_parquet(candidate).equals(arrow,check_metadata=False)
            and arrow.num_rows==109,"CAPITAL_CANDIDATE_DATA")
        target=extra/"financial"/"Capital"/O.TARGET/"snapshots"/S.CANDIDATE
        pin=E._financial_active_path(extra,O.TARGET,"Capital",O.ASOF)
        for p in (target,pin):E._path_check(p)
        require(d["proposed_snapshot"]==str(target) and d["proposed_active_pin"]==str(pin),"CAPITAL_TARGET_BINDING")
        inventory_check(E,extra,d["old_inventory"],target,pin)
        if target.exists():require(F.sha(target)==S.CANDIDATE_SHA,"CAPITAL_TARGET_CHANGED")
        if pin.exists():require(target.exists() and E._financial_snapshot_file(extra,O.TARGET,"Capital",O.ASOF)==target,
            "CAPITAL_PIN_CHANGED")
        if marker.exists():require(pin.exists() and load(marker)==G.marker(extra),"CAPITAL_MARKER_CHANGED")
        # Preserve exact previous daily state and prepare a one-key removal.
        backup=stage/"ledger.before.json";after=stage/"ledger.after.json";deploy=stage/"importer.before.py"
        for p in (backup,after,deploy):E._path_check(p)
        live=ledger.read_bytes()
        if backup.exists():require(F.sha(backup)==F.LEDGER_SHA,"CAPITAL_BACKUP_SHA");before=backup.read_bytes()
        else:
            require(sha_bytes(live)==F.LEDGER_SHA,"CAPITAL_LEDGER_PIN");before=live
        state=json.loads(before.decode("utf-8-sig"))
        require(state.get("root")==str(extra.resolve()) and len(state["pending"])==407
            and state["pending"][O.TARGET]["reason"]=="SOURCE_HISTORY_CONFLICT"
            and "table=Capital" in state["pending"][O.TARGET]["detail"],"CAPITAL_PENDING_SCOPE")
        next_state=json.loads(before.decode("utf-8-sig"));next_state["pending"].pop(O.TARGET)
        # Exact deterministic private postimage; no other ledger keys change.
        after_body=json.dumps(next_state,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("utf-8")
        if after.exists():require(after.read_bytes()==after_body,"CAPITAL_LEDGER_POSTIMAGE")
        require(live==before or (backup.exists() and after.exists() and live==after_body and marker.exists()),
            "CAPITAL_LEDGER_DRIFT")
        # Reproduce old union from the pinned two versions, not a newly
        # installed candidate. Every other table must remain EXACT.
        old=I._rows([])
        for v in d["versions"]:
            if v["kind"]!="HISTORICAL":continue
            path=extra/"financial"/"Capital"/O.TARGET/"snapshots"/v["filename"]
            require(E.L.hash_file(path)==v["sha256"],"CAPITAL_HISTORY_PIN")
            tab=E._verify_financial_snapshot_file(extra,O.TARGET,"Capital",v["asof"],path)
            old|=I._rows([json.loads(s) for s in tab.column("payload_json").to_pylist()])
        require(S.prepare_allowance(old,fresh["Capital"],I._rows,O.ASOF)==d["policy"],
            "CAPITAL_POLICY_RECOMPUTE")
        for table in E.FIN_TABLES:
            if table=="Capital":continue
            _,saved=I._prior_rows(extra,O.TARGET,table)
            require((saved or I._rows([]))==I._rows(fresh[table]),"CAPITAL_OTHER_TABLE_CHANGED")
        current=I._rows(fresh["Capital"])
        require(G.exact_replay(d["policy"],old,old|current,fresh["Capital"],I._rows,O.ASOF)["finite_extension_verified"],
            "CAPITAL_REPLAY")
        old_imp,proposed=module_bytes(module,checkout,stage)
        if deploy.exists():
            prior=subprocess.check_output(["git","-C",str(checkout.parent),"show",PRIOR+":ParquetLiveSync/"+FILES[1]])
            require(normalized(deploy.read_bytes())==normalized(prior),"CAPITAL_DEPLOY_BACKUP")
        if receipt.exists():
            existing=load(receipt)
            require(existing.get("journal_sha256")==G.JOURNAL_SHA and live==after_body
                and marker.exists() and pin.exists() and target.exists()
                and all((module/n).read_bytes()==proposed[n] for n in FILES),"CAPITAL_COMPLETE_DRIFT")
            print("CAPITAL_EXTENSION_APPLY="+json.dumps(existing,sort_keys=True),flush=True);return 0
        if not apply:
            print("CAPITAL_EXTENSION_PREFLIGHT="+json.dumps(dict(status="PASS",symbol=O.TARGET,
                journal_sha256=journal_sha,ledger_sha256=sha_bytes(live),
                formal_files_written=False,policy_installed=False,
                production_importer_compatible=True,already_partial=target.exists() or marker.exists()),sort_keys=True),flush=True)
            return 0
        check_tasks(module)
        require(not daily_priority_window() and datetime.now(E.L.UTC8).date().isoformat()==O.ASOF,
            "CAPITAL_APPLY_DATE_OR_WINDOW")
        # Backups and planned postimage precede the first production mutation.
        if not backup.exists():create_bytes(backup,before)
        if not after.exists():create_bytes(after,after_body)
        if not deploy.exists():
            require(old_imp!=proposed[FILES[1]],"CAPITAL_MISSING_DEPLOY_BACKUP")
            create_bytes(deploy,old_imp)
        atomic_new(module/FILES[0],proposed[FILES[0]])
        replace_exact(module/FILES[1],deploy.read_bytes(),proposed[FILES[1]])
        atomic_new(target,candidate.read_bytes())
        require(E.L.hash_file(target)==S.CANDIDATE_SHA,"CAPITAL_TARGET_SHA")
        if not pin.exists():E._pin_financial_snapshot(extra,O.TARGET,"Capital",O.ASOF,target)
        require(E._financial_snapshot_file(extra,O.TARGET,"Capital",O.ASOF)==target,"CAPITAL_PIN_READBACK")
        marker_body=json.dumps(G.marker(extra),sort_keys=True,ensure_ascii=True,separators=(",",":")).encode("utf-8")
        atomic_new(marker,marker_body)
        # Import the newly installed exact module, exercise the normal
        # nine-table planner (not the experimental staging function).
        Inew=import_path("_capital_extension_installed_importer",module/FILES[1])
        plan,staged=Inew._plan_symbol(extra,O.TARGET,O.ASOF,fresh,
            capital_approved_symbol=O.TARGET,capital_extension_workspace=workspace)
        require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
            "CAPITAL_DAILY_PLAN_REPLAY")
        inventory_check(E,extra,d["old_inventory"],target,pin)
        require(F.sha(journal)==G.JOURNAL_SHA and F.sha(candidate)==S.CANDIDATE_SHA,"CAPITAL_FINAL_EVIDENCE")
        replace_exact(ledger,before,after_body)
        require(load(ledger)==next_state and len(next_state["pending"])==406,"CAPITAL_LEDGER_READBACK")
        result=dict(status="CAPITAL_EXTENSION_COMMITTED",symbol=O.TARGET,journal_sha256=G.JOURNAL_SHA,
            candidate_sha256=S.CANDIDATE_SHA,ledger_before_sha256=F.LEDGER_SHA,
            ledger_after_sha256=F.sha(ledger),pending_before=407,pending_after=406,
            historical_files_preserved=20,formal_files_written=True,policy_installed=True,
            daily_plan_replay="PASS",qmt_cache_reads=0,qmt_download_calls=0,
            consumer_integration_verified=False,provider_publication_semantics_certified=False,
            earliest_consumer_date="2026-12-16",old_files_overwritten=False)
        atomic_new(receipt,json.dumps(result,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode("utf-8"))
        print("CAPITAL_EXTENSION_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--journal-sha256",required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.apply,a.journal_sha256)
if __name__=="__main__":sys.exit(main())
