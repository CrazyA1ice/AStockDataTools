#!/usr/bin/env python3
"""Targeted offline version candidates for 40 Capital date and 8 holder-type cases.

QMT stock dictionary (https://dict.thinktrader.net/dictionary/stock.html,
Capital and Top10holder sections): Capital m_timetag is change date,
m_anntime announcement date; shareholder type is a business field.
Do not infer that a changed type is equivalent. Keep exact original raw
versions; do not backfill or activate any new version. No SDK calls.
"""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
from collections import Counter,defaultdict
from datetime import date,timedelta
import consolidate_financial_remaining_evidence as C
import financial_conflict_evidence_pilot as F
import financial_conflict_offline_preview as O
import screen_capital_extensions_grouped as Q
import stage_capital_mixed_tables as M
import stage_capital_extension_transaction as S
import screen_remaining_capital as R
import screen_new_holder_conflicts as H
from recheck_exact_open_conflicts import daily_priority_window

ASOF="2026-12-15"
HOLDER_SHA="bdb27ca3669aa477ba029a6d27f001aa035c6ccb217eccddf70110c5436879c7"
FORMAT="financial_targeted_revision_preview_v1"
STAGE="financial-targeted-revision-preview-20261215"
require=F.require

def capital_available_date(row,observed_asof):
    """Conservative next-day fence after observation, change and announcement.

    Both dates must be explicit and valid. No assertion of historical
    publication time or independently verified company announcement.
    """
    change=O.provider_date(row.get("m_timetag"))
    announce=O.provider_date(row.get("m_anntime"))
    if change is None or announce is None:return None
    return (max(date.fromisoformat(observed_asof),change,announce)+timedelta(days=1)).isoformat()

def capital_visible(rows,observed_asof,decision_date):
    cutoff=date.fromisoformat(decision_date)
    keys=Counter(O.provider_date(r.get("m_timetag")) for r in rows)
    counts=Counter();usable=[]
    for r in rows:
        key=O.provider_date(r.get("m_timetag"))
        available=capital_available_date(r,observed_asof)
        if available is None:counts["INVALID_DATE"]+=1
        elif keys[key]!=1:counts["AMBIGUOUS_CHANGE_DATE"]+=1
        elif date.fromisoformat(available)>cutoff:counts["NOT_YET_VISIBLE"]+=1
        else:usable.append(r);counts["VISIBLE"]+=1
    return usable,dict(counts)

