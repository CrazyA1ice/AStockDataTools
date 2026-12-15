#!/usr/bin/env python3
"""Exact mixed batch apply. Preflight default; all 32 immutable snapshots
and 14 markers verified before atomic ledger release. Resume exact preimages."""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
from collections import Counter
from datetime import datetime
import apply_capital_extension_transaction as A
import apply_capital_extension_batch as P
import stage_capital_mixed_tables as M
import stage_capital_extension_transaction as S
import financial_conflict_offline_preview as O
import financial_conflict_evidence_pilot as F
import screen_capital_extensions_grouped as Q
from recheck_exact_open_conflicts import daily_priority_window

JOURNAL_SHA="5fbf1f77dbdf9c8b74e85c9d8f9973deec9684196d860d44a895118ce392366a"
PRIOR="515bf830ffa3071d039dfff24e988bac5df3a829"
IMPORTER="qmt_extra_financial_cache_import.py"
GUARD="capital_mixed_table_guard.py"
require=F.require

def postimage(before,extra,doc):
    require(A.sha_bytes(before)==M.LEDGER_SHA,"MIXED_APPLY_LEDGER_PIN")
    state=A.load_bytes(before) if hasattr(A,"load_bytes") else json.loads(before.decode("utf-8-sig"))
    require(state["root"]==str(extra.resolve()) and len(state["pending"])==396,"MIXED_APPLY_LEDGER_SCOPE")
    for code in M.PINS:
        entry=state["pending"][code]
        require(entry["reason"]=="SOURCE_HISTORY_CONFLICT" and "table=Capital" in entry["detail"],
            "MIXED_APPLY_PENDING_SCOPE")
        del state["pending"][code]
    require(len(state["pending"])==382 and O.digest(state)==doc["post_ledger_semantic_sha256"],
        "MIXED_APPLY_POSTIMAGE")
    return P.encode(state)

def code_preflight(module,checkout,backup):
    for name in ("capital_extension_daily_guard.py","capital_extension_batch_guard.py"):
        path=module/name
        require(not path.is_symlink() and A.normalized(path.read_bytes())==
            A.normalized(P.tracked(checkout,PRIOR,name)),"MIXED_APPLY_PRIOR_GUARD")
    ip=module/IMPORTER;gp=module/GUARD
    for p in (ip,gp,backup):require(not p.is_symlink(),"MIXED_APPLY_MODULE_LINK")
    prior=P.tracked(checkout,PRIOR,IMPORTER)
    new=(checkout/IMPORTER).read_bytes();guard=(checkout/GUARD).read_bytes()
    # Driver and tracked files must be from the same immutable checkout.
    import subprocess
    head=subprocess.check_output(["git","-C",str(checkout.parent),"rev-parse","HEAD"]).decode().strip()
    require(A.normalized(new)==A.normalized(P.tracked(checkout,head,IMPORTER))
        and A.normalized(guard)==A.normalized(P.tracked(checkout,head,GUARD)),"MIXED_APPLY_CHECKOUT")
    live=ip.read_bytes();old=backup.read_bytes() if backup.exists() else live
    require(A.normalized(old)==A.normalized(prior) and live in (old,new)
        and (backup.exists() or live==old),"MIXED_APPLY_IMPORTER")
    require(not gp.exists() or gp.read_bytes()==guard,"MIXED_APPLY_GUARD")
    return old,new,guard

def check_inventory(E,extra,code,p,targets):
    inv=O.old_inventory(E,extra,code,E.FIN_TABLES)
    new={str(x.relative_to(extra)) for target,pin in targets for x in (target,pin)}
    require({k:v for k,v in inv.items() if k not in new}==p["old_inventory"],
        "MIXED_APPLY_HISTORY_DRIFT:"+code)

