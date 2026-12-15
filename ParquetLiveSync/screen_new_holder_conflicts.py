#!/usr/bin/env python3
"""Bounded new holder-conflict cache screening, using the live ledger.

Private evidence only. One cache request per group; no download or automatic
retry. Actual observation date, not the date of the original Capital repair.
The frozen 297-stock cohort is a selection boundary, not a live ledger claim.
"""
from __future__ import annotations
import argparse,json,subprocess,sys,re
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from pathlib import Path
import consolidate_financial_remaining_evidence as C
import financial_conflict_evidence_pilot as F
import financial_conflict_offline_preview as O
import screen_capital_extensions_grouped as Q
import screen_remaining_capital as R
from recheck_exact_open_conflicts import daily_priority_window

FORMAT="holder_conflict_capture_v1"
TABLES=("Top10Holder","Top10FlowHolder","HolderNum")
GROUP_SIZE=10
require=F.require

def time_ok(now,minutes=5):
    end=now+timedelta(minutes=minutes)
    return now.date()==end.date() and not daily_priority_window(now) and not daily_priority_window(end)

def select(frozen,live,known,attempted):
    _,groups=F.D.summarize(live)
    allowed=set(C.selection(frozen,known))-set(attempted)
    buckets=defaultdict(list)
    for table in TABLES:
        for code in sorted(groups.get(table,[])):
            if code in allowed:buckets[(table,code[-2:],code[:3])].append(code)
    # Rotate tables/prefixes so early groups cover all holder-table classes.
    order=[v[i] for i in range(max(map(len,buckets.values()),default=0))
        for _,v in sorted(buckets.items()) if i<len(v)]
    return [sorted(order[i:i+GROUP_SIZE]) for i in range(0,len(order),GROUP_SIZE)]

def read(p):return C.read(p)

def prior_attempts(base,current):
    out=set()
    for session in sorted(base.iterdir()):
        if session==current:continue
        require(session.is_dir() and not session.is_symlink()
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}-[0-9a-f]{64}",session.name),"HOLDER_SESSION_PATH")
        plan=read(session/"plan.json")
        require(plan["format"]==FORMAT and session.name==plan["asof"]+"-"+plan["ledger_sha256"],
            "HOLDER_PRIOR_PLAN")
        for i,codes in enumerate(plan["groups"],1):
            p=session/("group-%02d"%i)/"intent.json"
            if not p.exists():continue
            d=read(p)
            require(d==binding(plan,i,codes),"HOLDER_PRIOR_INTENT")
            out.update(codes)
    return out

def binding(plan,i,codes):
    return dict(format=FORMAT,asof=plan["asof"],ledger_sha256=plan["ledger_sha256"],
        group=i,symbols=codes,qmt_download_calls=0,formal_files_written=False,admission_authorized=False)

def capture(E,module,folder,plan,i,codes,ledger):
    folder.mkdir(exist_ok=True);intent=folder/"intent.json";rec=folder/"capture.json";source=folder/"source.json"
    for p in (folder,intent,rec,source):E._path_check(p)
    bind=binding(plan,i,codes);launched=0
    if rec.exists():
        d=read(rec)
        require(read(intent)==bind and all(d.get(k)==v for k,v in bind.items())
            and d["source_sha256"]==(F.sha(source) if source.exists() else None),"HOLDER_CAPTURE_DRIFT")
    else:
        if intent.exists():
            require(read(intent)==bind,"HOLDER_INTENT_DRIFT");status="INTERRUPTED_UNVERIFIED"
        else:
            require(not source.exists(),"HOLDER_UNBOUND_SOURCE")
            F.write_new(intent,bind);launched=1
            try:
                worker=Path(__file__).resolve().with_name("screen_remaining_capital.py")
                p=subprocess.run([sys.executable,"-u","-B",str(worker),"--module",str(module),
                    "--worker",",".join(codes),"--output",str(source)],timeout=120,check=False)
                status={0:"CAPTURED",85:"CACHE_DECODE_ERROR"}.get(p.returncode,"WORKER_UNVERIFIED")
                if status=="CAPTURED":Q.validate_source(source,codes,E.FIN_TABLES)
            except (subprocess.TimeoutExpired,ValueError,OSError,KeyError,TypeError):
                status="WORKER_UNVERIFIED"
        require(F.sha(ledger)==plan["ledger_sha256"],"HOLDER_LEDGER_DRIFT")
        d=dict(**bind,status=status,source_sha256=F.sha(source) if source.exists() else None)
        F.write_new(rec,d)
    if d["status"]!="CAPTURED":return d,{},[],launched
    present,missing=Q.validate_source(source,codes,E.FIN_TABLES)
    return d,present,missing,launched

