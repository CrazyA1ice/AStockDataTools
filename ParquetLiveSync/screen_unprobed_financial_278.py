#!/usr/bin/env python3
"""Bounded cache-only screening of never-probed members of the 278 queue.

Reuse the original 407 ledger, 297-cohort evidence, 198-holder capture plan
and exact 48-stock commit. Do not revisit previously captured conflicts or
reappearing repaired stocks. A current ledger change can only remove a target
from the frozen cohort. Private evidence and strict candidates only.
"""
from __future__ import annotations
import argparse,json,sys
from collections import Counter
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

import consolidate_financial_remaining_evidence as C
import financial_conflict_evidence_pilot as F
import screen_new_holder_conflicts as H
import screen_remaining_capital as R
import preview_financial_targeted_revisions as T
import seal_financial_revision_pit_contract as P
from apply_financial_targeted_revisions import acquire_writer

FORMAT="financial_unprobed_278_capture_v1"
STAGE="financial-unprobed-278-capture"
GROUP_SIZE=10
require=F.require

def select(original,frozen,known,holder,committed,live,attempted):
    require(set(known)<=set(frozen) and set(holder)<=set(frozen)
        and set(known).isdisjoint(holder),"UNPROBED_PRIOR_COHORT")
    eligible=set(committed)&set(live)
    # Exclude all earlier captured/repaired members; the only old members
    # eligible here are the eight outside both evidence cohorts.
    old_unprobed=set(frozen)-set(known)-set(holder)
    new=set(committed)-set(original)
    candidates=(old_unprobed|new)&eligible
    unchanged={c for c in candidates if committed[c]==live[c]}
    selected=sorted(c for c in unchanged-set(attempted)
        if live[c]["reason"]=="SOURCE_HISTORY_CONFLICT")
    return selected,dict(frozen_pending=len(committed),current_pending=len(live),
        old_unprobed_pending=len(old_unprobed&eligible),
        new_to_original_cohort=len(new&eligible),
        previously_probed_or_repaired_pending=len(eligible-candidates),
        changed_pending_entries=len(candidates-unchanged),
        prior_attempted=len(unchanged&set(attempted)),
        non_history_conflicts=sum(live[c]["reason"]!="SOURCE_HISTORY_CONFLICT" for c in unchanged-set(attempted)))

def cohort(workspace,extra):
    original=C.pin(workspace/"capital-extension-stage-20261215"/"ledger.before.json",F.LEDGER_SHA)
    frozen,removed,_,_=C.frozen(workspace);known=C.evidence(workspace,frozen,removed)
    session=workspace/"holder-conflict-capture-v1"/(T.ASOF+"-"+C.POST_SHA)
    summary=C.pin(session/"summary.json",T.HOLDER_SHA)
    plan=C.read(session/"plan.json")
    holder=set(sum(plan["groups"],[]))
    require(len(holder)==198 and len(sum(plan["groups"],[]))==198
        and holder==set(C.selection(frozen,known))
        and summary["completed"]==summary["selected"]==198
        and summary["groups_completed"]==summary["groups_total"]==20
        and summary["status_counts"]=={"OTHER_HISTORY_CONFLICT":190,"TYPE_ONLY_PAIR_REVIEW":8},
        "UNPROBED_HOLDER_SCOPE")
    for i,codes in enumerate(plan["groups"],1):
        d=C.pin(session/("group-%02d"%i)/"summary.json",summary["groups"][str(i)])
        require(d["binding"]==H.binding(plan,i,codes) and set(d["outcomes"])==set(codes),
            "UNPROBED_HOLDER_GROUP")
    out=workspace/P.STAGE
    before=C.pin(out/"ledger.before.json",P.BEFORE);after=C.pin(out/"ledger.after.json",P.AFTER)
    require(all(x["root"]==str(extra.resolve()) for x in (original,frozen,before,after))
        and len(original["pending"])==407 and len(after["pending"])==278
        and len(before["pending"])==326,"UNPROBED_LEDGER_SCOPE")
    removed48=set(before["pending"])-set(after["pending"])
    require(len(removed48)==48 and before==dict(after,pending=before["pending"])
        and {k:v for k,v in before["pending"].items() if k not in removed48}==after["pending"],
        "UNPROBED_COMMIT_DELTA")
    return original["pending"],frozen["pending"],known,holder,after["pending"]

