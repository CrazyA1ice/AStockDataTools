#!/usr/bin/env python3
"""Consolidate already captured unresolved financial evidence.

No QMT, no historical Parquet scans, no production writes. Read immutable
receipt chains, not the old raw provider payloads. This stage works even
during the daily market update window and after the current ledger moves.
The frozen post-commit ledger is used only to identify the cohort.
"""
from __future__ import annotations
import argparse,json,sys
from collections import Counter,defaultdict
from pathlib import Path
import financial_conflict_evidence_pilot as F
import financial_conflict_offline_preview as O
import screen_capital_extensions_grouped as Q
import stage_capital_mixed_tables as M
import screen_remaining_capital as R

POST_SHA="fd3138d980f420977637d9c412416527c38cbe1c85766dbce19d40d85261a6d8"
FORMAT="financial_remaining_evidence_v1"
SUMMARY_SHA="2ed97c8b89a40ee076aed3ed3138707fed8bbfd1c2c8d412e8b57751d1e0f196"
require=F.require

def checked(p):
    require(p.is_file() and not any(x.is_symlink() for x in (p,*p.parents)),
        "REMAINING_EVIDENCE_PATH")
    return p

def read(p):return json.loads(checked(p).read_text(encoding="utf-8-sig"))
def pin(p,expected):
    require(F.sha(checked(p))==expected,"REMAINING_EVIDENCE_PIN")
    return read(p)

def frozen(workspace):
    out=workspace/R.STAGE
    before=pin(out/"ledger.before.json",R.LEDGER_SHA)
    after=pin(out/"ledger.after.json",POST_SHA)
    done=read(out/"apply-receipt.json")
    require(done["status"]=="CAPITAL_REMAINING_COMMITTED" and done["summary_sha256"]==SUMMARY_SHA
        and done["ledger_after_sha256"]==POST_SHA and done["daily_plan_replay"]=="85/85 PASS"
        and done["pending_after"]==297 and done["historical_files_preserved"]==1534,
        "REMAINING_EVIDENCE_COMMIT")
    removed=set(before["pending"])-set(after["pending"])
    require(len(removed)==85,"REMAINING_EVIDENCE_REMOVED")
    for code in removed:del before["pending"][code]
    require(before==after,"REMAINING_EVIDENCE_LEDGER_DELTA")
    summary,groups=F.D.summarize(after)
    require(summary["pending_total"]==297 and summary["first_reported_conflict_table_counts"]==
        {"Capital":89,"Top10Holder":152,"Top10FlowHolder":48,"HolderNum":7}
        and summary["reason_counts"]=={"SOURCE_HISTORY_CONFLICT":296,"CACHE_DECODE_ERROR":1},
        "REMAINING_EVIDENCE_LEDGER_SCOPE")
    return after,removed,summary,groups

def evidence(workspace,state,removed):
    known={};base=workspace/"capital-extension-grouped-screen-20261215"
    pending=set(state["pending"])
    # Original twelve receipt pins, excluding the repaired stock.
    for code,expected in O.PINS.items():
        if code not in pending:continue
        r=pin(workspace/"financial-conflict-pilot-20261215"/code/"receipt.json",expected)
        require(r["symbol"]==code and r["status"]=="COMPARED" and r["all_nine_tables_checked"] is True,
            "REMAINING_EVIDENCE_PILOT")
        known[code]=dict(origin="original_pilot",status="PRIOR_CONFLICT",
            receipt_sha256=expected,tables=r["tables"])
    # First 40: capture receipts bind group source, but only the mixed stage
    # pins nine date-blocker receipts. For the other seven unresolved stocks,
    # check the receipt binding and mark its lesser provenance explicitly.
    old=pin(workspace/"capital-extension-batch-stage-20261215"/"ledger.before.json",M.PRIOR_LEDGER_SHA)
    old_groups=Q.select(old)
    for g,codes in enumerate(old_groups,1):
        folder=base/("group-%02d"%g);cap=pin(folder/"receipt.json",M.CAPTURE_PINS[g][0])
        require(cap["status"]=="CAPTURED" and cap["symbols"]==codes
            and cap["source_sha256"]==M.CAPTURE_PINS[g][1],"REMAINING_EVIDENCE_FIRST_GROUP")
        for code in codes:
            if code not in pending:continue
            p=checked(folder/code/"receipt.json");r=read(p);s=F.sha(p)
            require(code not in known and r["symbol"]==code
                and r["capture_receipt_sha256"]==M.CAPTURE_PINS[g][0]
                and r["source_sha256"]==M.CAPTURE_PINS[g][1]
                and r["ledger_sha256"]==M.PRIOR_LEDGER_SHA,"REMAINING_EVIDENCE_FIRST_STOCK")
            anchored=code in M.DATE_PINS
            if anchored:require(M.DATE_PINS[code]==(g,s),"REMAINING_EVIDENCE_DATE_PIN")
            known[code]=dict(origin="first_group",status=r["classification"]["status"],
                receipt_sha256=s,receipt_independently_pinned=anchored,tables=r["nine_table_checks"])
    # The last 149 have a complete externally pinned manifest.
    out=workspace/R.STAGE
    manifest=pin(out/"summary.json",SUMMARY_SHA)
    require(manifest["completed"]==149 and manifest["ledger_sha256"]==R.LEDGER_SHA
        and set(manifest["groups"])=={str(i) for i in range(1,16)},"REMAINING_EVIDENCE_MANIFEST")
    admitted=set()
    for g in range(1,16):
        folder=out/("group-%02d"%g);d=pin(folder/"summary.json",manifest["groups"][str(g)])
        require(set(d["symbols"])==set(d["outcomes"]),"REMAINING_EVIDENCE_GROUP")
        for code,o in d["outcomes"].items():
            if o["status"] in ("PRIVATE_CAPITAL_CANDIDATE","PRIVATE_MIXED_CANDIDATE"):
                admitted.add(code);continue
            require(code in pending and code not in known,"REMAINING_EVIDENCE_PENDING")
            r=pin(folder/code/"receipt.json",o["receipt_sha256"])
            require(r["symbol"]==code and r["status"]==o["status"]
                and r["capture_receipt_sha256"]==d["capture_sha256"],"REMAINING_EVIDENCE_STOCK")
            known[code]=dict(origin="remaining_group",status=r["status"],
                receipt_sha256=o["receipt_sha256"],tables=r["nine_table_checks"],
                date_profile=r.get("date_profile",[]))
    require(admitted==removed and len(known)==91,"REMAINING_EVIDENCE_COVERAGE")
    return known