def classify(checks,asof):
    conflicts=sorted(t for t,v in checks.items() if v["removed_or_revised"])
    adds={t:v["new_or_revised"] for t,v in checks.items() if v["new_or_revised"]}
    if any(v["latest_saved_asof"] is not None and v["latest_saved_asof"]>asof for v in checks.values()):
        status="FUTURE_BASELINE_BLOCKED"
    elif not conflicts:
        status=("SAME_DAY_VERSION_BLOCKED" if any(checks[t]["latest_saved_asof"]==asof for t in adds)
            else "STRICT_ADDITION_CANDIDATE" if adds else "STRICT_UNCHANGED_CANDIDATE")
    elif all(t in ("Top10Holder","Top10FlowHolder") for t in conflicts) and all(
            checks[t]["changed_field_counts"]=={"type":checks[t]["removed_or_revised"]} for t in conflicts):
        status="TYPE_ONLY_PAIR_REVIEW"
    elif conflicts==["HolderNum"] and checks["HolderNum"]["changed_field_counts"]=={
            "declareDate":checks["HolderNum"]["removed_or_revised"]}:
        status="DECLARE_DATE_PAIR_REVIEW"
    else:status="OTHER_HISTORY_CONFLICT"
    return dict(status=status,conflicting_tables=conflicts,raw_additions=adds)

def stage(E,extra,folder,code,table,records,asof):
    import pyarrow.parquet as pq
    arrow=E.snapshot_table(asof,code,table,records)
    require(arrow.schema==E.RAW_SCHEMA and arrow.num_rows==len(records)>0,"HOLDER_ARROW")
    target=E._snapshot_path(extra,"financial/"+table+"/"+code,asof,arrow)
    pin=E._financial_active_path(extra,code,table,asof)
    private=folder/table/target.name;part=private.with_name(private.name+".part")
    for p in (target,pin,private,part):E._path_check(p)
    require(not target.exists() and not pin.exists()
        and E._financial_snapshot_file(extra,code,table,asof) is None,"HOLDER_TARGET_EXISTS")
    private.parent.mkdir(parents=True,exist_ok=True)
    if not private.exists():
        require(not part.exists(),"HOLDER_PARTIAL_PRIVATE")
        pq.write_table(arrow,part,compression="zstd")
        require(E._read_closed_parquet(part).equals(arrow,check_metadata=False),"HOLDER_ROUNDTRIP")
        part.rename(private)
    require(E._read_closed_parquet(private).equals(arrow,check_metadata=False),"HOLDER_PRIVATE_VALUES")
    return dict(filename=private.name,sha256=F.sha(private),rows=arrow.num_rows,
        target=str(target),pin=str(pin),raw_archive_only=True)