def run(root,module,max_groups):
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(E.__file__).resolve()==module/"qmt_extra_data.py"
        and Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,
        "UNPROBED_PRODUCTION_SCOPE")
    if not H.time_ok(datetime.now(E.L.UTC8)):print("FINANCIAL_UNPROBED_DEFERRED=DAILY_PRIORITY");return 75
    original,frozen,known,holder,committed=cohort(workspace,extra)
    base=workspace/STAGE;ledger=workspace/"financial-cache-progress.json"
    for p in (base,ledger):E._path_check(p)
    with ExitStack() as stack:
        if not acquire_writer(stack,E.LIVE.exclusive_writer):
            print("FINANCIAL_UNPROBED_DEFERRED=WRITER_BUSY");return 75
        now=datetime.now(E.L.UTC8)
        if not H.time_ok(now):return 75
        live=I._state(extra,workspace)
        sha=F.sha(ledger);require(C.read(ledger)==live,"UNPROBED_LEDGER_IMAGE")
        base.mkdir(exist_ok=True);out=base/(now.date().isoformat()+"-"+sha);E._path_check(out)
        attempted=H.prior_attempts(base,out)
        codes,stats=select(original,frozen,known,holder,committed,live["pending"],attempted)
        plan=dict(format=H.FORMAT,asof=now.date().isoformat(),ledger_sha256=sha,
            groups=[codes[i:i+GROUP_SIZE] for i in range(0,len(codes),GROUP_SIZE)],
            qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
        out.mkdir(exist_ok=True);R.write_once(out/"plan.json",plan)
    print("FINANCIAL_UNPROBED_PLAN="+json.dumps(dict(stats,selected=len(codes),groups=len(plan["groups"]),
        ledger_sha256=sha,asof=plan["asof"]),sort_keys=True),flush=True)
    outcomes={};launches=finished=new_groups=0
    for i,codes in enumerate(plan["groups"],1):
        folder=out/("group-%02d"%i);done=folder/"summary.json";E._path_check(done)
        if not done.exists() and new_groups>=max_groups:break
        now=datetime.now(E.L.UTC8)
        if now.date().isoformat()!=plan["asof"] or not H.time_ok(now):break
        with ExitStack() as stack:
            if not acquire_writer(stack,E.LIVE.exclusive_writer):break
            if F.sha(ledger)!=sha or not H.time_ok(datetime.now(E.L.UTC8)):break
            if done.exists():
                d=C.read(done);cap=C.read(folder/"capture.json")
                require(d["binding"]==H.binding(plan,i,codes) and set(d["outcomes"])==set(codes)
                    and F.sha(folder/"capture.json")==d["capture_sha256"]
                    and cap["source_sha256"]==(F.sha(folder/"source.json") if (folder/"source.json").exists() else None),
                    "UNPROBED_GROUP_DRIFT")
                group_out=d["outcomes"]
                for c,row in group_out.items():
                    if "receipt_sha256" in row:
                        require(F.sha(folder/c/"receipt.json")==row["receipt_sha256"],"UNPROBED_RECEIPT_DRIFT")
                        for t,v in row["snapshots"].items():
                            require(F.sha(folder/c/t/v["filename"])==v["sha256"],"UNPROBED_SNAPSHOT_DRIFT")
            else:
                cap,present,missing,n=H.capture(E,module,folder,plan,i,codes,ledger)
                launches+=n;new_groups+=1;group_out={}
                for c in codes:
                    if not H.time_ok(datetime.now(E.L.UTC8),1):break
                    row=(H.inspect(E,I,extra,folder/c,c,present[c],plan,F.sha(folder/"capture.json"),cap["source_sha256"])
                         if c in present else dict(symbol=c,status="NO_CACHE" if c in missing else cap["status"]))
                    group_out[c]=row
                    print("FINANCIAL_UNPROBED_STOCK="+json.dumps(dict(symbol=c,status=row["status"],
                        private_snapshots=len(row.get("snapshots",{}))),sort_keys=True),flush=True)
                require(F.sha(ledger)==sha,"UNPROBED_LEDGER_DRIFT")
                if set(group_out)!=set(codes):outcomes.update(group_out);break
                R.write_once(done,dict(binding=H.binding(plan,i,codes),capture_sha256=F.sha(folder/"capture.json"),outcomes=group_out))
            outcomes.update(group_out);finished+=1
    result=dict(format=FORMAT,asof=plan["asof"],ledger_sha256=sha,selected=sum(map(len,plan["groups"])),
        completed=len(outcomes),groups_completed=finished,groups_total=len(plan["groups"]),
        status_counts=dict(Counter(x["status"] for x in outcomes.values())),
        private_snapshots=sum(len(x.get("snapshots",{})) for x in outcomes.values()),
        new_cache_worker_launches=launches,private_evidence_dir=str(out),qmt_download_calls=0,
        formal_files_written=False,pending_modified=False,admission_authorized=False)
    if finished==len(plan["groups"]):
        final=out/"summary.json"
        R.write_once(final,dict(**{k:v for k,v in result.items() if k!="new_cache_worker_launches"},
            groups={str(i):F.sha(out/("group-%02d"%i)/"summary.json") for i in range(1,finished+1)}))
        result["summary_sha256"]=F.sha(final)
    print("FINANCIAL_UNPROBED_SCREEN="+json.dumps(result,sort_keys=True),flush=True)
    return 0 if finished==len(plan["groups"]) else 75

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--max-groups",type=int,default=4);a=p.parse_args()
    require(1<=a.max_groups<=4,"UNPROBED_GROUP_BUDGET")
    return run(a.root,a.module,a.max_groups)
if __name__=="__main__":sys.exit(main())