def date_policy(saved,fresh,raw_counter,asof):
    proof=F.capital_extension(saved,fresh)
    if proof["classification"]!="ADDED_KEYS_OLD_BUSINESS_PRESERVED_REVIEW_ONLY":
        return dict(status="CAPITAL_BUSINESS_CONFLICT",proof=proof),None
    old_keys={S.typed_key(json.loads(r)) for r in saved}
    added=[r for r in fresh if S.typed_key(r) not in old_keys]
    require(len(added)==proof["added_keys"],"DATE_ADDED_KEYS")
    counts=Counter();dates=Counter();observed=date.fromisoformat(asof)
    for r in added:
        change=O.provider_date(r.get("m_timetag"));ann=O.provider_date(r.get("m_anntime"))
        if change is None or ann is None:counts["INVALID_DATE"]+=1;continue
        if ann>observed:counts["ANNOUNCEMENT_AFTER_OBSERVATION"]+=1
        elif change>observed:counts["CHANGE_AFTER_OBSERVATION"]+=1
        elif ann<change:counts["ANNOUNCED_BEFORE_CHANGE"]+=1
        else:counts["CHANGE_ON_OR_BEFORE_ANNOUNCEMENT"]+=1
        dates[capital_available_date(r,asof)]+=1
    result=dict(status="CAPITAL_DATE_REVIEW",proof=proof,added_date_counts=dict(counts),
        earliest_visibility_counts=dict(dates))
    # A future announced change is not treated as an effective historical
    # capital value. Leave future change/announcement rows blocked for now.
    if any(counts[k] for k in ("INVALID_DATE","ANNOUNCEMENT_AFTER_OBSERVATION","CHANGE_AFTER_OBSERVATION")):
        return dict(result,status="CAPITAL_DATE_STILL_BLOCKED"),None
    if not counts["ANNOUNCED_BEFORE_CHANGE"]:
        return dict(result,status="ORIGINAL_DATE_BLOCKER_NOT_REPRODUCED"),None
    cur=raw_counter(fresh);missing=saved-cur
    if not missing or any(n!=1 for n in missing.values()) or any(n!=1 for n in cur.values()):
        return dict(result,status="CAPITAL_RAW_MULTIPLICITY_BLOCKED"),None
    # Finite exact row allowance, same schema as prior Capital policies.
    # No generic date or m_quarter waiver. Only privately staged.
    policy=dict(format="capital_exact_raw_allowance_v1",approved_asof=asof,
        approved_current=S.counter_payload(cur),allowed_missing=S.counter_payload(missing),
        old_union_sha256=O.digest(S.counter_payload(saved)),current_sha256=O.digest(S.counter_payload(cur)),
        allowed_missing_sha256=O.digest(S.counter_payload(missing)),active=False,admission_authorized=False)
    try:S.replay_allowance(policy,saved|cur,fresh,raw_counter,asof)
    except ValueError as exc:
        if str(exc)!="EXTENSION_DUPLICATE_REPORT_KEY":raise
        return dict(result,status="CAPITAL_AMBIGUOUS_CHANGE_DATE"),None
    _,visible=capital_visible(fresh,asof,(observed+timedelta(days=1)).isoformat())
    if visible.get("AMBIGUOUS_CHANGE_DATE",0):
        return dict(result,status="CAPITAL_AMBIGUOUS_CHANGE_DATE"),None
    return dict(result,status="PRIVATE_CAPITAL_DATE_VERSION",next_day_visibility=visible),policy

def holder_type_pairs(saved,current):
    """Pair exact raw losses/additions uniquely on ALL fields except type.

    This is a revision relation, not identity or equivalence. Require
    unit multiplicity, explicit type on both sides and no extra ambiguity.
    """
    missing=saved-current;added=current-saved
    if not missing:return None
    def project(raw):
        row=json.loads(raw)
        if "type" not in row:return None
        return O.digest({k:v for k,v in row.items() if k!="type"})
    olds=defaultdict(list);news=defaultdict(list)
    for raw,n in missing.items():olds[project(raw)].append((raw,n))
    for raw,n in added.items():news[project(raw)].append((raw,n))
    pairs=[]
    for key,prior in sorted(olds.items(),key=lambda x:str(x[0])):
        new=news.get(key,[])
        if key is None or len(prior)!=1 or len(new)!=1 or prior[0][1]!=1 or new[0][1]!=1:return None
        a,b=prior[0][0],new[0][0]
        x,y=json.loads(a),json.loads(b)
        if (json.dumps(x["type"],sort_keys=True)==json.dumps(y["type"],sort_keys=True)
            or {k:v for k,v in x.items() if k!="type"}!={k:v for k,v in y.items() if k!="type"}):return None
        pairs.append([a,b])
    require(len(pairs)==sum(missing.values()),"HOLDER_PAIR_SCOPE")
    return dict(format="holder_type_revision_private_v1",old_union_sha256=O.digest(S.counter_payload(saved)),
        current_sha256=O.digest(S.counter_payload(current)),exact_pairs=pairs,
        pair_count=len(pairs),extra_raw_rows=sum(added.values())-len(pairs),
        semantic_equivalence_certified=False,admission_authorized=False)

def holder_visible(row,asof,decision_date):
    end=O.provider_date(row.get("endDate"));ann=O.provider_date(row.get("declareDate"))
    if end is None or ann is None or end>ann:return False
    return max(date.fromisoformat(asof),end,ann)<date.fromisoformat(decision_date)

