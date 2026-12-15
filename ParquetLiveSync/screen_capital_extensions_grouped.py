#!/usr/bin/env python3
"""Bounded grouped Capital extension screening after the first formal repair.

Reuses 11 earlier sealed observations; reads at most 40 NEW stocks in four
cache-only requests. Private candidates only. No SDK downloads, retries,
production policy changes or pending release.
"""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
from datetime import datetime
import json,subprocess,sys
from pathlib import Path
import financial_conflict_evidence_pilot as F
import financial_conflict_offline_preview as O
import stage_capital_extension_transaction as S
from recheck_exact_open_conflicts import daily_priority_window

LEDGER_SHA="8c7b837e3010266034801942e1179f63ac0568109212b5560d10b410a6a1e6f8"
FORMAT="capital_extension_grouped_screen_v1"
LIMIT=40
GROUP_SIZE=10
require=F.require

def select(state):
    summary,groups=F.D.summarize(state)
    require(summary["pending_total"]==406 and summary["reason_counts"]==
        {"SOURCE_HISTORY_CONFLICT":405,"CACHE_DECODE_ERROR":1}
        and summary["first_reported_conflict_table_counts"]==
        {"Capital":198,"Top10Holder":152,"Top10FlowHolder":48,"HolderNum":7}
        and summary["capital_reported_proof_counts"]==
        {"REPORT_KEYS_ADDED_OR_REMOVED":189,"BUSINESS_OR_DATE_FIELD_CHANGED":7,
         "HISTORICAL_BUSINESS_FIELD_REVISION":2}
        and O.TARGET not in state["pending"],"GROUPED_LEDGER_SCOPE")
    pool=[c for c in groups["Capital"] if
        F.D.capital_reason(state["pending"][c])=="REPORT_KEYS_ADDED_OR_REMOVED"
        and c not in O.PINS]
    # Deterministic prefix/exchange diversity without asserting board membership.
    buckets=defaultdict(list)
    for c in sorted(pool):buckets[(c[-2:],c[:3])].append(c)
    ordered=[]
    for i in range(max(map(len,buckets.values()),default=0)):
        ordered.extend(v[i] for _,v in sorted(buckets.items()) if i<len(v))
    selected=ordered[:LIMIT]
    require(len(selected)==LIMIT and len(set(selected))==LIMIT,"GROUPED_SELECTION")
    return [sorted(selected[i:i+GROUP_SIZE]) for i in range(0,LIMIT,GROUP_SIZE)]

def validate_source(path,codes,tables):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<=256*1024*1024,
        "GROUPED_SOURCE_FILE")
    d=json.loads(path.read_text(encoding="utf-8"))
    require(d.get("format")=="qmt_financial_cache_batch_v1" and d.get("mode")=="cache"
        and d.get("symbols")==codes and d.get("refresh_start")==d.get("refresh_end")=="",
        "GROUPED_SOURCE_ENVELOPE")
    present=d["records"];missing=d["missing_symbols"];counts=d["row_counts"]
    require(isinstance(present,dict) and isinstance(missing,list)
        and len(missing)==len(set(missing)) and set(present)|set(missing)==set(codes)
        and not set(present)&set(missing),"GROUPED_SOURCE_COVERAGE")
    # Legacy worker emits row_counts for all-empty groups too.
    require(isinstance(counts,dict) and set(present)<=set(counts)<=set(codes),
        "GROUPED_SOURCE_COUNTS_SCOPE")
    for code,group in present.items():
        require(isinstance(group,dict) and set(group)==set(tables),"GROUPED_NINE_TABLES")
        require(all(isinstance(v,list) and len(v)<=100000 and all(
            isinstance(r,dict) and isinstance(r.get("_index"),str) for r in v)
            for v in group.values()),"GROUPED_ROWS")
        require(counts[code]=={k:len(v) for k,v in group.items()} and any(map(len,group.values())),
            "GROUPED_SOURCE_COUNTS")
    for code in set(counts)&set(missing):
        require(counts[code]=={k:0 for k in tables},"GROUPED_MISSING_COUNTS")
    return present,missing

