#!/usr/bin/env python3
"""Apply the exact 48-stock, 75-snapshot observation revision batch.

Default read-only preflight. All source, preimage, candidate and policy
bindings checked before writes. No QMT or broad field waiver.
"""
from __future__ import annotations
import argparse,json,sys,subprocess
from pathlib import Path
from collections import Counter
from contextlib import ExitStack
import errno
from datetime import datetime,timedelta,timezone
import apply_capital_extension_transaction as A
import apply_capital_extension_batch as P
import apply_capital_mixed_tables as V
import preview_financial_targeted_revisions as T
import financial_conflict_offline_preview as O
import financial_conflict_evidence_pilot as F
import stage_capital_mixed_tables as M
import consolidate_financial_remaining_evidence as C
from recheck_exact_open_conflicts import daily_priority_window

PRIOR="ebfa7671e568e8b5e230e8d59bc9297445711d86"
SUMMARY_SHA="ca23656a03620cb8d207cef20389c13a8ea20fe651405ffb4a12799a20cc7121"
LEDGER_SHA="fd3138d980f420977637d9c412416527c38cbe1c85766dbce19d40d85261a6d8"
IMPORTER="qmt_extra_financial_cache_import.py"
GUARD="financial_targeted_revision_guard.py"
require=F.require

CHINA=timezone(timedelta(hours=8))
STAGE="financial-targeted-revision-preview-20261215"

def window_status(now,apply=False,rebase=False):
    now=now.astimezone(CHINA)
    if daily_priority_window(now):return "DAILY_UPDATE_PRIORITY_WINDOW"
    if apply and (now.date().isoformat()<T.ASOF or (not rebase and now.date().isoformat()!=T.ASOF)):
        return "OBSERVATION_DATE_CHANGED"
    if apply and ((now+timedelta(minutes=15)).date()!=now.date()
            or daily_priority_window(now+timedelta(minutes=15))):
        return "APPLY_START_BUFFER"
    return "READY"

def status(module):
    # Lightweight status: never acquire writer lock, import production
    # modules, read historical Parquet, or contact QMT.
    workspace=module.resolve()/"work"/"qmt_extra"
    out=workspace/STAGE;ledger=workspace/"financial-cache-progress.json"
    paths=(ledger,out/("summary-"+LEDGER_SHA+".json"))
    for path in (*paths,out/"apply-intent.json",out/"apply-receipt.json"):
        require(not any(x.is_symlink() for x in (path,*path.parents)),"REVISION_STATUS_LINK")
    body=ledger.read_bytes()
    state=json.loads(body.decode("utf-8-sig"))
    breakdown,_=F.D.summarize(state)
    sha=A.sha_bytes(body)
    manifest_ok=paths[1].is_file() and F.sha(paths[1])==SUMMARY_SHA
    now=datetime.now(CHINA)
    intent=(out/"apply-intent.json").exists()
    receipt=(out/"apply-receipt.json").exists()
    if receipt:
        disposition="COMMIT_RECEIPT_PRESENT_VERIFY"
    elif intent:
        disposition="INTERRUPTED_APPLY_CHECK_REQUIRED"
    elif sha!=LEDGER_SHA:
        disposition="LEDGER_REBASE_REQUIRED"
    elif not manifest_ok:
        disposition="PRIVATE_MANIFEST_CHECK_REQUIRED"
    else:
        disposition=window_status(now,True)
    result=dict(status=disposition,china_now=now.isoformat(),
        observation_asof=T.ASOF,priority_window=daily_priority_window(now),
        preflight_window=window_status(now),apply_window=window_status(now,True),
        ledger_sha256=sha,expected_ledger_sha256=LEDGER_SHA,
        ledger_matches=sha==LEDGER_SHA,pending_total=breakdown["pending_total"],
        summary_matches=manifest_ok,apply_intent_present=intent,apply_receipt_present=receipt,
        formal_files_written_by_status=False,qmt_cache_reads=0,qmt_download_calls=0)
    print("FINANCIAL_REVISION_STATUS="+json.dumps(result,sort_keys=True),flush=True)
    return 0