def aggregates(known):
    tables=Counter();fields=defaultdict(Counter);unpaired=Counter();budget=Counter()
    profile=Counter();statuses=Counter();capital=Counter()
    for d in known.values():
        statuses[d["status"]]+=1
        for t,v in d["tables"].items():
            if not v["removed_or_revised"]:continue
            tables[t]+=1
            fields[t].update(v.get("changed_field_counts",{}))
            unpaired[t]+=v["removed_or_revised"]-v.get("unique_one_field_pairs",0)
            if v.get("comparison_budget_exceeded"):budget[t]+=1
            if t=="Capital":
                c=v.get("capital_extension_diagnosis",{}).get("classification")
                if c:capital[c]+=1
        for v in d.get("date_profile",[]):profile[v["reason"]]+=v["rows"]
    return dict(conflicting_stock_counts=dict(tables),one_field_pair_counts={t:dict(v) for t,v in fields.items()},
        unmatched_old_rows=dict(unpaired),pair_budget_exceeded_stock_counts=dict(budget),
        status_counts=dict(statuses),capital_diagnostic_counts=dict(capital),
        remaining_group_date_row_reasons=dict(profile),semantic_equivalence_certified=False)

def selection(state,known):
    # Do not repeat previous cache reads. Select only unresolved first
    # holder-table conflicts; Capital and decode issues are separate.
    summary,groups=F.D.summarize(state)
    result=[]
    for table in ("Top10Holder","Top10FlowHolder","HolderNum"):
        result.extend(code for code in sorted(groups.get(table,[])) if code not in known)
    return result

def run(module):
    workspace=module.resolve()/"work"/"qmt_extra"
    state,removed,summary,_=frozen(workspace)
    known=evidence(workspace,state,removed)
    unprobed=selection(state,known)
    require(len(unprobed)==198,"REMAINING_EVIDENCE_NEW_HOLDER_COUNT")
    current=workspace/"financial-cache-progress.json"
    # Read one immutable byte image of the atomically saved live ledger.
    body=checked(current).read_bytes()
    import hashlib
    current_sha=hashlib.sha256(body).hexdigest()
    live=json.loads(body.decode("utf-8-sig"))
    live_summary,_=F.D.summarize(live)
    require(live["root"]==state["root"],"REMAINING_EVIDENCE_ROOT")
    report=dict(format=FORMAT,frozen_ledger_sha256=POST_SHA,frozen_pending=297,
        current_ledger_sha256=current_sha,current_pending=live_summary["pending_total"],
        current_ledger_matches_frozen=current_sha==POST_SHA,
        reused_pending_evidence=91,remaining_unprobed_frozen=206,
        new_holder_capture_candidates=198,other_unprobed_frozen=8,
        currently_pending_among_new_holder_candidates=sum(c in live["pending"] for c in unprobed),
        prior_group_unanchored_receipts=sum(d.get("receipt_independently_pinned") is False for d in known.values()),
        qmt_cache_reads=0,qmt_download_calls=0,formal_files_written=False,pending_modified=False,
        **aggregates(known))
    # No raw rows or provider field values emitted. Only status and counts.
    print("FINANCIAL_REMAINING_EVIDENCE="+json.dumps(report,sort_keys=True),flush=True)
    return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True)
    a=p.parse_args();return run(a.module)
if __name__=="__main__":sys.exit(main())