def remaining_capture(E,workspace,manifest,g):
    folder=workspace/R.STAGE/("group-%02d"%g)
    d=C.pin(folder/"summary.json",manifest["groups"][str(g)])
    codes=d["symbols"]
    require(d["format"]==R.FORMAT and d["ledger_sha256"]==R.LEDGER_SHA
        and set(codes)==set(d["outcomes"]),"DATE_REMAINING_GROUP")
    cap=C.pin(folder/"capture.json",d["capture_sha256"])
    binding=dict(format=R.FORMAT,observation_asof=ASOF,ledger_sha256=R.LEDGER_SHA,
        symbols=codes,qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
    require(cap["status"]=="CAPTURED" and all(cap.get(k)==v for k,v in binding.items())
        and C.read(folder/"intent.json")==binding,"DATE_REMAINING_CAPTURE")
    source=folder/"source.json";require(F.sha(C.checked(source))==cap["source_sha256"],"DATE_SOURCE_PIN")
    present,missing=Q.validate_source(source,codes,E.FIN_TABLES)
    require(not missing,"DATE_SOURCE_MISSING")
    return folder,d,present,cap["source_sha256"]

def jobs(E,workspace):
    state,removed,_,_=C.frozen(workspace);known=C.evidence(workspace,state,removed)
    old=C.pin(workspace/"capital-extension-batch-stage-20261215"/"ledger.before.json",M.PRIOR_LEDGER_SHA)
    for g,codes in enumerate(Q.select(old),1):
        selected=[c for c in codes if c in M.DATE_PINS]
        if not selected:continue
        folder,present=M.capture(E,workspace,g,codes)
        for code in selected:
            r=C.pin(folder/code/"receipt.json",M.DATE_PINS[code][1])
            require(r["classification"]["status"]=="BLOCKED_ADDED_DATE_EVIDENCE"
                and r["symbol"]==code,"DATE_FIRST_RECEIPT")
            yield code,"capital_date",r,present[code],M.DATE_PINS[code][1],M.CAPTURE_PINS[g][1]
    manifest=C.pin(workspace/R.STAGE/"summary.json",C.SUMMARY_SHA)
    for g in range(1,16):
        group=C.pin(workspace/R.STAGE/("group-%02d"%g)/"summary.json",manifest["groups"][str(g)])
        selected=[c for c,o in group["outcomes"].items() if o["status"]=="BLOCKED_ADDED_DATE_EVIDENCE"]
        if not selected:continue
        folder,d,present,source_sha=remaining_capture(E,workspace,manifest,g)
        for code in selected:
            expected=d["outcomes"][code]["receipt_sha256"]
            r=C.pin(folder/code/"receipt.json",expected)
            require(r["status"]=="BLOCKED_ADDED_DATE_EVIDENCE" and r["symbol"]==code
                and r["source_sha256"]==source_sha and r["capture_receipt_sha256"]==d["capture_sha256"],
                "DATE_REMAINING_RECEIPT")
            yield code,"capital_date",r,present[code],expected,source_sha
    session=workspace/"holder-conflict-capture-v1"/(ASOF+"-"+C.POST_SHA)
    summary=C.pin(session/"summary.json",HOLDER_SHA)
    require(summary["format"]==H.FORMAT and summary["asof"]==ASOF
        and summary["ledger_sha256"]==C.POST_SHA and summary["completed"]==summary["selected"]==198
        and summary["groups_completed"]==summary["groups_total"]==20
        and summary["status_counts"]=={"OTHER_HISTORY_CONFLICT":190,"TYPE_ONLY_PAIR_REVIEW":8},
        "TYPE_SUMMARY_SCOPE")
    plan=C.read(session/"plan.json")
    require(plan["format"]==H.FORMAT and plan["ledger_sha256"]==C.POST_SHA and plan["asof"]==ASOF
        and set(sum(plan["groups"],[]))==set(C.selection(state,known))
        and len(sum(plan["groups"],[]))==198,"TYPE_PLAN_SCOPE")
    for g,codes in enumerate(plan["groups"],1):
        folder=session/("group-%02d"%g)
        d=C.pin(folder/"summary.json",summary["groups"][str(g)])
        binding=H.binding(plan,g,codes)
        require(d["binding"]==binding and set(d["outcomes"])==set(codes),"TYPE_GROUP_SCOPE")
        selected=[c for c,o in d["outcomes"].items() if o["status"]=="TYPE_ONLY_PAIR_REVIEW"]
        if not selected:continue
        cap=C.pin(folder/"capture.json",d["capture_sha256"])
        require(cap["status"]=="CAPTURED" and all(cap.get(k)==v for k,v in binding.items())
            and C.read(folder/"intent.json")==binding,"TYPE_CAPTURE_SCOPE")
        source=folder/"source.json";require(F.sha(C.checked(source))==cap["source_sha256"],"TYPE_SOURCE_PIN")
        present,missing=Q.validate_source(source,codes,E.FIN_TABLES);require(not missing,"TYPE_SOURCE_MISSING")
        for code in selected:
            expected=d["outcomes"][code]["receipt_sha256"];r=C.pin(folder/code/"receipt.json",expected)
            require(r["symbol"]==code and r["classification"]["status"]=="TYPE_ONLY_PAIR_REVIEW"
                and r["source_sha256"]==cap["source_sha256"] and r["capture_sha256"]==d["capture_sha256"],
                "TYPE_STOCK_SCOPE")
            yield code,"holder_type",r,present[code],expected,cap["source_sha256"]

def stage_one(E,I,extra,out,code,kind,r,fresh,receipt_sha,source_sha):
    inventory=O.old_inventory(E,extra,code,E.FIN_TABLES)
    if O.digest(inventory)!=r["old_inventory_sha256"]:
        return dict(status="HISTORY_CHANGED_REBASE_REQUIRED"),None
    if "old_inventory" in r:require(inventory==r["old_inventory"],"REVISION_INVENTORY")
    base={};current={};checks={}
    for table in E.FIN_TABLES:
        day,saved=I._prior_rows(extra,code,table);saved=saved or Counter()
        cur=I._rows(fresh[table]);base[table]=(day,saved);current[table]=cur
        diff=F.D.difference(saved,cur);diff.pop("examples",None);diff["latest_saved_asof"]=day
        original=r["nine_table_checks"][table]
        require(diff=={k:v for k,v in original.items() if k not in
            ("capital_original_classification","capital_extension_diagnosis")},"REVISION_PRIOR_COMPARE")
        checks[table]=diff
    conflicts={t for t,v in checks.items() if v["removed_or_revised"]}
    changes={t for t in E.FIN_TABLES if base[t][1]!=current[t]}
    if any(day is not None and day>ASOF for day,_ in base.values()) or any(
            base[t][0] is not None and base[t][0]>=ASOF for t in changes):
        return dict(status="SAME_DAY_OR_FUTURE_BASELINE_BLOCKED"),None
    policies={}
    if kind=="capital_date":
        require(conflicts=={"Capital"},"DATE_OTHER_HISTORY_CONFLICT")
        report,policy=date_policy(base["Capital"][1],fresh["Capital"],I._rows,ASOF)
        if policy is None:return report,None
        policies["Capital"]=policy
    else:
        require(bool(conflicts) and conflicts<={"Top10Holder","Top10FlowHolder"},"TYPE_OTHER_HISTORY_CONFLICT")
        for t in sorted(conflicts):
            p=holder_type_pairs(base[t][1],current[t])
            if p is None:return dict(status="TYPE_PAIR_AMBIGUITY_BLOCKED"),None
            require(p["pair_count"]==checks[t]["removed_or_revised"],"TYPE_PAIR_COUNT")
            policies[t]=p
        report=dict(status="PRIVATE_HOLDER_TYPE_REVISION",pair_counts={t:p["pair_count"] for t,p in policies.items()},
            next_day_visible_rows={t:sum(holder_visible(row,ASOF,"2026-12-16") for row in fresh[t]) for t in policies},
            semantic_equivalence_certified=False)
    strict={t:M.strict_delta(saved,current[t],day,sum((current[t]-saved).values()))
        for t,(day,saved) in base.items() if t not in conflicts}
    # Stage only complete immutable source observations, never a field projection.
    folder=out/code;E._path_check(folder);folder.mkdir(exist_ok=True)
    staged={t:M.stage_table(E,extra,folder,code,t,fresh[t]) for t in sorted(changes)}
    require(O.old_inventory(E,extra,code,E.FIN_TABLES)==inventory,"REVISION_HISTORY_DRIFT")
    private=dict(format=FORMAT,symbol=code,kind=kind,observation_asof=ASOF,
        original_receipt_sha256=receipt_sha,source_sha256=source_sha,report=report,
        old_inventory=inventory,old_inventory_sha256=O.digest(inventory),policies=policies,
        policy_sha256=O.digest(policies),strict_other_tables=strict,staged_tables=staged,
        formal_files_written=False,admission_authorized=False,consumer_integration_verified=False)
    p=folder/"receipt.json";E._path_check(p);R.write_once(p,private)
    return report,dict(receipt_sha256=F.sha(p),snapshots={t:{k:v[k] for k in ("filename","sha256","rows")} for t,v in staged.items()},
        historical_files=len(inventory))

def run(root,module):
    if daily_priority_window():print("FINANCIAL_REVISION_DEFERRED=DAILY_PRIORITY");return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,"REVISION_PRODUCTION_SCOPE")
    ledger=workspace/"financial-cache-progress.json";out=workspace/STAGE
    for p in (ledger,out):E._path_check(p)
    out.mkdir(exist_ok=True)
    results={};kinds=Counter();statuses=Counter();snapshots=Counter();rows=0
    initial_sha=F.sha(ledger)
    for code,kind,r,fresh,receipt_sha,source_sha in jobs(E,workspace):
        if daily_priority_window():break
        require(code not in results,"REVISION_DUPLICATE_JOB")
        with E.LIVE.exclusive_writer():
            if daily_priority_window() or F.sha(ledger)!=initial_sha:break
            state=C.read(ledger);require(state["root"]==str(extra.resolve()),"REVISION_ROOT")
            if code not in state["pending"]:
                report,private=dict(status="NO_LONGER_PENDING"),None
            else:
                report,private=stage_one(E,I,extra,out,code,kind,r,fresh,receipt_sha,source_sha)
            require(F.sha(ledger)==initial_sha,"REVISION_LEDGER_DRIFT")
        result=dict(symbol=code,kind=kind,**report)
        if private:
            result.update(private);snapshots.update(private["snapshots"].keys())
            rows+=sum(t["rows"] for t in private["snapshots"].values())
        results[code]=result;kinds[kind]+=1;statuses[report["status"]]+=1
        print("FINANCIAL_REVISION_STOCK="+json.dumps(result,sort_keys=True),flush=True)
    complete=kinds=={"capital_date":40,"holder_type":8}
    final=dict(format=FORMAT,observation_asof=ASOF,ledger_sha256=initial_sha,
        completed=len(results),target_counts={"capital_date":40,"holder_type":8},
        kind_counts=dict(kinds),status_counts=dict(statuses),snapshots_by_table=dict(snapshots),
        candidate_raw_rows=rows,qmt_cache_reads=0,qmt_download_calls=0,formal_files_written=False,
        pending_modified=False,admission_authorized=False,consumer_integration_verified=False)
    if complete:
        p=out/("summary-"+initial_sha+".json");E._path_check(p);R.write_once(p,dict(**final,stocks=results))
        final["summary_sha256"]=F.sha(p)
    print("FINANCIAL_REVISION_PREVIEW="+json.dumps(final,sort_keys=True),flush=True)
    return 0 if complete else 75

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    a=p.parse_args();return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
