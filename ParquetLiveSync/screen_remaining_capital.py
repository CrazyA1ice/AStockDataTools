#!/usr/bin/env python3
"""Screen remaining unprobed Capital key conflicts in bounded cache-only groups.

One observation per group, all nine tables checked, private mixed-table
candidates staged immediately. No downloads, no retries, no production
mutation. Release the canonical writer lock between groups; stop before
the daily update window. Exact frozen ledger and date, not a rolling audit.
"""
from __future__ import annotations
import argparse,json,sys,subprocess
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from pathlib import Path
import financial_conflict_evidence_pilot as F
import financial_conflict_offline_preview as O
import screen_capital_extensions_grouped as Q
import stage_capital_extension_transaction as S
import stage_capital_mixed_tables as M
from recheck_exact_open_conflicts import daily_priority_window

ASOF=O.ASOF
LEDGER_SHA="7cbba2363a0b2c1d72fea81c31f6130d32073df0c6fbdefbdf54766ccbc5317c"
FORMAT="capital_remaining_screen_v1"
STAGE="capital-remaining-screen-20261215"
GROUP_SIZE=10
require=F.require

def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))

def unprobed(state,excluded):
    _,groups=F.D.summarize(state)
    pool=[c for c in groups.get("Capital",[]) if c not in excluded and
        F.D.capital_reason(state["pending"][c])=="REPORT_KEYS_ADDED_OR_REMOVED"]
    # Rotate exchange/prefix strata, rather than sampling only one prefix.
    buckets=defaultdict(list)
    for c in sorted(pool):buckets[(c[-2:],c[:3])].append(c)
    return [v[i] for i in range(max(map(len,buckets.values()),default=0))
            for _,v in sorted(buckets.items()) if i<len(v)]

def groups_for(state,excluded):
    pool=unprobed(state,excluded)
    return [sorted(pool[i:i+GROUP_SIZE]) for i in range(0,len(pool),GROUP_SIZE)]

def time_ok(E,*,start_group=False):
    now=datetime.now(E.L.UTC8)
    if now.date().isoformat()!=ASOF or daily_priority_window(now):return False
    # Do not start a two-minute worker close to the priority window.
    end=now+timedelta(minutes=5 if start_group else 1)
    return end.date()==now.date() and not daily_priority_window(end)

