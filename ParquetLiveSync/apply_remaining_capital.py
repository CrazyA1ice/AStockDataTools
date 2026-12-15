#!/usr/bin/env python3
"""Manifest-driven exact apply, no further QMT or separate private staging.
Full preflight before mutation; preserve all original files and ledger.
"""
from __future__ import annotations
import argparse,json,sys,subprocess
from pathlib import Path
from collections import Counter
from datetime import datetime,timedelta
import apply_capital_extension_transaction as A
import apply_capital_extension_batch as P
import apply_capital_mixed_tables as V
import screen_remaining_capital as R
import screen_capital_extensions_grouped as Q
import stage_capital_mixed_tables as M
import stage_capital_extension_transaction as S
import financial_conflict_offline_preview as O
import financial_conflict_evidence_pilot as F
from recheck_exact_open_conflicts import daily_priority_window

PRIOR="1f6bc1c45d5a56face3c2b0ff2e808ddf41a3c28"
SUMMARY_SHA="2ed97c8b89a40ee076aed3ed3138707fed8bbfd1c2c8d412e8b57751d1e0f196"
IMPORTER="qmt_extra_financial_cache_import.py"
GUARD="capital_remaining_manifest_guard.py"
require=F.require

def postimage(before,extra,codes):
    require(A.sha_bytes(before)==R.LEDGER_SHA,"REMAINING_APPLY_LEDGER_PIN")
    state=json.loads(before.decode("utf-8-sig"))
    require(state["root"]==str(extra.resolve()) and len(state["pending"])==382
        and len(set(codes))==85,"REMAINING_APPLY_LEDGER_SCOPE")
    for code in codes:
        entry=state["pending"][code]
        require(entry["reason"]=="SOURCE_HISTORY_CONFLICT"
            and F.D.capital_reason(entry)=="REPORT_KEYS_ADDED_OR_REMOVED","REMAINING_APPLY_PENDING_SCOPE")
        del state["pending"][code]
    require(len(state["pending"])==297,"REMAINING_APPLY_POST_COUNT")
    return P.encode(state)

def code_preflight(module,checkout,backup):
    for name in ("capital_extension_daily_guard.py","capital_extension_batch_guard.py","capital_mixed_table_guard.py"):
        p=module/name
        require(not p.is_symlink() and A.normalized(p.read_bytes())==
            A.normalized(P.tracked(checkout,PRIOR,name)),"REMAINING_APPLY_PRIOR_GUARD")
    ip=module/IMPORTER;gp=module/GUARD
    for p in (ip,gp,backup):require(not p.is_symlink(),"REMAINING_APPLY_CODE_LINK")
    old=backup.read_bytes() if backup.exists() else ip.read_bytes()
    prior=P.tracked(checkout,PRIOR,IMPORTER)
    new=(checkout/IMPORTER).read_bytes();guard=(checkout/GUARD).read_bytes()
    head=subprocess.check_output(["git","-C",str(checkout.parent),"rev-parse","HEAD"]).decode().strip()
    require(A.normalized(new)==A.normalized(P.tracked(checkout,head,IMPORTER))
        and A.normalized(guard)==A.normalized(P.tracked(checkout,head,GUARD))
        and A.normalized(old)==A.normalized(prior)
        and ip.read_bytes() in (old,new) and (not gp.exists() or gp.read_bytes()==guard),
        "REMAINING_APPLY_CODE_DRIFT")
    return old,new,guard

def original_union(E,I,extra,code,table,inventory):
    prefix=Path("financial")/table/code
    days=sorted({Path(name).name[:10] for name in inventory
        if Path(name).parts[:3]==prefix.parts and Path(name).parent.name=="snapshots"})
    saved=Counter()
    for day in days:
        path=E._financial_snapshot_file(extra,code,table,day)
        require(path is not None and str(path.relative_to(extra)) in inventory,
            "REMAINING_APPLY_HISTORY_SELECTION")
        saved|=I._rows(E._financial_snapshot_rows(extra,code,table,day))
    return days[-1] if days else None,saved