def worker(module,codes,output):
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_worker as W
    from xtquant import xtdata
    require(len(codes)==GROUP_SIZE and codes==sorted(set(codes))
        and all(E.valid_code(c)==c for c in codes),"GROUPED_WORKER_SCOPE")
    try:
        W.collect(F.ExplicitTables(xtdata,E.FIN_TABLES),codes,output,mode="cache",
            progress=lambda _:None)
    except UnicodeDecodeError:return 85
    except Exception as exc:
        print("GROUPED_CACHE_WORKER_ERROR="+type(exc).__name__,flush=True);return 86
    return 0

def classify(results,saved,fresh,asof):
    conflicts=sorted(k for k,v in results.items() if v["removed_or_revised"])
    additions={k:v["new_or_revised"] for k,v in results.items()
        if k!="Capital" and v["new_or_revised"]}
    out=dict(conflicting_tables=conflicts,other_table_additions=additions)
    if not conflicts:return dict(**out,status="STRICT_NO_HISTORY_LOSS_REVIEW_ONLY")
    if conflicts!=["Capital"]:return dict(**out,status="OTHER_TABLE_CONFLICT_BLOCKED")
    preview=O.extension_preview(saved,fresh,asof)
    out["capital_preview"]=preview
    if preview["status"]!="PRIVATE_VERSION_PREVIEW_ELIGIBLE":
        return dict(**out,status=preview["status"])
    if additions:return dict(**out,status="CAPITAL_EXTENSION_OTHER_ADDITIONS_REVIEW")
    return dict(**out,status="PRIVATE_EXTENSION_CANDIDATE")