def defer(module,phase,apply,rebase=False):
    now=datetime.now(CHINA)
    reason=window_status(now,apply,rebase)
    print("FINANCIAL_REVISION_DEFERRED="+json.dumps(dict(
        status=reason,phase=phase,china_now=now.isoformat(),
        observation_asof=T.ASOF,formal_files_written_this_invocation=False,
        qmt_cache_reads=0,qmt_download_calls=0),sort_keys=True),flush=True)
    status(module)
    return 75

def acquire_writer(stack,exclusive_writer):
    # Only catch the exact production lock-acquisition failure. Exceptions
    # raised by the transaction body or lock release must still propagate.
    try:
        stack.enter_context(exclusive_writer())
    except ValueError as exc:
        cause=exc.__cause__
        if (str(exc)=="Another Parquet GUI/CLI update is already running"
                and isinstance(cause,OSError)
                and cause.errno in (errno.EACCES,errno.EAGAIN)):
            return False
        raise
    return True

def writer_busy(module):
    print("FINANCIAL_REVISION_DEFERRED="+json.dumps(dict(
        status="CANONICAL_WRITER_BUSY",phase="ACQUIRE_WRITER",
        china_now=datetime.now(CHINA).isoformat(),
        formal_files_written_this_invocation=False,
        qmt_cache_reads=0,qmt_download_calls=0),sort_keys=True),flush=True)
    status(module)
    return 75

def postimage(before,extra,codes):
    require(A.sha_bytes(before)==LEDGER_SHA,"REVISION_APPLY_LEDGER_PIN")
    state=json.loads(before.decode("utf-8-sig"))
    require(state["root"]==str(extra.resolve()) and len(state["pending"])==297
        and len(set(codes))==48,"REVISION_APPLY_LEDGER_SCOPE")
    for code in codes:
        require(state["pending"][code]["reason"]=="SOURCE_HISTORY_CONFLICT","REVISION_APPLY_PENDING")
        del state["pending"][code]
    require(len(state["pending"])==249,"REVISION_APPLY_POST_COUNT")
    return P.encode(state)

def rebase_selection(frozen,live,codes):
    """Only byte-equivalent parsed pending entries may be released.
    An attempted/refreshed entry is not evidence of the old source anymore.
    """
    require(frozen["format"]==live["format"]=="qmt_financial_cache_import_v1"
        and frozen["root"]==live["root"],"REVISION_REBASE_ROOT_OR_FORMAT")
    require(len(set(codes))==48,"REVISION_REBASE_SCOPE")
    eligible=set();skipped={}
    for code in sorted(codes):
        old=frozen["pending"][code]
        require(old["reason"]=="SOURCE_HISTORY_CONFLICT","REVISION_REBASE_ORIGINAL_REASON")
        if code not in live["pending"]:
            skipped[code]="NO_LONGER_PENDING"
        elif old!=live["pending"][code]:
            skipped[code]="PENDING_ENTRY_CHANGED"
        else:eligible.add(code)
    return eligible,skipped

def rebase_postimage(before,extra,frozen,codes):
    state=json.loads(before.decode("utf-8-sig"))
    require(state["root"]==str(extra.resolve()),"REVISION_REBASE_POST_ROOT")
    require(bool(codes),"REVISION_REBASE_EMPTY")
    for code in codes:
        require(code in state["pending"] and code in frozen["pending"]
            and state["pending"][code]==frozen["pending"][code]
            and state["pending"][code]["reason"]=="SOURCE_HISTORY_CONFLICT","REVISION_REBASE_ENTRY_DRIFT")
        del state["pending"][code]
    return P.encode(state)

def rebase_inventory_status(inventory,expected):
    return "READY" if inventory==expected else "HISTORY_CHANGED_REBASE_REQUIRED"