def run(root,module,apply,summary_sha):
    require(summary_sha==SUMMARY_SHA,"REMAINING_APPLY_OWNER_PIN")
    if daily_priority_window():return 75
    module=module.resolve();checkout=Path(__file__).resolve().parent
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    import capital_extension_batch_guard as B
    G=A.import_path("capital_remaining_manifest_guard",checkout/GUARD)
    sys.modules["capital_remaining_manifest_guard"]=G
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(E.__file__).resolve()==module/"qmt_extra_data.py"
        and Path(I.__file__).resolve()==module/IMPORTER
        and Path(B.__file__).resolve()==module/"capital_extension_batch_guard.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,
        "REMAINING_APPLY_PRODUCTION_SCOPE")
    out=workspace/R.STAGE;ledger=workspace/"financial-cache-progress.json"
    backup=out/"ledger.before.json";after=out/"ledger.after.json"
    deploy=out/"importer.before.py";receipt=out/"apply-receipt.json"
    intent=out/"apply-intent.json"
    for p in (out,ledger,backup,after,deploy,receipt,intent):E._path_check(p)
    with E.LIVE.exclusive_writer():
        manifest=G.summary(workspace)
        live=ledger.read_bytes();before=backup.read_bytes() if backup.exists() else live
        require(A.sha_bytes(before)==R.LEDGER_SHA,"REMAINING_APPLY_LEDGER_DRIFT")
        old_imp,new_imp,guard_bytes=code_preflight(module,checkout,deploy)
        plans={};all_codes=set();statuses=Counter();snapshots=Counter();added=Counter()
        raw_rows=variants=history=0
        # The exact complete summary pins all fifteen group summaries, which
        # in turn bind every capture and individual candidate receipt.
        for g in range(1,16):
            if daily_priority_window():return 75
            folder,doc=G.group_doc(workspace,manifest,g)
            codes=doc["symbols"];require(not all_codes.intersection(codes),"REMAINING_APPLY_DUPLICATE")
            all_codes.update(codes)
            cap=folder/"capture.json";source=folder/"source.json";capture_intent=folder/"intent.json"
            for p in (cap,source,capture_intent):E._path_check(p)
            binding=dict(format=R.FORMAT,observation_asof=R.ASOF,ledger_sha256=R.LEDGER_SHA,
                symbols=codes,qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
            c=R.read(cap)
            require(F.sha(cap)==doc["capture_sha256"] and F.sha(source)==c["source_sha256"]
                and c["status"]=="CAPTURED" and all(c.get(k)==v for k,v in binding.items())
                and R.read(capture_intent)==binding,"REMAINING_APPLY_CAPTURE")
            present,missing=Q.validate_source(source,codes,E.FIN_TABLES)
            require(not missing,"REMAINING_APPLY_MISSING")
            for code,o in doc["outcomes"].items():
                statuses[o["status"]]+=1
                require(o["symbol"]==code,"REMAINING_APPLY_OUTCOME")
                if o["status"] not in G.CANDIDATE:
                    require(not o["snapshots"],"REMAINING_APPLY_BLOCKED_SNAPSHOT");continue
                d=G.receipt(folder,doc,code);fresh=present[code]
                require(d["source_sha256"]==c["source_sha256"],"REMAINING_APPLY_SOURCE")
                old,_=B.old_history(extra,code,d,I._rows)
                require(S.prepare_allowance(old,fresh["Capital"],I._rows,R.ASOF)==d["policy"],
                    "REMAINING_APPLY_POLICY")
                proof=d["classification"]["capital_preview"]["proof"];cur=I._rows(fresh["Capital"])
                replay=B.exact_replay(d["policy"],old,old|cur,fresh["Capital"],I._rows,R.ASOF,
                    proof["new_keys"],proof["added_keys"])
                require(replay["m_quarter_differences"]==o["allowed_missing_variants"],"REMAINING_APPLY_VARIANTS")
                paths={}
                for table,t in d["staged_tables"].items():
                    candidate=folder/code/table/t["filename"]
                    arrow=E.snapshot_table(R.ASOF,code,table,fresh[table])
                    target=E._snapshot_path(extra,"financial/"+table+"/"+code,R.ASOF,arrow)
                    pin=E._financial_active_path(extra,code,table,R.ASOF)
                    for p in (candidate,target,pin):E._path_check(p)
                    require(str(target)==t["target"] and str(pin)==t["pin"] and target.name==candidate.name
                        and F.sha(candidate)==t["sha256"] and arrow.num_rows==t["rows"]
                        and E._read_closed_parquet(candidate).equals(arrow,check_metadata=False),
                        "REMAINING_APPLY_CANDIDATE")
                    if target.exists():require(F.sha(target)==t["sha256"],"REMAINING_APPLY_TARGET_DRIFT")
                    if pin.exists():require(target.exists() and E._financial_snapshot_file(extra,code,table,R.ASOF)==target,
                        "REMAINING_APPLY_PIN_DRIFT")
                    paths[table]=(candidate,target,pin);snapshots[table]+=1;raw_rows+=t["rows"]
                V.check_inventory(E,extra,code,d,[(t,p) for _,t,p in paths.values()])
                expected=d["classification"]["other_table_additions"]
                for table in E.FIN_TABLES:
                    if table=="Capital":continue
                    day,saved=original_union(E,I,extra,code,table,d["old_inventory"])
                    require(M.strict_delta(saved,I._rows(fresh[table]),day,expected.get(table,0))==
                        d["strict_other_tables"][table],"REMAINING_APPLY_OTHER_HISTORY")
                marker=G.activation_path(workspace,code);E._path_check(marker)
                if marker.exists():
                    require(R.read(marker)==G.marker(extra,code,g,d) and all(p.exists() for _,_,p in paths.values()),
                        "REMAINING_APPLY_MARKER_DRIFT")
                plans[code]=(g,d,fresh,paths,marker)
                added.update(expected);added["Capital"]+=proof["added_keys"]
                variants+=replay["m_quarter_differences"];history+=d["historical_files"]
        require(len(all_codes)==149 and len(plans)==85 and statuses==G.COUNTS
            and snapshots==G.TABLE_COUNTS and added==G.ADDED and raw_rows==43434 and variants==288,
            "REMAINING_APPLY_TOTALS")
        # Selection independently tied to old ledger and earlier capture scope.
        old_state=json.loads(before.decode("utf-8-sig"))
        prior=workspace/B.STAGE/"ledger.before.json"
        require(F.sha(prior)==M.PRIOR_LEDGER_SHA,"REMAINING_APPLY_PRIOR_SELECTION")
        excluded=set(sum(Q.select(R.read(prior)),[]))|set(O.PINS)
        require(set(R.unprobed(old_state,excluded))==all_codes,"REMAINING_APPLY_SELECTION")
        post=postimage(before,extra,plans)
        require(not after.exists() or after.read_bytes()==post,"REMAINING_APPLY_POST_BACKUP")
        require(live==before or (backup.exists() and after.exists() and live==post),"REMAINING_APPLY_LIVE_DRIFT")
        scope=dict(format="capital_remaining_apply_intent_v1",summary_sha256=SUMMARY_SHA,
            before_sha256=R.LEDGER_SHA,after_sha256=A.sha_bytes(post),stocks=sorted(plans),
            importer_before_sha256=A.sha_bytes(old_imp),importer_after_sha256=A.sha_bytes(new_imp),
            guard_sha256=A.sha_bytes(guard_bytes))
        if intent.exists():require(R.read(intent)==scope,"REMAINING_APPLY_INTENT_DRIFT")
        def verify():
            require((module/IMPORTER).read_bytes()==new_imp and (module/GUARD).read_bytes()==guard_bytes,
                "REMAINING_APPLY_CODE_READBACK")
            sys.modules["capital_remaining_manifest_guard"]=A.import_path("capital_remaining_manifest_guard",module/GUARD)
            imp=A.import_path("_remaining_installed_importer",module/IMPORTER)
            for code,(g,d,fresh,paths,marker) in plans.items():
                require(marker.exists() and R.read(marker)==G.marker(extra,code,g,d),"REMAINING_APPLY_MARKER_READBACK")
                for table,(_,target,pin) in paths.items():
                    require(F.sha(target)==d["staged_tables"][table]["sha256"] and pin.exists()
                        and E._financial_snapshot_file(extra,code,table,R.ASOF)==target,"REMAINING_APPLY_SNAPSHOT_READBACK")
                plan,staged=imp._plan_symbol(extra,code,R.ASOF,fresh,capital_approved_symbol=code,
                    capital_extension_workspace=workspace)
                require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
                    "REMAINING_APPLY_DAILY_REPLAY:"+code)
                V.check_inventory(E,extra,code,d,[(t,p) for _,t,p in paths.values()])
        result=dict(status="CAPITAL_REMAINING_COMMITTED",summary_sha256=SUMMARY_SHA,stocks=85,
            snapshots=sum(snapshots.values()),snapshots_by_table=dict(snapshots),
            total_candidate_raw_rows=raw_rows,added_raw_rows_or_capital_keys=dict(added),
            allowed_missing_variants=variants,historical_files_preserved=history,pending_before=382,pending_after=297,
            ledger_before_sha256=R.LEDGER_SHA,ledger_after_sha256=A.sha_bytes(post),
            daily_plan_replay="85/85 PASS",formal_files_written=True,policy_installed=True,
            old_files_overwritten=False,qmt_cache_reads=0,qmt_download_calls=0,
            consumer_integration_verified=False,provider_publication_semantics_certified=False,
            earliest_consumer_date="2026-12-16")
        if live==post:verify()
        if receipt.exists():
            require(live==post and R.read(receipt)==result,"REMAINING_APPLY_RECEIPT_DRIFT")
            print("CAPITAL_REMAINING_APPLY="+json.dumps(result,sort_keys=True),flush=True);return 0
        if not apply:
            print("CAPITAL_REMAINING_PREFLIGHT="+json.dumps(dict(status="PASS",stocks=85,snapshots=178,
                historical_files=history,summary_sha256=SUMMARY_SHA,proposed_ledger_sha256=A.sha_bytes(post),
                existing_targets=sum(t.exists() for _,_,_,paths,_ in plans.values() for _,t,_ in paths.values()),
                formal_files_written=False),sort_keys=True),flush=True);return 0
        A.check_tasks(module)
        now=datetime.now(E.L.UTC8)
        require(now.date().isoformat()==R.ASOF and not daily_priority_window(now)
            and not daily_priority_window(now+timedelta(minutes=15)),"REMAINING_APPLY_DATE_OR_WINDOW")
        for path,body in ((backup,before),(after,post),(deploy,old_imp),(intent,P.encode(scope))):
            A.atomic_new(path,body)
        A.atomic_new(module/GUARD,guard_bytes);A.replace_exact(module/IMPORTER,old_imp,new_imp)
        for code,(g,d,fresh,paths,marker) in sorted(plans.items()):
            for table,(candidate,target,pin) in paths.items():
                A.atomic_new(target,candidate.read_bytes())
                require(F.sha(target)==d["staged_tables"][table]["sha256"],"REMAINING_APPLY_COPY_SHA")
                if not pin.exists():E._pin_financial_snapshot(extra,code,table,R.ASOF,target)
                require(E._financial_snapshot_file(extra,code,table,R.ASOF)==target,"REMAINING_APPLY_PIN")
            A.atomic_new(marker,P.encode(G.marker(extra,code,g,d)))
            print("CAPITAL_REMAINING_INSTALLED="+code,flush=True)
        verify()
        require(F.sha(out/"summary.json")==SUMMARY_SHA,"REMAINING_APPLY_FINAL_SUMMARY")
        A.replace_exact(ledger,before,post)
        require(ledger.read_bytes()==post and len(R.read(ledger)["pending"])==297,"REMAINING_APPLY_LEDGER_READBACK")
        A.atomic_new(receipt,P.encode(result))
        print("CAPITAL_REMAINING_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--summary-sha256",required=True);p.add_argument("--apply",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.apply,a.summary_sha256)
if __name__=="__main__":sys.exit(main())