def inspect(E,I,extra,folder,code,fresh,plan,cap_sha,source_sha):
    path=folder/"receipt.json";E._path_check(path);folder.mkdir(exist_ok=True)
    bind=dict(format=FORMAT,symbol=code,asof=plan["asof"],ledger_sha256=plan["ledger_sha256"],
        capture_sha256=cap_sha,source_sha256=source_sha,qmt_download_calls=0,
        formal_files_written=False,admission_authorized=False)
    if path.exists():
        d=read(path);require(all(d.get(k)==v for k,v in bind.items()),"HOLDER_RECEIPT_DRIFT")
        for t,v in d["snapshots"].items():
            p=folder/t/v["filename"];E._path_check(p)
            require(F.sha(p)==v["sha256"],"HOLDER_SNAPSHOT_DRIFT")
    else:
        inventory=O.old_inventory(E,extra,code,E.FIN_TABLES)
        checks=F.compare(I,E,extra,code,fresh);info=classify(checks,plan["asof"])
        snapshots={}
        if info["status"]=="STRICT_ADDITION_CANDIDATE":
            snapshots={t:stage(E,extra,folder,code,t,fresh[t],plan["asof"]) for t in info["raw_additions"]}
        require(O.old_inventory(E,extra,code,E.FIN_TABLES)==inventory,"HOLDER_HISTORY_DRIFT")
        d=dict(**bind,classification=info,nine_table_checks=checks,
            old_inventory=inventory,old_inventory_sha256=O.digest(inventory),snapshots=snapshots,
            provider_publication_semantics_certified=False)
        F.write_new(path,d)
    return dict(symbol=code,receipt_sha256=F.sha(path),**d["classification"],
        snapshots={t:{k:v[k] for k in ("filename","sha256","rows")} for t,v in d["snapshots"].items()},
        changed_field_counts={t:v["changed_field_counts"] for t,v in d["nine_table_checks"].items()
            if v["removed_or_revised"]})