def run(root,module,apply,journal_sha):
    if daily_priority_window():return 75
    require(journal_sha==JOURNAL_SHA,"MIXED_APPLY_OWNER_JOURNAL")
    module=module.resolve();checkout=Path(__file__).resolve().parent
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    import capital_extension_batch_guard as B
    G=A.import_path("capital_mixed_table_guard",checkout/GUARD)
    sys.modules["capital_mixed_table_guard"]=G
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(E.__file__).resolve()==module/"qmt_extra_data.py"
        and Path(I.__file__).resolve()==module/IMPORTER
        and Path(B.__file__).resolve()==module/"capital_extension_batch_guard.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,
        "MIXED_APPLY_PRODUCTION_SCOPE")
    out=workspace/M.STAGE;ledger=workspace/"financial-cache-progress.json"
    backup=out/"ledger.before.json";after=out/"ledger.after.json"
    deploy=out/"importer.before.py";receipt=out/"apply-receipt.json"
    journal=out/"journal.json";prior_dir=workspace/B.STAGE
    for p in (out,ledger,backup,after,deploy,receipt,journal,prior_dir):E._path_check(p)
    with E.LIVE.exclusive_writer():
        doc=G.read_journal(workspace)
        require(sum(len(p["old_inventory"]) for p in doc["plans"].values())==264
            and sum(p["allowed_missing_variants"] for p in doc["plans"].values())==37,
            "MIXED_APPLY_TOTALS")
        live=ledger.read_bytes();before=backup.read_bytes() if backup.exists() else live
        post=postimage(before,extra,doc)
        require(not after.exists() or after.read_bytes()==post,"MIXED_APPLY_POST_BACKUP")
        require(live==before or (backup.exists() and after.exists() and live==post),"MIXED_APPLY_LEDGER_DRIFT")
        old_imp,new_imp,guard_bytes=code_preflight(module,checkout,deploy)
        require(F.sha(prior_dir/"ledger.before.json")==M.PRIOR_LEDGER_SHA
            and F.sha(prior_dir/"journal.json")==M.BATCH_JOURNAL_SHA,"MIXED_APPLY_PRIOR_BATCH")
        groups=Q.select(A.load(prior_dir/"ledger.before.json"))
        captures={g:M.capture(E,workspace,g,codes) for g,codes in enumerate(groups,1)}
        _,first=O.read_evidence(workspace/"financial-conflict-pilot-20261215",O.TARGET,E.FIN_TABLES)
        previous={O.TARGET:first}
        previous.update({code:captures[v[0]][1][code] for code,v in B.PINS.items()})
        def replay(imp,code,fresh):
            plan,staged=imp._plan_symbol(extra,code,M.ASOF,fresh,capital_approved_symbol=code,
                capital_extension_workspace=workspace)
            require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
                "MIXED_APPLY_DAILY_REPLAY:"+code)
        for code,fresh in previous.items():replay(I,code,fresh)
        plans={}
        for code,p in sorted(doc["plans"].items()):
            n,k=G.plan_scope(code,p);group,rec_sha,_,_,expected=M.PINS[code]
            folder,present=captures[group];fresh=present[code]
            require(F.sha(folder/code/"receipt.json")==rec_sha
                and p["source_sha256"]==M.CAPTURE_PINS[group][1]
                and p["capture_receipt_sha256"]==M.CAPTURE_PINS[group][0],"MIXED_APPLY_SOURCE")
            old,versions=B.old_history(extra,code,p,I._rows)
            require(versions==p["old_capital_versions"]
                and S.prepare_allowance(old,fresh["Capital"],I._rows,M.ASOF)==p["policy"],
                "MIXED_APPLY_POLICY")
            cur=I._rows(fresh["Capital"])
            rr=B.exact_replay(p["policy"],old,old|cur,fresh["Capital"],I._rows,M.ASOF,n,k)
            require(rr["m_quarter_differences"]==p["allowed_missing_variants"],"MIXED_APPLY_VARIANTS")
            paths={}
            for table,t in p["staged_tables"].items():
                candidate=out/code/table/t["filename"]
                arrow=E.snapshot_table(M.ASOF,code,table,fresh[table])
                target=E._snapshot_path(extra,"financial/"+table+"/"+code,M.ASOF,arrow)
                pin=E._financial_active_path(extra,code,table,M.ASOF)
                for x in (candidate,target,pin):E._path_check(x)
                require(str(target)==t["target"] and str(pin)==t["pin"] and target.name==candidate.name
                    and F.sha(candidate)==t["sha256"] and arrow.num_rows==t["rows"]
                    and E._read_closed_parquet(candidate).equals(arrow,check_metadata=False),"MIXED_APPLY_CANDIDATE")
                if target.exists():require(F.sha(target)==t["sha256"],"MIXED_APPLY_TARGET_DRIFT")
                if pin.exists():require(target.exists() and E._financial_snapshot_file(extra,code,table,M.ASOF)==target,
                    "MIXED_APPLY_PIN_DRIFT")
                paths[table]=(candidate,target,pin)
            check_inventory(E,extra,code,p,[(t,pin) for _,t,pin in paths.values()])
            # Recompute original other-table unions from pinned preimages, not
            # from partially installed same-day versions on recovery.
            for table in E.FIN_TABLES:
                if table=="Capital":continue
                prefix=Path("financial")/table/code
                days=sorted({Path(name).name[:10] for name in p["old_inventory"]
                    if Path(name).parts[:3]==prefix.parts and Path(name).parent.name=="snapshots"})
                saved=Counter()
                for day in days:
                    path=E._financial_snapshot_file(extra,code,table,day)
                    require(path is not None and str(path.relative_to(extra)) in p["old_inventory"],
                        "MIXED_APPLY_OTHER_HISTORY_SELECTION")
                    saved|=I._rows(E._financial_snapshot_rows(extra,code,table,day))
                check=M.strict_delta(saved,I._rows(fresh[table]),days[-1] if days else None,expected.get(table,0))
                require(check==p["strict_other_tables"][table],"MIXED_APPLY_OTHER_TABLE")
            marker=G.activation_path(workspace,code);E._path_check(marker)
            if marker.exists():
                require(A.load(marker)==G.marker(extra,code,p) and all(pin.exists() for _,_,pin in paths.values()),
                    "MIXED_APPLY_MARKER_DRIFT")
            plans[code]=(p,fresh,paths,marker)
        require(sum(len(v[2]) for v in plans.values())==32
            and sum(t["rows"] for p,_,_,_ in plans.values() for t in p["staged_tables"].values())==8738,
            "MIXED_APPLY_CANDIDATE_TOTALS")
        def verify():
            require((module/IMPORTER).read_bytes()==new_imp and (module/GUARD).read_bytes()==guard_bytes,
                "MIXED_APPLY_CODE_READBACK")
            sys.modules["capital_mixed_table_guard"]=A.import_path("capital_mixed_table_guard",module/GUARD)
            imp=A.import_path("_mixed_installed_importer",module/IMPORTER)
            for code,(p,fresh,paths,marker) in plans.items():
                require(marker.exists() and A.load(marker)==G.marker(extra,code,p),"MIXED_APPLY_MARKER_READBACK")
                for table,(_,target,pin) in paths.items():
                    require(F.sha(target)==p["staged_tables"][table]["sha256"] and pin.exists()
                        and E._financial_snapshot_file(extra,code,table,M.ASOF)==target,"MIXED_APPLY_SNAPSHOT_READBACK")
                replay(imp,code,fresh)
                check_inventory(E,extra,code,p,[(t,pin) for _,t,pin in paths.values()])
            for code,fresh in previous.items():replay(imp,code,fresh)
        result=dict(status="CAPITAL_MIXED_COMMITTED",journal_sha256=JOURNAL_SHA,stocks=14,snapshots=32,
            total_candidate_raw_rows=8738,capital_rows=1476,capital_added_keys=16,
            other_added_raw_rows=doc["other_added_raw_rows"],allowed_missing_variants=37,
            historical_files_preserved=264,pending_before=396,pending_after=382,
            ledger_before_sha256=M.LEDGER_SHA,ledger_after_sha256=A.sha_bytes(post),
            daily_plan_replay="25/25 PASS",formal_files_written=True,policy_installed=True,
            old_files_overwritten=False,qmt_cache_reads=0,qmt_download_calls=0,
            consumer_integration_verified=False,provider_publication_semantics_certified=False,
            earliest_consumer_date="2026-12-16")
        if live==post:verify()
        if receipt.exists():
            require(live==post and A.load(receipt)==result,"MIXED_APPLY_RECEIPT_DRIFT")
            print("CAPITAL_MIXED_APPLY="+json.dumps(result,sort_keys=True),flush=True);return 0
        if not apply:
            print("CAPITAL_MIXED_PREFLIGHT="+json.dumps(dict(status="PASS",stocks=14,snapshots=32,
                journal_sha256=JOURNAL_SHA,existing_targets=sum(t.exists() for _,_,paths,_ in plans.values()
                for _,t,_ in paths.values()),formal_files_written=False),sort_keys=True),flush=True);return 0
        A.check_tasks(module)
        require(not daily_priority_window() and datetime.now(E.L.UTC8).date().isoformat()==M.ASOF,
            "MIXED_APPLY_DATE_OR_WINDOW")
        for path,body in ((backup,before),(after,post),(deploy,old_imp)):A.atomic_new(path,body)
        A.atomic_new(module/GUARD,guard_bytes);A.replace_exact(module/IMPORTER,old_imp,new_imp)
        for code,(p,fresh,paths,marker) in plans.items():
            for table,(candidate,target,pin) in paths.items():
                A.atomic_new(target,candidate.read_bytes())
                require(F.sha(target)==p["staged_tables"][table]["sha256"],"MIXED_APPLY_COPY_SHA")
                if not pin.exists():E._pin_financial_snapshot(extra,code,table,M.ASOF,target)
                require(E._financial_snapshot_file(extra,code,table,M.ASOF)==target,"MIXED_APPLY_PIN")
            A.atomic_new(marker,P.encode(G.marker(extra,code,p)))
            print("CAPITAL_MIXED_STOCK_INSTALLED="+code,flush=True)
        verify()
        require(F.sha(journal)==JOURNAL_SHA,"MIXED_APPLY_FINAL_JOURNAL")
        A.replace_exact(ledger,before,post)
        require(ledger.read_bytes()==post and len(A.load(ledger)["pending"])==382,"MIXED_APPLY_LEDGER_READBACK")
        A.atomic_new(receipt,P.encode(result))
        print("CAPITAL_MIXED_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--journal-sha256",required=True);p.add_argument("--apply",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.apply,a.journal_sha256)
if __name__=="__main__":sys.exit(main())