def capture(E,module,folder,codes,ledger):
    intent=folder/"intent.json";receipt=folder/"receipt.json";source=folder/"source.json"
    for p in (folder,intent,receipt,source):E._path_check(p)
    folder.mkdir(exist_ok=True)
    binding=dict(format=FORMAT,ledger_sha256=LEDGER_SHA,symbols=codes,
        qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
    if receipt.exists():
        r=json.loads(receipt.read_text(encoding="utf-8"))
        require(all(r.get(k)==v for k,v in binding.items()) and
            r.get("source_sha256")== (F.sha(source) if source.exists() else None),
            "GROUPED_CAPTURE_RECEIPT")
        require(intent.is_file() and json.loads(intent.read_text(encoding="utf-8"))==binding,
            "GROUPED_CAPTURE_INTENT")
    else:
        if intent.exists():
            require(json.loads(intent.read_text(encoding="utf-8"))==binding,"GROUPED_CAPTURE_INTENT")
            status="INTERRUPTED_UNVERIFIED"
        else:
            require(not source.exists(),"GROUPED_UNBOUND_SOURCE")
            F.write_new(intent,binding)
            try:
                p=subprocess.run([sys.executable,"-u","-B",str(Path(__file__).resolve()),
                    "--module",str(module),"--worker",",".join(codes),"--output",str(source)],
                    timeout=120,check=False)
                status={0:"CAPTURED",85:"CACHE_DECODE_ERROR"}.get(p.returncode,"WORKER_UNVERIFIED")
                if status=="CAPTURED":validate_source(source,codes,E.FIN_TABLES)
            except (subprocess.TimeoutExpired,ValueError,OSError,KeyError,TypeError):
                status="WORKER_UNVERIFIED"
        require(F.sha(ledger)==LEDGER_SHA,"GROUPED_LEDGER_CHANGED")
        r=dict(**binding,status=status,source_sha256=F.sha(source) if source.exists() else None)
        F.write_new(receipt,r)
    if r["status"]!="CAPTURED":return r,{},[]
    present,missing=validate_source(source,codes,E.FIN_TABLES)
    return r,present,missing

def stage_stock(E,I,extra,folder,code,fresh,source_sha,receipt_sha):
    # Recompute all nine tables; never convert a projected match into
    # authorization. Only an extension with all other tables EXACT is staged.
    inventory=O.old_inventory(E,extra,code,E.FIN_TABLES)
    results=F.compare(I,E,extra,code,fresh)
    old,saved=I._prior_rows(extra,code,"Capital");saved=saved or Counter()
    info=classify(results,saved,fresh["Capital"],O.ASOF)
    # No snapshot from a newer date or same-day second Capital version.
    if any(v["latest_saved_asof"] is not None and v["latest_saved_asof"]>O.ASOF
           for v in results.values()):
        info["status"]="FUTURE_BASELINE_BLOCKED"
    if info["status"]=="PRIVATE_EXTENSION_CANDIDATE" and (
            old is None or old>=O.ASOF):
        info["status"]="SAME_DAY_OR_MISSING_BASELINE_BLOCKED"
    d=dict(format=FORMAT,symbol=code,observation_asof=O.ASOF,
        ledger_sha256=LEDGER_SHA,source_sha256=source_sha,capture_receipt_sha256=receipt_sha,
        classification=info,nine_table_checks=results,old_inventory_sha256=O.digest(inventory),
        historical_files=len(inventory),formal_files_written=False,admission_authorized=False,
        qmt_download_calls=0)
    E._path_check(folder);folder.mkdir(exist_ok=True)
    if info["status"]=="PRIVATE_EXTENSION_CANDIDATE":
        policy=S.prepare_allowance(saved,fresh["Capital"],I._rows,O.ASOF)
        replay=S.replay_allowance(policy,saved,fresh["Capital"],I._rows,O.ASOF)
        arrow=E.snapshot_table(O.ASOF,code,"Capital",fresh["Capital"])
        name=E._snapshot_path(extra,"financial/Capital/"+code,O.ASOF,arrow).name
        path=folder/name;part=folder/(name+".part")
        for p in (path,part):E._path_check(p)
        if not path.exists():
            import pyarrow.parquet as pq
            require(not part.exists(),"GROUPED_PRIVATE_INTERRUPTED")
            pq.write_table(arrow,part,compression="zstd")
            require(E._read_closed_parquet(part).equals(arrow,check_metadata=False),"GROUPED_PRIVATE_ROUNDTRIP")
            part.rename(path)
        require(E._read_closed_parquet(path).equals(arrow,check_metadata=False),"GROUPED_PRIVATE_VALUES")
        d.update(candidate_filename=name,candidate_sha256=E.L.hash_file(path),
            policy=policy,policy_sha256=O.digest(policy),replay=replay,
            earliest_consumer_date="2026-12-16",old_inventory=inventory)
    require(O.old_inventory(E,extra,code,E.FIN_TABLES)==inventory,"GROUPED_HISTORY_DRIFT")
    path=folder/"receipt.json";E._path_check(path)
    if path.exists():require(json.loads(path.read_text(encoding="utf-8"))==d,"GROUPED_STOCK_RECEIPT_DRIFT")
    else:F.write_new(path,d)
    return dict(symbol=code,status=info["status"],conflicting_tables=info["conflicting_tables"],
        capital_diagnosis=results["Capital"].get("capital_extension_diagnosis"),
        other_table_additions=info["other_table_additions"],
        candidate_sha256=d.get("candidate_sha256"),receipt_sha256=F.sha(path))

def run(root,module):
    if daily_priority_window():return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    import capital_extension_daily_guard as G
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and Path(G.__file__).resolve()==module/"capital_extension_daily_guard.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,
        "GROUPED_PRODUCTION_SCOPE")
    ledger=workspace/"financial-cache-progress.json"
    source_dir=workspace/"financial-conflict-pilot-20261215"
    out=workspace/"capital-extension-grouped-screen-20261215"
    for p in (ledger,source_dir,out):E._path_check(p)
    def can_read():
        return not daily_priority_window() and datetime.now(E.L.UTC8).date().isoformat()==O.ASOF
    with E.LIVE.exclusive_writer():
        require(F.sha(ledger)==LEDGER_SHA,"GROUPED_LEDGER_PIN")
        state=json.loads(ledger.read_text(encoding="utf-8-sig"))
        require(state.get("root")==str(extra.resolve()),"GROUPED_ROOT")
        groups=select(state)
        # First verify the successful installed repair with its sealed source,
        # not the QMT SDK. This is a daily planner replay, not a daily download.
        _,fresh=O.read_evidence(source_dir,O.TARGET,E.FIN_TABLES)
        plan,staged=I._plan_symbol(extra,O.TARGET,O.ASOF,fresh,
            capital_approved_symbol=O.TARGET,capital_extension_workspace=workspace)
        require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
            "GROUPED_FIRST_REPAIR_REPLAY")
        # Reuse prior 11 evidence receipts; counts by changed field only.
        changes=defaultdict(Counter);old_conflicts=Counter()
        for code in O.PINS:
            if code==O.TARGET:continue
            rec,fresh=O.read_evidence(source_dir,code,E.FIN_TABLES)
            results=F.compare(I,E,extra,code,fresh)
            require(results==rec["tables"],"GROUPED_PREVIOUS_EVIDENCE_DRIFT")
            for table,diff in results.items():
                if diff["removed_or_revised"]:
                    old_conflicts[table]+=1
                    changes[table].update(diff["changed_field_counts"])
        print("FINANCIAL_EXISTING_EVIDENCE="+json.dumps(dict(reused=11,
            conflicting_table_counts=dict(old_conflicts),
            one_field_pair_counts={k:dict(v) for k,v in changes.items()},
            semantic_equivalence_certified=False,qmt_cache_reads=0),sort_keys=True),flush=True)
        out.mkdir(exist_ok=True)
        outcomes={};capture_counts=Counter();groups_completed=0
        for index,codes in enumerate(groups,1):
            if not can_read():break
            require(F.sha(ledger)==LEDGER_SHA,"GROUPED_LEDGER_CHANGED")
            folder=out/("group-%02d"%index)
            r,present,missing=capture(E,module,folder,codes,ledger)
            capture_counts[r["status"]]+=1
            for code in codes:
                if code not in present:
                    outcomes[code]=dict(symbol=code,status="NO_CACHE" if code in missing else r["status"])
                else:
                    outcomes[code]=stage_stock(E,I,extra,folder/code,code,present[code],
                        r["source_sha256"],F.sha(folder/"receipt.json"))
                print("CAPITAL_GROUPED_STOCK="+json.dumps(outcomes[code],sort_keys=True),flush=True)
            groups_completed+=1
            require(F.sha(ledger)==LEDGER_SHA,"GROUPED_LEDGER_CHANGED")
        counts=Counter(v["status"] for v in outcomes.values())
        result=dict(format=FORMAT,selected=LIMIT,groups_completed=groups_completed,
            groups_total=len(groups),completed=len(outcomes),status_counts=dict(counts),
            group_capture_counts=dict(capture_counts),first_repair_daily_plan_replay="PASS",
            reused_previous_samples=11,ledger_sha256=LEDGER_SHA,
            private_evidence_dir=str(out),qmt_cache_request_budget=4,
            qmt_download_calls=0,formal_files_written=False,pending_modified=False,
            admission_authorized=False)
        print("CAPITAL_GROUPED_SCREEN="+json.dumps(result,sort_keys=True),flush=True)
        return 0 if groups_completed==len(groups) else 75

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--worker");p.add_argument("--output",type=Path)
    a=p.parse_args()
    if a.worker:
        require(a.root is None and a.output is not None,"GROUPED_WORKER_ARGS")
        return worker(a.module,a.worker.split(","),a.output)
    require(a.root is not None and a.output is None,"GROUPED_ARGS")
    return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