def run(root,module,max_groups):
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(E.__file__).resolve()==module/"qmt_extra_data.py"
        and Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,"HOLDER_PRODUCTION_SCOPE")
    if not time_ok(datetime.now(E.L.UTC8)):print("HOLDER_CAPTURE_DEFERRED=DAILY_PRIORITY_OR_DATE_BOUNDARY");return 75
    frozen,removed,_,_=C.frozen(workspace);known=C.evidence(workspace,frozen,removed)
    ledger=workspace/"financial-cache-progress.json";base=workspace/"holder-conflict-capture-v1"
    for p in (ledger,base):E._path_check(p)
    with E.LIVE.exclusive_writer():
        now=datetime.now(E.L.UTC8)
        if not time_ok(now):return 75
        body=ledger.read_bytes();import hashlib
        sha=hashlib.sha256(body).hexdigest();live=json.loads(body.decode("utf-8-sig"))
        require(live["root"]==frozen["root"]==str(extra.resolve()),"HOLDER_ROOT")
        base.mkdir(exist_ok=True);out=base/(now.date().isoformat()+"-"+sha);E._path_check(out)
        # Plan is frozen by actual ledger bytes and date. Past intents are
        # excluded even if interrupted; never silently repeat an SDK call.
        attempted=prior_attempts(base,out)
        plan=dict(format=FORMAT,asof=now.date().isoformat(),ledger_sha256=sha,
            groups=select(frozen,live,known,attempted),qmt_download_calls=0,
            formal_files_written=False,admission_authorized=False)
        out.mkdir(exist_ok=True);R.write_once(out/"plan.json",plan)
    print("HOLDER_CAPTURE_PLAN="+json.dumps(dict(asof=plan["asof"],ledger_sha256=sha,
        selected=sum(map(len,plan["groups"])),groups=len(plan["groups"]),previous_attempted=len(attempted),
        plan_sha256=F.sha(out/"plan.json")),sort_keys=True),flush=True)
    outcomes={};launched=0;new_groups=0;finished=0
    for i,codes in enumerate(plan["groups"],1):
        folder=out/("group-%02d"%i);done=folder/"summary.json";E._path_check(done)
        if not done.exists() and new_groups>=max_groups:break
        now=datetime.now(E.L.UTC8)
        if now.date().isoformat()!=plan["asof"] or not time_ok(now):break
        with E.LIVE.exclusive_writer():
            if F.sha(ledger)!=sha:break
            if done.exists():
                d=read(done);cap=read(folder/"capture.json")
                require(d["binding"]==binding(plan,i,codes) and set(d["outcomes"])==set(codes)
                    and F.sha(folder/"capture.json")==d["capture_sha256"]
                    and cap["source_sha256"]==(F.sha(folder/"source.json") if (folder/"source.json").exists() else None),
                    "HOLDER_COMPLETED_DRIFT")
                group_out=d["outcomes"]
                for code,row in group_out.items():
                    if "receipt_sha256" in row:
                        require(F.sha(folder/code/"receipt.json")==row["receipt_sha256"],"HOLDER_COMPLETED_RECEIPT")
                        for t,v in row["snapshots"].items():
                            require(F.sha(folder/code/t/v["filename"])==v["sha256"],"HOLDER_COMPLETED_SNAPSHOT")
            else:
                now=datetime.now(E.L.UTC8)
                if now.date().isoformat()!=plan["asof"] or not time_ok(now):break
                cap,present,missing,n=capture(E,module,folder,plan,i,codes,ledger)
                launched+=n;new_groups+=1;group_out={}
                for code in codes:
                    now=datetime.now(E.L.UTC8)
                    if now.date().isoformat()!=plan["asof"] or not time_ok(now,1):break
                    group_out[code]=(inspect(E,I,extra,folder/code,code,present[code],plan,
                        F.sha(folder/"capture.json"),cap["source_sha256"]) if code in present else
                        dict(symbol=code,status="NO_CACHE" if code in missing else cap["status"]))
                    print("HOLDER_CAPTURE_STOCK="+json.dumps(group_out[code],sort_keys=True),flush=True)
                require(F.sha(ledger)==sha,"HOLDER_LEDGER_DRIFT")
                if set(group_out)!=set(codes):
                    outcomes.update(group_out);break
                R.write_once(done,dict(binding=binding(plan,i,codes),capture_sha256=F.sha(folder/"capture.json"),outcomes=group_out))
            outcomes.update(group_out);finished+=1
        print("HOLDER_CAPTURE_GROUP="+json.dumps(dict(group=i,summary_sha256=F.sha(done),completed=len(group_out)),sort_keys=True),flush=True)
    counts=Counter(x["status"] for x in outcomes.values());fields=defaultdict(Counter)
    for x in outcomes.values():
        for t,v in x.get("changed_field_counts",{}).items():fields[t].update(v)
    result=dict(format=FORMAT,asof=plan["asof"],ledger_sha256=sha,selected=sum(map(len,plan["groups"])),
        completed=len(outcomes),groups_completed=finished,groups_total=len(plan["groups"]),
        status_counts=dict(counts),changed_field_counts={t:dict(v) for t,v in fields.items()},
        new_cache_worker_launches=launched,private_evidence_dir=str(out),qmt_download_calls=0,
        formal_files_written=False,pending_modified=False,admission_authorized=False,
        provider_publication_semantics_certified=False)
    if finished==len(plan["groups"]):
        final=out/"summary.json"
        R.write_once(final,dict(**{k:v for k,v in result.items() if k!="new_cache_worker_launches"},
            groups={str(i):F.sha(out/("group-%02d"%i)/"summary.json") for i in range(1,finished+1)}))
        result["summary_sha256"]=F.sha(final)
    print("HOLDER_CAPTURE_SCREEN="+json.dumps(result,sort_keys=True),flush=True)
    return 0 if finished==len(plan["groups"]) else 75

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--max-groups",type=int,default=6);a=p.parse_args()
    require(1<=a.max_groups<=20,"HOLDER_GROUP_BUDGET")
    return run(a.root,a.module,a.max_groups)
if __name__=="__main__":sys.exit(main())