def selection(E,workspace,extra,ledger):
    import capital_mixed_table_guard as G
    import capital_extension_batch_guard as B
    mixed=workspace/M.STAGE;prior=workspace/B.STAGE
    for p in (mixed,prior,ledger,mixed/"apply-receipt.json",mixed/"ledger.before.json",
              prior/"ledger.before.json"):E._path_check(p)
    require(F.sha(ledger)==LEDGER_SHA
        and F.sha(mixed/"ledger.before.json")==M.LEDGER_SHA
        and F.sha(prior/"ledger.before.json")==M.PRIOR_LEDGER_SHA,"REMAINING_LEDGER_PIN")
    G.read_journal(workspace)
    completed=read(mixed/"apply-receipt.json")
    require(completed["status"]=="CAPITAL_MIXED_COMMITTED"
        and completed["journal_sha256"]==G.JOURNAL_SHA
        and completed["ledger_after_sha256"]==LEDGER_SHA
        and completed["daily_plan_replay"]=="25/25 PASS","REMAINING_PREVIOUS_COMMIT")
    state=read(ledger);prev=read(mixed/"ledger.before.json")
    for c in M.PINS:prev["pending"].pop(c)
    require(prev==state and state["root"]==str(extra.resolve()),"REMAINING_EXACT_LEDGER_DELTA")
    summary,_=F.D.summarize(state)
    require(summary["pending_total"]==382 and summary["reason_counts"]==
        {"SOURCE_HISTORY_CONFLICT":381,"CACHE_DECODE_ERROR":1}
        and summary["first_reported_conflict_table_counts"]==
        {"Capital":174,"Top10Holder":152,"Top10FlowHolder":48,"HolderNum":7}
        and summary["capital_reported_proof_counts"]==
        {"REPORT_KEYS_ADDED_OR_REMOVED":165,"BUSINESS_OR_DATE_FIELD_CHANGED":7,
         "HISTORICAL_BUSINESS_FIELD_REVISION":2},"REMAINING_LEDGER_SCOPE")
    previous_groups=Q.select(read(prior/"ledger.before.json"))
    for g,codes in enumerate(previous_groups,1):
        folder=workspace/B.SCREEN/("group-%02d"%g)
        rec=folder/"receipt.json";intent=folder/"intent.json"
        for p in (rec,intent):E._path_check(p)
        r=read(rec);binding=dict(format=Q.FORMAT,ledger_sha256=M.PRIOR_LEDGER_SHA,
            symbols=codes,qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
        require(F.sha(rec)==M.CAPTURE_PINS[g][0] and r["source_sha256"]==M.CAPTURE_PINS[g][1]
            and r["status"]=="CAPTURED" and all(r.get(k)==v for k,v in binding.items())
            and read(intent)==binding,"REMAINING_PRIOR_CAPTURE")
    excluded=set(sum(previous_groups,[]))|set(O.PINS)
    groups=groups_for(state,excluded)
    require(len(sum(groups,[]))==149 and len(groups)==15,"REMAINING_SELECTION_COUNT")
    return groups,summary

def worker(module,codes,output):
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_worker as W
    from xtquant import xtdata
    require(1<=len(codes)<=GROUP_SIZE and codes==sorted(set(codes))
        and all(E.valid_code(c)==c for c in codes),"REMAINING_WORKER_SCOPE")
    try:
        W.collect(F.ExplicitTables(xtdata,E.FIN_TABLES),codes,output,mode="cache",
            progress=lambda _:None)
    except UnicodeDecodeError:return 85
    except Exception as exc:
        print("REMAINING_WORKER_ERROR="+type(exc).__name__,flush=True);return 86
    return 0

def write_once(path,doc):
    if path.exists():
        require(read(path)==doc,"REMAINING_ARTIFACT_DRIFT")
    else:F.write_new(path,doc)

def capture(E,module,folder,codes,ledger):
    intent=folder/"intent.json";receipt=folder/"capture.json";source=folder/"source.json"
    for p in (folder,intent,receipt,source):E._path_check(p)
    folder.mkdir(exist_ok=True)
    binding=dict(format=FORMAT,observation_asof=ASOF,ledger_sha256=LEDGER_SHA,
        symbols=codes,qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
    launched=0
    if receipt.exists():
        r=read(receipt)
        require(all(r.get(k)==v for k,v in binding.items()) and intent.is_file()
            and read(intent)==binding and r["source_sha256"]==(F.sha(source) if source.exists() else None),
            "REMAINING_CAPTURE_DRIFT")
    else:
        if intent.exists():
            require(read(intent)==binding,"REMAINING_INTENT_DRIFT")
            status="INTERRUPTED_UNVERIFIED"
        else:
            require(not source.exists(),"REMAINING_UNBOUND_SOURCE")
            F.write_new(intent,binding)
            launched=1
            try:
                p=subprocess.run([sys.executable,"-u","-B",str(Path(__file__).resolve()),
                    "--module",str(module),"--worker",",".join(codes),"--output",str(source)],
                    timeout=120,check=False)
                status={0:"CAPTURED",85:"CACHE_DECODE_ERROR"}.get(p.returncode,"WORKER_UNVERIFIED")
                if status=="CAPTURED":Q.validate_source(source,codes,E.FIN_TABLES)
            except (subprocess.TimeoutExpired,ValueError,OSError,KeyError,TypeError):
                status="WORKER_UNVERIFIED"
        require(F.sha(ledger)==LEDGER_SHA,"REMAINING_LEDGER_DRIFT")
        r=dict(**binding,status=status,source_sha256=F.sha(source) if source.exists() else None,
            worker_launch_recorded=bool(launched) if status!="INTERRUPTED_UNVERIFIED" else None)
        F.write_new(receipt,r)
    if r["status"]!="CAPTURED":return r,{},[],launched
    present,missing=Q.validate_source(source,codes,E.FIN_TABLES)
    return r,present,missing,launched

def inspect(I,E,extra,code,fresh):
    """Read each selected historical union once; avoid redundant disk scans."""
    results={};baselines={};current={}
    for table in E.FIN_TABLES:
        day,saved=I._prior_rows(extra,code,table);saved=saved or Counter()
        cur=I._rows(fresh[table]);current[table]=cur;baselines[table]=(day,saved)
        diff=F.D.difference(saved,cur);diff.pop("examples",None)
        diff["latest_saved_asof"]=day;results[table]=diff
    info=Q.classify(results,baselines["Capital"][1],fresh["Capital"],ASOF)
    return info,results,baselines,current

def candidate_status(info,baselines,results):
    if any(d is not None and d>ASOF for d,_ in baselines.values()):
        return "FUTURE_BASELINE_BLOCKED"
    if info["status"] not in ("PRIVATE_EXTENSION_CANDIDATE","CAPITAL_EXTENSION_OTHER_ADDITIONS_REVIEW"):
        return info["status"]
    tables={"Capital",*info["other_table_additions"]}
    if baselines["Capital"][0] is None or any(
        baselines[t][0] is not None and baselines[t][0]>=ASOF for t in tables):
        return "SAME_DAY_OR_MISSING_BASELINE_BLOCKED"
    return "PRIVATE_MIXED_CANDIDATE" if info["other_table_additions"] else "PRIVATE_CAPITAL_CANDIDATE"

def stage_stock(E,I,extra,folder,code,fresh,source_sha,capture_sha):
    receipt=folder/"receipt.json"
    E._path_check(receipt)
    binding=dict(format=FORMAT,symbol=code,observation_asof=ASOF,ledger_sha256=LEDGER_SHA,
        source_sha256=source_sha,capture_receipt_sha256=capture_sha,
        qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
    folder.mkdir(exist_ok=True)
    if receipt.exists():
        d=read(receipt)
        require(all(d.get(k)==v for k,v in binding.items()),"REMAINING_STOCK_RECEIPT")
        for table,t in d.get("staged_tables",{}).items():
            path=folder/table/t["filename"];E._path_check(path)
            require(F.sha(path)==t["sha256"],"REMAINING_EXISTING_CANDIDATE")
    else:
        inventory=O.old_inventory(E,extra,code,E.FIN_TABLES)
        info,checks,base,current=inspect(I,E,extra,code,fresh)
        status=candidate_status(info,base,checks)
        d=dict(**binding,classification=info,status=status,nine_table_checks=checks,
            old_inventory_sha256=O.digest(inventory),historical_files=len(inventory))
        if status=="BLOCKED_ADDED_DATE_EVIDENCE":
            d["date_profile"]=M.date_profile(base["Capital"][1],fresh["Capital"],ASOF)
        if status in ("PRIVATE_CAPITAL_CANDIDATE","PRIVATE_MIXED_CANDIDATE"):
            old=base["Capital"][1]
            policy=S.prepare_allowance(old,fresh["Capital"],I._rows,ASOF)
            try:
                replay=S.replay_allowance(policy,old|current["Capital"],fresh["Capital"],I._rows,ASOF)
            except ValueError as exc:
                if str(exc)!="EXTENSION_DUPLICATE_REPORT_KEY":raise
                d["status"]="AMBIGUOUS_CALENDAR_KEY_BLOCKED"
            else:
                _,counts=S.consumer_rows(fresh["Capital"],ASOF)
                if counts["ambiguous_report_rows"]:
                    d["status"]="AMBIGUOUS_CALENDAR_KEY_BLOCKED"
                else:
                    # All eight other tables must preserve the full multiset.
                    reports={t:M.strict_delta(saved,current[t],day,info["other_table_additions"].get(t,0))
                        for t,(day,saved) in base.items() if t!="Capital"}
                    # No other-table field waiver; stage each changed table.
                    staged={t:M.stage_table(E,extra,folder,code,t,fresh[t])
                        for t in ("Capital",*sorted(info["other_table_additions"]))}
                    d.update(policy=policy,policy_sha256=O.digest(policy),replay=replay,
                        strict_other_tables=reports,staged_tables=staged,capital_private_query=counts,
                        old_inventory=inventory,earliest_consumer_date="2026-12-16",
                        provider_publication_semantics_certified=False)
        require(O.old_inventory(E,extra,code,E.FIN_TABLES)==inventory,"REMAINING_HISTORY_DRIFT")
        F.write_new(receipt,d)
    return dict(symbol=code,status=d["status"],receipt_sha256=F.sha(receipt),
        conflicting_tables=d["classification"]["conflicting_tables"],
        other_table_additions=d["classification"]["other_table_additions"],
        capital_preview=d["classification"].get("capital_preview"),
        snapshots={t:{k:v[k] for k in ("filename","sha256","rows")} for t,v in d.get("staged_tables",{}).items()},
        allowed_missing_variants=len(d.get("policy",{}).get("allowed_missing",[])))

def run(root,module,max_groups):
    if daily_priority_window():return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,
        "REMAINING_PRODUCTION_SCOPE")
    ledger=workspace/"financial-cache-progress.json";out=workspace/STAGE
    for p in (ledger,out):E._path_check(p)
    with E.LIVE.exclusive_writer():
        groups,summary=selection(E,workspace,extra,ledger)
        out.mkdir(exist_ok=True)
        plan=dict(format=FORMAT,observation_asof=ASOF,ledger_sha256=LEDGER_SHA,
            groups=groups,selected=len(sum(groups,[])),previous_repair_count=25,
            qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
        path=out/"plan.json";E._path_check(path);write_once(path,plan)
    print("CAPITAL_REMAINING_PLAN="+json.dumps(dict(selected=plan["selected"],groups=len(groups),
        group_size=GROUP_SIZE,ledger_sha256=LEDGER_SHA,plan_sha256=F.sha(path),
        pending_summary=summary,qmt_download_calls=0),sort_keys=True),flush=True)
    outcomes={};captures={};launches=0;processed=0;finished=0
    for g,codes in enumerate(groups,1):
        folder=out/("group-%02d"%g);done=folder/"summary.json"
        E._path_check(done)
        if not done.exists() and (processed>=max_groups or not time_ok(E,start_group=True)):break
        with E.LIVE.exclusive_writer():
            require(F.sha(ledger)==LEDGER_SHA,"REMAINING_LEDGER_DRIFT")
            if done.exists():
                doc=read(done)
                require(doc["format"]==FORMAT and doc["ledger_sha256"]==LEDGER_SHA
                    and doc["symbols"]==codes and F.sha(folder/"capture.json")==doc["capture_sha256"],
                    "REMAINING_COMPLETED_GROUP_DRIFT")
                cap=read(folder/"capture.json");source=folder/"source.json"
                require(cap["source_sha256"]==(F.sha(source) if source.exists() else None),
                    "REMAINING_COMPLETED_SOURCE_DRIFT")
                for code,row in doc["outcomes"].items():
                    require(code in codes and row["symbol"]==code,"REMAINING_COMPLETED_SYMBOL")
                    if "receipt_sha256" in row:
                        require(F.sha(folder/code/"receipt.json")==row["receipt_sha256"],
                            "REMAINING_COMPLETED_RECEIPT_DRIFT")
                        for table,t in row["snapshots"].items():
                            require(F.sha(folder/code/table/t["filename"])==t["sha256"],
                                "REMAINING_COMPLETED_CANDIDATE_DRIFT")
                require(set(doc["outcomes"])==set(codes),"REMAINING_COMPLETED_COVERAGE")
                group_out=doc["outcomes"]
            else:
                if not time_ok(E,start_group=True):break
                cap,present,missing,launched=capture(E,module,folder,codes,ledger)
                launches+=launched;processed+=1
                group_out={}
                for code in codes:
                    if not time_ok(E):break
                    if code not in present:
                        group_out[code]=dict(symbol=code,status="NO_CACHE" if code in missing else cap["status"])
                    else:
                        group_out[code]=stage_stock(E,I,extra,folder/code,code,present[code],
                            cap["source_sha256"],F.sha(folder/"capture.json"))
                    print("CAPITAL_REMAINING_STOCK="+json.dumps(group_out[code],sort_keys=True),flush=True)
                require(F.sha(ledger)==LEDGER_SHA,"REMAINING_LEDGER_DRIFT")
                if set(group_out)!=set(codes):
                    outcomes.update(group_out)
                    break
                doc=dict(format=FORMAT,ledger_sha256=LEDGER_SHA,symbols=codes,
                    capture_sha256=F.sha(folder/"capture.json"),outcomes=group_out)
                write_once(done,doc)
            outcomes.update(group_out);captures[g]=cap["status"];finished+=1
        # Lock released between groups, so no prolonged lock during daily job.
        print("CAPITAL_REMAINING_GROUP="+json.dumps(dict(group=g,completed=len(group_out),
            capture_status=cap["status"],summary_sha256=F.sha(done)),sort_keys=True),flush=True)
    counts=Counter(r["status"] for r in outcomes.values())
    snapshots=Counter();added=Counter()
    for r in outcomes.values():
        snapshots.update(r.get("snapshots",{}).keys())
        if r.get("snapshots"):
            added.update(r["other_table_additions"])
            added["Capital"]+=r["capital_preview"]["proof"]["added_keys"]
    result=dict(format=FORMAT,selected=149,completed=len(outcomes),groups_completed=finished,
        groups_total=len(groups),status_counts=dict(counts),group_capture_counts=dict(Counter(captures.values())),
        new_worker_launches_this_run=launches,maximum_total_cache_requests=15,
        snapshots_by_table=dict(snapshots),added_raw_rows_or_capital_keys=dict(added),
        private_candidate_raw_rows=sum(t["rows"] for r in outcomes.values() for t in r.get("snapshots",{}).values()),
        allowed_missing_variants=sum(r.get("allowed_missing_variants",0) for r in outcomes.values()),
        ledger_sha256=LEDGER_SHA,private_evidence_dir=str(out),qmt_download_calls=0,
        formal_files_written=False,pending_modified=False,admission_authorized=False)
    if finished==len(groups):
        final=out/"summary.json";E._path_check(final)
        # Stable manifest: invocation-specific launch count is not part of pin.
        write_once(final,dict(**{k:v for k,v in result.items() if k!="new_worker_launches_this_run"},
            groups={str(g):F.sha(out/("group-%02d"%g)/"summary.json") for g in captures}))
        result["summary_sha256"]=F.sha(final)
    print("CAPITAL_REMAINING_SCREEN="+json.dumps(result,sort_keys=True),flush=True)
    return 0 if finished==len(groups) else 75

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--max-groups",type=int,default=15)
    p.add_argument("--worker");p.add_argument("--output",type=Path)
    a=p.parse_args()
    if a.worker:
        require(a.root is None and a.output is not None,"REMAINING_WORKER_ARGS")
        return worker(a.module,a.worker.split(","),a.output)
    require(a.root is not None and a.output is None and 1<=a.max_groups<=15,"REMAINING_ARGS")
    return run(a.root,a.module,a.max_groups)
if __name__=="__main__":sys.exit(main())