def code_preflight(module,checkout,backup):
    for name in ("capital_extension_daily_guard.py","capital_extension_batch_guard.py",
                 "capital_mixed_table_guard.py","capital_remaining_manifest_guard.py"):
        p=module/name
        require(not p.is_symlink() and A.normalized(p.read_bytes())==
            A.normalized(P.tracked(checkout,PRIOR,name)),"REVISION_APPLY_PRIOR_GUARD")
    ip=module/IMPORTER;gp=module/GUARD
    for p in (ip,gp,backup):require(not p.is_symlink(),"REVISION_APPLY_CODE_LINK")
    old=backup.read_bytes() if backup.exists() else ip.read_bytes()
    prior=P.tracked(checkout,PRIOR,IMPORTER)
    new=(checkout/IMPORTER).read_bytes();guard=(checkout/GUARD).read_bytes()
    head=subprocess.check_output(["git","-C",str(checkout.parent),"rev-parse","HEAD"]).decode().strip()
    require(A.normalized(new)==A.normalized(P.tracked(checkout,head,IMPORTER))
        and A.normalized(guard)==A.normalized(P.tracked(checkout,head,GUARD))
        and A.normalized(old)==A.normalized(prior) and ip.read_bytes() in (old,new)
        and (not gp.exists() or gp.read_bytes()==guard),"REVISION_APPLY_CODE_DRIFT")
    return old,new,guard

