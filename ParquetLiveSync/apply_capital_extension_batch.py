#!/usr/bin/env python3
"""Apply exactly the sealed ten-stock Capital batch, with resumable preimages.

Default read-only preflight. Only the ten pinned candidates, their active
pointers, scoped guard activation and ten pending keys can change. No QMT.
"""
from __future__ import annotations
import argparse,json,sys,subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path

import apply_capital_extension_transaction as A
import financial_conflict_evidence_pilot as F
import financial_conflict_offline_preview as O
import stage_capital_extension_transaction as S
import screen_capital_extensions_grouped as Q
from recheck_exact_open_conflicts import daily_priority_window

JOURNAL_SHA="d3c1de71619427ae165b2f29fff891c2bbda65bf7c18fcfb223c47b02e72c666"
POST_SEMANTIC_SHA="2b5d663f92b0cbdb34a98d75f56d774fe47db3d16654c458a36d0cee9baee13d"
PRIOR="2440e6fbf1156a836197694df0abd2cf0b9bd030"
IMPORTER="qmt_extra_financial_cache_import.py"
GUARD="capital_extension_batch_guard.py"
require=F.require

def encode(doc):
    return json.dumps(doc,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode("utf-8")

def journal_scope(d):
    import capital_extension_batch_guard as G
    require(d.get("format")=="capital_extension_batch_stage_v1"
        and d.get("status")=="PREPARED_PRIVATE_NOT_APPLIED"
        and d.get("ledger_sha256")==G.LEDGER_SHA
        and d.get("post_ledger_semantic_sha256")==POST_SEMANTIC_SHA
        and d.get("pending_before")==406 and d.get("pending_after_proposed")==396
        and d.get("stocks")==10 and d.get("rows")==922 and d.get("added_keys")==13
        and d.get("allowed_missing_variants")==32 and set(d["plans"])==set(G.PINS)
        and all(d.get(k) is False for k in ("formal_files_written","policy_installed",
            "pending_modified","admission_authorized","consumer_integration_verified")),
        "BATCH_APPLY_JOURNAL_SCOPE")
    require(sum(p["historical_files"] for p in d["plans"].values())==180
        and sum(p["allowed_missing_variants"] for p in d["plans"].values())==32,
        "BATCH_APPLY_JOURNAL_TOTALS")

def ledger_post(before,extra):
    import capital_extension_batch_guard as G
    require(A.sha_bytes(before)==G.LEDGER_SHA,"BATCH_APPLY_LEDGER_PREIMAGE")
    state=json.loads(before.decode("utf-8-sig"))
    require(state["root"]==str(extra.resolve()) and len(state["pending"])==406,
        "BATCH_APPLY_LEDGER_SCOPE")
    Q.select(state)
    for code in G.PINS:
        entry=state["pending"][code]
        require(entry["reason"]=="SOURCE_HISTORY_CONFLICT" and "table=Capital" in entry["detail"],
            "BATCH_APPLY_PENDING_SCOPE")
        state["pending"].pop(code)
    require(len(state["pending"])==396 and O.digest(state)==POST_SEMANTIC_SHA,
        "BATCH_APPLY_POSTIMAGE")
    return encode(state)

def preimage_check(E,extra,code,doc,target,pin):
    inv=O.old_inventory(E,extra,code,E.FIN_TABLES)
    new={str(target.relative_to(extra)),str(pin.relative_to(extra))}
    require({k:v for k,v in inv.items() if k not in new}==doc["old_inventory"],
        "BATCH_APPLY_HISTORY_DRIFT:"+code)

def tracked(checkout,ref,name):
    return subprocess.check_output(["git","-C",str(checkout.parent),"show",
        ref+":ParquetLiveSync/"+name])

def code_preflight(module,checkout,backup):
    importer=module/IMPORTER;guard=module/GUARD;first=module/"capital_extension_daily_guard.py"
    for p in (importer,guard,first,backup):
        require(not p.is_symlink(),"BATCH_APPLY_MODULE_LINK")
    require(A.normalized(first.read_bytes())==A.normalized(tracked(checkout,PRIOR,first.name)),
        "BATCH_APPLY_FIRST_GUARD_DRIFT")
    prior=tracked(checkout,PRIOR,IMPORTER)
    new=(checkout/IMPORTER).read_bytes();g=(checkout/GUARD).read_bytes()
    head=subprocess.check_output(["git","-C",str(checkout.parent),"rev-parse","HEAD"]).decode().strip()
    require(A.normalized(new)==A.normalized(tracked(checkout,head,IMPORTER))
        and A.normalized(g)==A.normalized(tracked(checkout,head,GUARD)),
        "BATCH_APPLY_CHECKOUT_DRIFT")
    live=importer.read_bytes()
    if backup.exists():
        old=backup.read_bytes()
        require(A.normalized(old)==A.normalized(prior),"BATCH_APPLY_IMPORTER_BACKUP")
        require(live in (old,new),"BATCH_APPLY_IMPORTER_DRIFT")
    else:
        old=live
        require(A.normalized(old)==A.normalized(prior),"BATCH_APPLY_IMPORTER_PREIMAGE")
    require(not guard.exists() or guard.read_bytes()==g,"BATCH_APPLY_GUARD_DRIFT")
    return old,new,g

def run(root,module,apply,journal_sha):
    if daily_priority_window():return 75
    require(journal_sha==JOURNAL_SHA,"BATCH_APPLY_OWNER_JOURNAL")
    module=module.resolve();checkout=Path(__file__).resolve().parent
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    # Load detached guard only AFTER canonical production E/I imports.
    G=A.import_path("capital_extension_batch_guard",checkout/GUARD)
    sys.modules["capital_extension_batch_guard"]=G
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(E.__file__).resolve()==module/"qmt_extra_data.py"
        and Path(I.__file__).resolve()==module/IMPORTER
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,
        "BATCH_APPLY_PRODUCTION_SCOPE")
    out=workspace/G.STAGE;journal=out/"journal.json"
    ledger=workspace/"financial-cache-progress.json"
    backup=out/"ledger.before.json";after=out/"ledger.after.json"
    deploy=out/"importer.before.py";receipt=out/"apply-receipt.json"
    for p in (out,journal,ledger,backup,after,deploy,receipt):E._path_check(p)
    with E.LIVE.exclusive_writer():
        require(F.sha(journal)==JOURNAL_SHA,"BATCH_APPLY_JOURNAL_PIN")
        doc=A.load(journal);journal_scope(doc)
        live=ledger.read_bytes()
        before=backup.read_bytes() if backup.exists() else live
        post=ledger_post(before,extra)
        if after.exists():require(after.read_bytes()==post,"BATCH_APPLY_POST_BACKUP")
        require(live==before or (backup.exists() and after.exists() and live==post),
            "BATCH_APPLY_LEDGER_DRIFT")
        old_imp,new_imp,guard_bytes=code_preflight(module,checkout,deploy)
        state=json.loads(before.decode("utf-8-sig"))
        groups=Q.select(state);sources={}
        for number,codes in enumerate(groups,1):
            folder=workspace/G.SCREEN/("group-%02d"%number)
            capture=folder/"receipt.json";intent=folder/"intent.json";source=folder/"source.json"
            for p in (capture,intent,source):E._path_check(p)
            binding=dict(format=Q.FORMAT,ledger_sha256=G.LEDGER_SHA,symbols=codes,
                qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
            cap=A.load(capture)
            require(all(cap.get(k)==v for k,v in binding.items()) and cap["status"]=="CAPTURED"
                and A.load(intent)==binding and F.sha(source)==cap["source_sha256"],
                "BATCH_APPLY_CAPTURE")
            present,missing=Q.validate_source(source,codes,E.FIN_TABLES)
            require(not missing,"BATCH_APPLY_SOURCE_MISSING")
            sources[number]=(present,cap["source_sha256"],F.sha(capture))
        plans={}
        for code,p in sorted(doc["plans"].items()):
            group,rec_sha,cand_sha,n,added=G.PINS[code]
            folder,d=G.read_receipt(workspace,code)
            present,source_sha,capture_sha=sources[group];fresh=present[code]
            require(p["receipt_sha256"]==rec_sha and p["candidate_sha256"]==cand_sha
                and p["rows"]==n and p["added_keys"]==added
                and p["source_sha256"]==d["source_sha256"]==source_sha
                and p["capture_receipt_sha256"]==d["capture_receipt_sha256"]==capture_sha
                and p["old_inventory_sha256"]==d["old_inventory_sha256"]
                and p["historical_files"]==d["historical_files"]
                and p["policy_sha256"]==d["policy_sha256"]
                and p["candidate_filename"]==d["candidate_filename"],
                "BATCH_APPLY_PLAN_BINDING")
            candidate=folder/d["candidate_filename"]
            target=extra/"financial"/"Capital"/code/"snapshots"/candidate.name
            pin=E._financial_active_path(extra,code,"Capital",G.ASOF)
            marker=G.activation_path(workspace,code)
            for path in (candidate,target,pin,marker):E._path_check(path)
            require(str(target)==p["proposed_snapshot"] and str(pin)==p["proposed_pin"],
                "BATCH_APPLY_TARGET")
            preimage_check(E,extra,code,d,target,pin)
            if target.exists():require(F.sha(target)==cand_sha,"BATCH_APPLY_TARGET_DRIFT")
            if pin.exists():require(target.exists() and E._financial_snapshot_file(extra,code,"Capital",G.ASOF)==target,
                "BATCH_APPLY_PIN_DRIFT")
            if marker.exists():require(pin.exists() and A.load(marker)==G.marker(extra,code,d),
                "BATCH_APPLY_MARKER_DRIFT")
            old,versions=G.old_history(extra,code,d,I._rows)
            require(versions==p["old_versions"] and S.prepare_allowance(old,fresh["Capital"],I._rows,G.ASOF)==d["policy"],
                "BATCH_APPLY_POLICY_RECOMPUTE")
            for table in E.FIN_TABLES:
                if table=="Capital":continue
                day,saved=I._prior_rows(extra,code,table)
                require((day is None or day<=G.ASOF) and (saved or Counter())==I._rows(fresh[table]),
                    "BATCH_APPLY_OTHER_TABLE_DRIFT")
            current=I._rows(fresh["Capital"])
            replay=G.exact_replay(d["policy"],old,old|current,fresh["Capital"],I._rows,G.ASOF,n,added)
            require(replay["m_quarter_differences"]==p["allowed_missing_variants"],"BATCH_APPLY_VARIANT_COUNT")
            arrow=E.snapshot_table(G.ASOF,code,"Capital",fresh["Capital"])
            require(F.sha(candidate)==cand_sha and arrow.num_rows==n
                and E._read_closed_parquet(candidate).equals(arrow,check_metadata=False)
                and E._snapshot_path(extra,"financial/Capital/"+code,G.ASOF,arrow)==target,
                "BATCH_APPLY_CANDIDATE")
            plans[code]=(d,fresh,candidate,target,pin,marker)
        _,first=O.read_evidence(workspace/"financial-conflict-pilot-20261215",O.TARGET,E.FIN_TABLES)
        report,staged=I._plan_symbol(extra,O.TARGET,G.ASOF,first,
            capital_approved_symbol=O.TARGET,capital_extension_workspace=workspace)
        require(not staged and report["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
            "BATCH_APPLY_FIRST_REPLAY")
        partial=sum(target.exists() for _,_,_,target,_,_ in plans.values())
        def verify_installed():
            require((module/IMPORTER).read_bytes()==new_imp and (module/GUARD).read_bytes()==guard_bytes,
                "BATCH_APPLY_INSTALLED_CODE")
            # Load exactly the installed guard, not the detached copy cached
            # by this driver. The importer imports by ordinary module name.
            installed=A.import_path("capital_extension_batch_guard",module/GUARD)
            sys.modules["capital_extension_batch_guard"]=installed
            imp=A.import_path("_batch_installed_importer",module/IMPORTER)
            for code,(d,fresh,candidate,target,pin,marker) in plans.items():
                require(F.sha(target)==G.PINS[code][2] and pin.exists()
                    and E._financial_snapshot_file(extra,code,"Capital",G.ASOF)==target
                    and marker.exists() and A.load(marker)==G.marker(extra,code,d),
                    "BATCH_APPLY_READBACK")
                plan,staged=imp._plan_symbol(extra,code,G.ASOF,fresh,
                    capital_approved_symbol=code,capital_extension_workspace=workspace)
                require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
                    "BATCH_APPLY_DAILY_REPLAY:"+code)
                preimage_check(E,extra,code,d,target,pin)
            plan,staged=imp._plan_symbol(extra,O.TARGET,G.ASOF,first,
                capital_approved_symbol=O.TARGET,capital_extension_workspace=workspace)
            require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
                "BATCH_APPLY_FIRST_REPLAY_AFTER")
        if live==post:verify_installed()
        result=dict(status="CAPITAL_BATCH_COMMITTED",journal_sha256=JOURNAL_SHA,
            stocks=10,rows=922,added_keys=13,allowed_missing_variants=32,
            historical_files_preserved=180,pending_before=406,pending_after=396,
            ledger_before_sha256=G.LEDGER_SHA,ledger_after_sha256=A.sha_bytes(post),
            formal_files_written=True,policy_installed=True,daily_plan_replay="11/11 PASS",
            qmt_cache_reads=0,qmt_download_calls=0,old_files_overwritten=False,
            consumer_integration_verified=False,provider_publication_semantics_certified=False,
            earliest_consumer_date="2026-12-16")
        if receipt.exists():
            require(live==post and A.load(receipt)==result,"BATCH_APPLY_RECEIPT_DRIFT")
            print("CAPITAL_BATCH_APPLY="+json.dumps(result,sort_keys=True),flush=True);return 0
        if not apply:
            print("CAPITAL_BATCH_PREFLIGHT="+json.dumps(dict(status="PASS",stocks=10,
                journal_sha256=JOURNAL_SHA,ledger_sha256=A.sha_bytes(live),existing_targets=partial,
                formal_files_written=False),sort_keys=True),flush=True);return 0
        A.check_tasks(module)
        require(not daily_priority_window() and datetime.now(E.L.UTC8).date().isoformat()==G.ASOF,
            "BATCH_APPLY_DATE_OR_WINDOW")
        for path,body in ((backup,before),(after,post),(deploy,old_imp)):
            A.atomic_new(path,body)
        A.atomic_new(module/GUARD,guard_bytes)
        A.replace_exact(module/IMPORTER,old_imp,new_imp)
        for code,(d,fresh,candidate,target,pin,marker) in plans.items():
            A.atomic_new(target,candidate.read_bytes())
            require(F.sha(target)==G.PINS[code][2],"BATCH_APPLY_COPY_SHA")
            if not pin.exists():E._pin_financial_snapshot(extra,code,"Capital",G.ASOF,target)
            require(E._financial_snapshot_file(extra,code,"Capital",G.ASOF)==target,
                "BATCH_APPLY_PIN_READBACK")
            A.atomic_new(marker,encode(G.marker(extra,code,d)))
            print("CAPITAL_BATCH_STOCK_INSTALLED="+code,flush=True)
        verify_installed()
        require(F.sha(journal)==JOURNAL_SHA,"BATCH_APPLY_FINAL_JOURNAL")
        A.replace_exact(ledger,before,post)
        require(ledger.read_bytes()==post and len(A.load(ledger)["pending"])==396,"BATCH_APPLY_LEDGER_READBACK")
        A.atomic_new(receipt,encode(result))
        print("CAPITAL_BATCH_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--journal-sha256",required=True);p.add_argument("--apply",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.apply,a.journal_sha256)
if __name__=="__main__":sys.exit(main())