def run(root,module,apply,summary_sha,rebase=False):
    require(summary_sha==SUMMARY_SHA,"REVISION_APPLY_OWNER_PIN")
    if window_status(datetime.now(CHINA),apply,rebase)!="READY":
        return defer(module,"BEFORE_PREFLIGHT",apply,rebase)
    module=module.resolve();checkout=Path(__file__).resolve().parent
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    import capital_extension_batch_guard as B
    G=A.import_path("financial_targeted_revision_guard",checkout/GUARD)
    sys.modules["financial_targeted_revision_guard"]=G
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(E.__file__).resolve()==module/"qmt_extra_data.py"
        and Path(I.__file__).resolve()==module/IMPORTER
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,"REVISION_APPLY_SCOPE")
    out=workspace/G.STAGE;ledger=workspace/"financial-cache-progress.json"
    backup=out/"ledger.before.json";after=out/"ledger.after.json"
    deploy=out/"importer.before.py";receipt=out/"apply-receipt.json";intent=out/"apply-intent.json"
    for p in (out,ledger,backup,after,deploy,receipt,intent):E._path_check(p)
    with ExitStack() as stack:
        if not acquire_writer(stack,E.LIVE.exclusive_writer):
            return writer_busy(module)
        manifest=G.summary(workspace)
        live=ledger.read_bytes();before=backup.read_bytes() if backup.exists() else live
        before_sha=A.sha_bytes(before)
        existing_intent=G.read(intent) if intent.exists() else None
        require(existing_intent is None or bool(existing_intent.get("rebase",False))==rebase,
            "REVISION_APPLY_MODE_MISMATCH")
        frozen=None;skipped={};eligible=set(manifest["stocks"])
        if rebase:
            I._state(extra,workspace)  # production schema and identity validation under lock
            frozen,_,_,_=C.frozen(workspace)
            state=json.loads(before.decode("utf-8-sig"))
            require(state["root"]==str(extra.resolve()),"REVISION_REBASE_ROOT")
            # Current ledger, not the old 297-entry snapshot, is the CAS base.
            # Refuse orphaned partial preimages instead of guessing their owner.
            require(existing_intent is not None or not any(p.exists() for p in (backup,after,deploy,receipt)),
                "REVISION_REBASE_ORPHAN_PREIMAGE")
            eligible,skipped=rebase_selection(frozen,state,manifest["stocks"])
        else:
            require(before_sha==LEDGER_SHA,"REVISION_APPLY_LEDGER_DRIFT")
        old_imp,new_imp,guard_bytes=code_preflight(module,checkout,deploy)
        plans={};seen=set();kinds=Counter();snapshots=Counter();rows=history=keys=pairs=variants=0
        for code,kind,original,fresh,rec_sha,source_sha in T.jobs(E,workspace):
            if window_status(datetime.now(CHINA),apply,rebase)!="READY":
                return defer(module,"PREFLIGHT_IN_PROGRESS",apply,rebase)
            require(code not in seen,"REVISION_APPLY_DUPLICATE");seen.add(code)
            if code not in eligible:continue
            d=G.receipt(workspace,manifest,code)
            require(d["kind"]==kind and d["original_receipt_sha256"]==rec_sha
                and d["source_sha256"]==source_sha and d["old_inventory_sha256"]==original["old_inventory_sha256"],
                "REVISION_APPLY_SOURCE_BINDING")
            if rebase and existing_intent is None:
                inventory=O.old_inventory(E,extra,code,E.FIN_TABLES)
                disposition=rebase_inventory_status(inventory,d["old_inventory"])
                if disposition!="READY":
                    skipped[code]=disposition;continue
            elif rebase and code not in existing_intent["stocks"]:
                # Resume a frozen subset, not a newly expanded transaction.
                require(code in existing_intent["skipped"],"REVISION_REBASE_RESUME_SCOPE")
                skipped[code]=existing_intent["skipped"][code];continue
            paths={}
            for table,t in d["staged_tables"].items():
                candidate=out/code/table/t["filename"]
                arrow=E.snapshot_table(T.ASOF,code,table,fresh[table])
                target=E._snapshot_path(extra,"financial/"+table+"/"+code,T.ASOF,arrow)
                pin=E._financial_active_path(extra,code,table,T.ASOF)
                for p in (candidate,target,pin):E._path_check(p)
                require(str(target)==t["target"] and str(pin)==t["pin"] and target.name==candidate.name
                    and F.sha(candidate)==t["sha256"] and arrow.num_rows==t["rows"]
                    and E._read_closed_parquet(candidate).equals(arrow,check_metadata=False),"REVISION_APPLY_CANDIDATE")
                if target.exists():require(F.sha(target)==t["sha256"],"REVISION_APPLY_TARGET_DRIFT")
                if pin.exists():require(target.exists() and E._financial_snapshot_file(extra,code,table,T.ASOF)==target,
                    "REVISION_APPLY_PIN_DRIFT")
                paths[table]=(candidate,target,pin);snapshots[table]+=1;rows+=t["rows"]
            V.check_inventory(E,extra,code,d,[(t,p) for _,t,p in paths.values()])
            changes=set()
            for table in E.FIN_TABLES:
                day,old=G.historical_union(extra,code,table,d["old_inventory"],I._rows)
                current=I._rows(fresh[table])
                if current!=old:
                    changes.add(table)
                    require(day is None or day<T.ASOF,"REVISION_APPLY_BASELINE_DATE")
                diff=F.D.difference(old,current);diff.pop("examples",None);diff["latest_saved_asof"]=day
                require(diff=={k:v for k,v in original["nine_table_checks"][table].items()
                    if k not in ("capital_original_classification","capital_extension_diagnosis")},
                    "REVISION_APPLY_ORIGINAL_COMPARISON")
                if table not in d["policies"]:
                    require(M.strict_delta(old,current,day,sum((current-old).values()))==
                        d["strict_other_tables"][table],"REVISION_APPLY_STRICT_TABLE")
                elif table=="Capital":
                    report,policy=T.date_policy(old,fresh[table],I._rows,T.ASOF)
                    require(report==d["report"] and policy==d["policies"][table],"REVISION_APPLY_DATE_POLICY")
                    proof=report["proof"]
                    result=B.exact_replay(policy,old,old|current,fresh[table],I._rows,T.ASOF,
                        proof["new_keys"],proof["added_keys"])
                    keys+=proof["added_keys"];variants+=result["m_quarter_differences"]
                else:
                    policy=T.holder_type_pairs(old,current)
                    require(policy==d["policies"][table],"REVISION_APPLY_HOLDER_POLICY")
                    result=G.holder_replay(policy,old,current,old|current,current,T.ASOF)
                    require(result["finite_revision_verified"],"REVISION_APPLY_HOLDER_REPLAY")
                    pairs+=policy["pair_count"]
            require(changes==set(paths),"REVISION_APPLY_CHANGED_TABLE_SCOPE")
            mark=G.activation_path(workspace,code);E._path_check(mark)
            if mark.exists():
                require(G.read(mark)==G.marker(extra,code,d) and all(p.exists() for _,_,p in paths.values()),
                    "REVISION_APPLY_MARKER_DRIFT")
            plans[code]=(d,fresh,paths,mark);kinds[kind]+=1;history+=len(d["old_inventory"])
        require(seen==set(manifest["stocks"]),"REVISION_APPLY_SOURCE_COHORT")
        require(set(plans).isdisjoint(skipped) and set(plans)|set(skipped)==seen,
            "REVISION_APPLY_SELECTION")
        if not rebase or len(plans)==48:
            require(kinds=={"capital_date":40,"holder_type":8}
                and snapshots==manifest["snapshots_by_table"] and rows==15994 and history==850
                and keys==57 and pairs==8,"REVISION_APPLY_TOTALS")
        if not plans:
            require(rebase and existing_intent is None and live==before,"REVISION_REBASE_EMPTY_DRIFT")
            print("FINANCIAL_REVISION_REBASE="+json.dumps(dict(status="NO_ELIGIBLE_CANDIDATES",
                original_candidates=48,eligible=0,skipped_counts=dict(Counter(skipped.values())),
                ledger_sha256=before_sha,formal_files_written=False,qmt_cache_reads=0,qmt_download_calls=0),
                sort_keys=True),flush=True)
            return 0
        post=rebase_postimage(before,extra,frozen,plans) if rebase else postimage(before,extra,plans)
        pending_before=len(json.loads(before.decode("utf-8-sig"))["pending"])
        pending_after=pending_before-len(plans)
        require(not after.exists() or after.read_bytes()==post,"REVISION_APPLY_POST_BACKUP")
        require(live==before or (backup.exists() and after.exists() and live==post),"REVISION_APPLY_LIVE_DRIFT")
        scope=dict(format="financial_targeted_revision_apply_intent_v1",summary_sha256=SUMMARY_SHA,
            before_sha256=before_sha,after_sha256=A.sha_bytes(post),stocks=sorted(plans),
            importer_before_sha256=A.sha_bytes(old_imp),importer_after_sha256=A.sha_bytes(new_imp),
            guard_sha256=A.sha_bytes(guard_bytes))
        if rebase:
            scope.update(rebase=True,original_observation_asof=T.ASOF,skipped=skipped,
                activation_started_asof=(existing_intent["activation_started_asof"] if existing_intent
                    else datetime.now(CHINA).date().isoformat()))
        if existing_intent is not None:require(existing_intent==scope,"REVISION_APPLY_INTENT_DRIFT")
        def verify():
            require((module/IMPORTER).read_bytes()==new_imp and (module/GUARD).read_bytes()==guard_bytes,
                "REVISION_APPLY_CODE_READBACK")
            sys.modules["financial_targeted_revision_guard"]=A.import_path("financial_targeted_revision_guard",module/GUARD)
            imp=A.import_path("_revision_installed_importer",module/IMPORTER)
            for code,(d,fresh,paths,mark) in plans.items():
                require(mark.exists() and G.read(mark)==G.marker(extra,code,d),"REVISION_APPLY_MARKER_READBACK")
                for table,(_,target,pin) in paths.items():
                    require(F.sha(target)==d["staged_tables"][table]["sha256"] and pin.exists()
                        and E._financial_snapshot_file(extra,code,table,T.ASOF)==target,"REVISION_APPLY_SNAPSHOT_READBACK")
                plan,staged=imp._plan_symbol(extra,code,T.ASOF,fresh,capital_approved_symbol=code,
                    capital_extension_workspace=workspace)
                require(not staged and all(plan[t]["scoped_observation_revision"]["finite_revision_verified"]
                    for t in d["policies"]),"REVISION_APPLY_DAILY_REPLAY:"+code)
                V.check_inventory(E,extra,code,d,[(t,p) for _,t,p in paths.values()])
        result=dict(status="FINANCIAL_TARGETED_REVISION_COMMITTED",summary_sha256=SUMMARY_SHA,
            stocks=len(plans),kind_counts=dict(kinds),snapshots=sum(snapshots.values()),snapshots_by_table=dict(snapshots),
            total_candidate_raw_rows=rows,capital_added_keys=keys,holder_type_revision_pairs=pairs,
            allowed_missing_capital_variants=variants,historical_files_preserved=history,
            pending_before=pending_before,pending_after=pending_after,ledger_before_sha256=before_sha,
            ledger_after_sha256=A.sha_bytes(post),daily_plan_replay=f"{len(plans)}/{len(plans)} PASS",
            formal_files_written=True,policy_installed=True,old_files_overwritten=False,
            qmt_cache_reads=0,qmt_download_calls=0,consumer_integration_verified=False,
            provider_publication_semantics_certified=False,semantic_equivalence_certified=False,
            earliest_consumer_date="2026-12-16")
        if rebase:
            # The original observation is not relabelled as a new QMT read.
            # This is raw archive activation, not PIT consumer certification.
            result.update(rebase=True,original_observation_asof=T.ASOF,
                activation_started_asof=scope["activation_started_asof"],
                original_candidates=48,skipped_counts=dict(Counter(skipped.values())),
                earliest_consumer_date=None)
        if live==post:verify()
        if receipt.exists():
            require(live==post and G.read(receipt)==result,"REVISION_APPLY_RECEIPT_DRIFT")
            print("FINANCIAL_REVISION_APPLY="+json.dumps(result,sort_keys=True),flush=True);return 0
        if not apply:
            print("FINANCIAL_REVISION_PREFLIGHT="+json.dumps(dict(status="PASS",stocks=len(plans),snapshots=sum(snapshots.values()),
                rebase=rebase,pending_before=pending_before,pending_after=pending_after,
                ledger_before_sha256=before_sha,skipped_counts=dict(Counter(skipped.values())),
                historical_files=history,capital_added_keys=keys,holder_type_revision_pairs=pairs,
                allowed_missing_capital_variants=variants,summary_sha256=SUMMARY_SHA,
                proposed_ledger_sha256=A.sha_bytes(post),
                existing_targets=sum(t.exists() for _,_,paths,_ in plans.values() for _,t,_ in paths.values()),
                formal_files_written=False),sort_keys=True),flush=True);return 0
        A.check_tasks(module)
        now=datetime.now(E.L.UTC8)
        if window_status(now,True,rebase)!="READY":
            return defer(module,"BEFORE_FIRST_WRITE",True,rebase)
        if rebase and existing_intent is None:
            require(now.date().isoformat()==scope["activation_started_asof"],"REVISION_REBASE_START_DATE_DRIFT")
        for path,body in ((backup,before),(after,post),(deploy,old_imp),(intent,P.encode(scope))):
            A.atomic_new(path,body)
        A.atomic_new(module/GUARD,guard_bytes);A.replace_exact(module/IMPORTER,old_imp,new_imp)
        for code,(d,fresh,paths,mark) in sorted(plans.items()):
            for table,(candidate,target,pin) in paths.items():
                A.atomic_new(target,candidate.read_bytes())
                require(F.sha(target)==d["staged_tables"][table]["sha256"],"REVISION_APPLY_COPY_SHA")
                if not pin.exists():E._pin_financial_snapshot(extra,code,table,T.ASOF,target)
                require(E._financial_snapshot_file(extra,code,table,T.ASOF)==target,"REVISION_APPLY_PIN")
            A.atomic_new(mark,P.encode(G.marker(extra,code,d)))
            print("FINANCIAL_REVISION_INSTALLED="+code,flush=True)
        verify()
        G.summary(workspace)
        A.replace_exact(ledger,before,post)
        require(ledger.read_bytes()==post and len(G.read(ledger)["pending"])==pending_after,"REVISION_APPLY_LEDGER_READBACK")
        A.atomic_new(receipt,P.encode(result))
        print("FINANCIAL_REVISION_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--summary-sha256");p.add_argument("--apply",action="store_true")
    p.add_argument("--status",action="store_true")
    p.add_argument("--rebase",action="store_true",help="Use unchanged pending entries on current ledger; archive original observation only")
    a=p.parse_args()
    if a.status:
        require(not a.apply and not a.rebase,"REVISION_STATUS_READ_ONLY")
        return status(a.module)
    require(a.root is not None and a.summary_sha256 is not None,"REVISION_APPLY_ARGS")
    return run(a.root,a.module,a.apply,a.summary_sha256,a.rebase)
if __name__=="__main__":sys.exit(main())
