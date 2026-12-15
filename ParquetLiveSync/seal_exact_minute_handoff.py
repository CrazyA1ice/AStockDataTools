#!/usr/bin/env python3
"""Seal the exact post-repair minute gap handoff; optionally read ONE opening key.

No broad QMT probe, download, synthetic bars, formal writes or scheduler edits.
The handoff is private; it distinguishes absence from proven suspension and
retains original evidence classifications alongside the later cache diagnosis.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date,datetime
import json
from pathlib import Path
import sys

import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_closeout as C
import prepare_residual_strict_five_period_patch as Q
import recheck_exact_residual_minutes as R
from recheck_exact_open_conflicts import GATE_SHA,OPEN_ERROR,ADVISORY,daily_priority_window,narrow_replay

REPORT_SHA="9d2d2d02ec59243ed213533847def543c93078451e94d0cd639f96d53474c3fc"
STORAGE_GATE_SHA="4dffc4a2e8df70460836332bfb636b0fa0ef67a7da0f7e2b1b264fdb0e83904c"
EXPECTED={"2026-10":{"EXTREMA_CONFLICT":55,"QMT_DATE_UNAVAILABLE":182,"QMT_INCOMPLETE_GRID":6},
          "2026-11":{"EXTREMA_CONFLICT":35,"QMT_DATE_UNAVAILABLE":2459}}
COUNTS={"SOURCE_DATE_UNAVAILABLE":2641,"QUOTE_EXTREMA_QUARANTINED":91,
        "INCOMPLETE_GRID":4,"OPENING_CONFLICT_REVIEW":1}
FORMAT="exact_minute_gap_consumer_handoff_v1"
OPEN_FORMAT="final_opening_cache_review_v1"

def build_rows(classes,reviews,committed):
    """Retain exact keys only. All 2737 are missing, never fill or infer suspension."""
    P.require(set(classes).isdisjoint(committed),"HANDOFF_COMMITTED_KEY_PRESENT")
    original=Counter()
    for k,v in classes.items():original[(k[0][:7],v)]+=1
    P.require(dict(original)=={(m,k):v for m,c in EXPECTED.items() for k,v in c.items()},
              "HANDOFF_CLASS_COUNTS")
    P.require(len(committed)==48 and len(reviews)==144
              and {k for k,v in reviews.items() if v["status"]==Q.STRICT}==committed
              and set(reviews)-committed=={k for k,v in classes.items() if v!="QMT_DATE_UNAVAILABLE"},
              "HANDOFF_REVIEW_SCOPE")
    rows=[]
    for k,prior in sorted(classes.items()):
        review=reviews.get(k)
        if prior=="QMT_DATE_UNAVAILABLE":
            status="SOURCE_DATE_UNAVAILABLE"
            P.require(review is None,"HANDOFF_UNAVAILABLE_REVIEW")
        else:
            P.require(review["prior_class"]==prior,"HANDOFF_PRIOR_CLASS")
            if review["status"]==Q.QUOTE:status="QUOTE_EXTREMA_QUARANTINED"
            elif review["status"]=="GRID_STILL_UNRESOLVED":status="INCOMPLETE_GRID"
            elif review["status"]=="STILL_UNRESOLVED" and review.get("reason")==OPEN_ERROR:
                status="OPENING_CONFLICT_REVIEW"
            else:raise ValueError("HANDOFF_UNEXPECTED_REVIEW")
        row=dict(day=k[0],symbol=k[1],original_class=prior,diagnosis=status,
                 minute_usable=False,day_positive=True,confirmed_suspension=False,
                 prohibit_fill=True)
        if review:
            row.update(review_grid=review.get("grid"),missing_slots=review.get("missing_slots",[]))
        rows.append(row)
    P.require(dict(Counter(r["diagnosis"] for r in rows))==COUNTS,"HANDOFF_DIAGNOSIS_COUNTS")
    return rows

def review_evidence(work,report,classes):
    chain=P.rebase_chain(report)
    committed_by_month={}
    for month,check in (("2026-10",P.residual_oct_proof),("2026-11",P.residual_nov_proof)):
        proofs=[p for p in chain if check(p)]
        P.require(len(proofs)==1,"HANDOFF_RESIDUAL_PROOF:"+month)
        committed_by_month[month]={tuple(k) for k in proofs[0]["committed_keys"]}
    committed=set().union(*committed_by_month.values())
    P.require(not set(classes)&committed,"HANDOFF_COMMITTED_COLLISION")
    old=work/("minute-exact-review-pre-append-"+R.REPORT_SHA+".json")
    P.require(C.digest(old)==R.REPORT_SHA,"HANDOFF_ORIGINAL_REPORT_PIN")
    doc=P.load(old);original=doc["report"]
    old_keys={(str(d),s) for (_,s),days in P.groups(doc["records"],day=False).items() for d in days}
    prior={**classes,**{k:"QMT_INCOMPLETE_GRID" for k in committed}}
    P.require(old_keys==set(prior),"HANDOFF_ORIGINAL_KEYS")
    reviews={};evidence={}
    for month in R.EXPECTED:
        folder,receipt_sha,candidate_sha,_=Q.PINS[month]
        path=work/folder/"receipt.json";candidate=path.parent/"1min-review.parquet"
        P.require(not path.parent.is_symlink() and C.digest(path)==receipt_sha
                  and C.digest(candidate)==candidate_sha,"HANDOFF_REVIEW_PIN:"+month)
        receipt=P.load(path)
        strict,quote=Q.receipt_keys(receipt,month,original["day_sha256"][month],
            original["minute_sha256"][month],prior,receipt["bindings"]["calibration_sha256"])
        P.require(strict==committed_by_month[month],"HANDOFF_STRICT_PROOF_SCOPE")
        for row in receipt["records"]:
            k=(row["day"],row["symbol"])
            P.require(k not in reviews,"HANDOFF_DUPLICATE_REVIEW")
            reviews[k]=row
        evidence[month]=dict(receipt_sha256=receipt_sha,candidate_sha256=candidate_sha)
    return build_rows(classes,reviews,committed),evidence

def probe_one(U,M,H,xtdata,code,day,ref,calibration):
    """Use strict physical gate first, then only the existing narrow open gate."""
    raw=U._native_cache_day(xtdata,code,day)
    bj_gate=U.BJ_DAILY_GATE if code.endswith(".BJ") else None
    try:
        table=U.normal_qmt_day(raw,code,day,ref,calibration,bj_gate=bj_gate,
            allow_zero_turnover_quote_only=False)
        status="STRICT_PRIVATE_CANDIDATE"
    except ValueError as exc:
        if str(exc)!=OPEN_ERROR:raise
        table,note=narrow_replay(U,raw,code,day,ref,calibration,bj_gate)
        P.require(note["classification"]==ADVISORY,"HANDOFF_OPEN_ADVISORY")
        status="NARROW_OPEN_PRIVATE_CANDIDATE"
    rows=table.to_pylist()
    symbol=code.split(".")[1]+code.split(".")[0]
    P.require(H.valid(ref) and table.num_rows==241 and M.grid_type(rows)=="NATIVE_241"
        and {M.key(r) for r in rows}=={(str(day),symbol)},"HANDOFF_OPEN_GRID_KEY")
    return status,table

def validate_open_intent(intent,key):
    doc=P.load(intent)
    P.require(doc.get("key")==list(key)
        and doc.get("minute_report_sha256")==REPORT_SHA
        and doc.get("cache_read_budget")==1
        and doc.get("qmt_download_calls")==0
        and isinstance(doc.get("calibration_sha256"),str)
        and len(doc["calibration_sha256"])==64
        and all(x in "0123456789abcdef" for x in doc["calibration_sha256"]),
        "HANDOFF_OPEN_INTENT_BINDING")
    return doc

def interrupted_receipt(folder,key):
    """Close an interrupted attempt conservatively, without touching QMT.

    A candidate without its completed receipt has no sealed provenance.
    Preserve its bytes/hash as evidence only, never designate it as eligible.
    An intent proves the budget was reserved, not that a read actually ran.
    """
    intent=folder/"intent.json"
    doc=validate_open_intent(intent,key)
    intent_sha=C.digest(intent)
    candidate=folder/"1min-candidate.parquet"
    P.require(not candidate.is_symlink() and
        (not candidate.exists() or candidate.is_file()),"HANDOFF_OPEN_INTERRUPTED_ARTIFACT")
    observed=C.digest(candidate)
    P.require(C.digest(intent)==intent_sha,"HANDOFF_OPEN_INTENT_CHANGED")
    return dict(format=OPEN_FORMAT,key=list(key),
        status="INTERRUPTED_ATTEMPT_UNVERIFIED",
        reason="PERSISTED_INTENT_WITHOUT_COMPLETION_RECEIPT",
        candidate_sha256=None,unsealed_candidate_sha256=observed,
        intent_sha256=intent_sha,minute_report_sha256=REPORT_SHA,
        calibration_sha256=doc["calibration_sha256"],cache_reads=None,
        recovery_cache_reads=0,append_authorized=False,
        formal_market_files_written=False,qmt_download_calls=0)

def validate_open_receipt(folder,key,rec):
    P.require(rec.get("format")==OPEN_FORMAT and rec.get("key")==list(key)
        and rec.get("minute_report_sha256")==REPORT_SHA
        and rec.get("qmt_download_calls")==0 and rec.get("append_authorized") is False
        and rec.get("formal_market_files_written") is False,"HANDOFF_OPEN_RECEIPT")
    if rec.get("candidate_sha256"):
        P.require(C.digest(folder/"1min-candidate.parquet")==rec["candidate_sha256"],
            "HANDOFF_OPEN_CANDIDATE_CHANGED")
    if rec.get("status")=="INTERRUPTED_ATTEMPT_UNVERIFIED":
        P.require(rec==interrupted_receipt(folder,key),"HANDOFF_OPEN_INTERRUPTED_EVIDENCE_CHANGED")

def run(root,module,probe_opening=False):
    if daily_priority_window():
        print("MINUTE_HANDOFF_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import local_layout as L
    import update_market as U
    import market_month_storage as S
    import market_derived_cycles as D
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    P.require(Path(U.__file__).resolve()==module/"update_market.py"
        and C.digest(Path(U.__file__))==GATE_SHA
        and C.digest(Path(S.__file__))==STORAGE_GATE_SHA,
        "HANDOFF_PRODUCTION_GATE")
    work=module/"work"/"backtest_targeted_repair";workspace=work.parent/"market_update"
    P.require(work.is_dir() and not any(p.is_symlink() for p in (work,*work.parents))
              and U.LIVE.WORK.resolve()==work.parent,"HANDOFF_WORK_SCOPE")
    base=L.storage_root(root)
    with U.LIVE.exclusive_writer():
        if daily_priority_window():return 75
        P.require(not list(workspace.glob("intent-*.json")),"HANDOFF_WRITER_INTENT")
        rp=work/"minute-exact-review.json"
        P.require(C.digest(rp)==REPORT_SHA,"HANDOFF_REPORT_PIN")
        _,_,jobs,report=P.plan(work)
        classes=C.classify_keys(work,jobs,report)
        rows,evidence=review_evidence(work,report,classes)
        state=S.state_for(root,workspace=workspace);derived=D._ledger(root,workspace)
        files={}
        for month,new_sha,day_sha in (
            ("2026-10",P.RESIDUAL_OCT_NEW_SHA,P.NARROW_OCT_DAY_SHA),
            ("2026-11",P.RESIDUAL_NOV_NEW_SHA,P.NARROW_NOV_DAY_SHA)):
            entry=state["periods"]["1min"][month]
            P.require(S.accepted_historical_contract(month,entry)
                      and entry["sha256"]==new_sha
                      and report["minute_sha256"][month]==new_sha
                      and report["day_sha256"][month]==day_sha,"HANDOFF_MONTH_LEDGER")
            files[month]={"day":day_sha,"1min":new_sha}
            for p in D.PERIODS:
                e=derived["months"][p][month]
                P.require(e["source_month_sha256"]==new_sha,"HANDOFF_DERIVED_SOURCE")
                files[month][p]=e["sha256"]
        def verify():
            P.require(C.digest(rp)==REPORT_SHA and C.digest(Path(U.__file__))==GATE_SHA
                and C.digest(Path(S.__file__))==STORAGE_GATE_SHA
                and not list(workspace.glob("intent-*.json")),"HANDOFF_SOURCE_CHANGED")
            for month,periods in files.items():
                for p,digest in periods.items():
                    P.require(C.digest(M.month_path(base,p,month))==digest,
                              "HANDOFF_PHYSICAL_SHA:"+month+":"+p)
        verify()
        handoff=dict(format=FORMAT,minute_report_sha256=REPORT_SHA,
            formal_month_sha256=files,review_evidence=evidence,remaining_stockdays=len(rows),
            counts=COUNTS,original_counts=EXPECTED,records=rows,
            consumer_policy="REJECT_MISSING_MINUTE_STOCKDAY_NO_SYNTHETIC_FILL",
            scope="2026-10_AND_2026-11_EXACT_TARGETED_GAPS_ONLY",
            day_data_unchanged=True,formal_market_files_written=False,qmt_download_calls=0)
        target=work/"exact-minute-consumer-handoff-20261215.json"
        if target.exists():P.require(P.load(target)==handoff,"HANDOFF_EXISTING_CHANGED")
        else:S._save(target,handoff)
        print("EXACT_MINUTE_HANDOFF="+json.dumps(dict(status="SEALED",path=str(target),
            sha256=C.digest(target),remaining_stockdays=len(rows),counts=COUNTS,
            qmt_download_calls=0,formal_market_files_written=False),sort_keys=True),flush=True)
        if not probe_opening:return 0
        if daily_priority_window():return 75
        key=next((r["day"],r["symbol"]) for r in rows if r["diagnosis"]=="OPENING_CONFLICT_REVIEW")
        month=key[0][:7]
        folder=work/"final-opening-cache-review-20261215";receipt=folder/"receipt.json"
        intent=folder/"intent.json"
        P.require(not folder.is_symlink(),"HANDOFF_OPEN_FOLDER_LINK")
        P.require(not receipt.is_symlink() and not intent.is_symlink(),"HANDOFF_OPEN_RECEIPT_LINK")
        if receipt.exists():
            rec=P.load(receipt)
            validate_open_receipt(folder,key,rec)
            print("FINAL_OPENING_REVIEW="+json.dumps(rec,sort_keys=True),flush=True);return 0
        if intent.exists():
            rec=interrupted_receipt(folder,key)
            verify()
            P.require(rec==interrupted_receipt(folder,key),"HANDOFF_OPEN_RECOVERY_EVIDENCE_CHANGED")
            S._save(receipt,rec)
            print("FINAL_OPENING_REVIEW="+json.dumps(rec,sort_keys=True),flush=True)
            return 0
        P.require(not any(M.minute_groups(M.month_path(base,"1min",month),{key}).values()),
            "HANDOFF_OPEN_KEY_ALREADY_PRESENT")
        refs,actual=M.day_rows(base,month)
        P.require(actual==files[month]["day"] and H.valid(refs.get(key,{}) or {}),
            "HANDOFF_OPEN_POSITIVE_DAY")
        calibration_path=U.P.BASE/"calibration"/"latest.json"
        calibration=S._json(calibration_path)
        calsha=U.P.sha_bytes(U.P.canonical(calibration))
        P.require(calibration.get("calibration_passed") is True
                  and calsha==state["qmt_calibration_sha256"],"HANDOFF_OPEN_CALIBRATION")
        from xtquant import xtdata
        import pyarrow.parquet as pq
        if daily_priority_window():return 75
        folder.mkdir(exist_ok=True)
        S._save(intent,dict(key=list(key),minute_report_sha256=REPORT_SHA,
            calibration_sha256=calsha,cache_read_budget=1,qmt_download_calls=0))
        digest=None
        try:
            status,table=probe_one(U,M,H,xtdata,P.code(key[1]),date.fromisoformat(key[0]),refs[key],calibration)
            P.require(table.schema==S.SCHEMA,"HANDOFF_OPEN_SCHEMA")
            candidate=folder/"1min-candidate.parquet"
            P.require(not candidate.exists() and not candidate.is_symlink(),"HANDOFF_OPEN_CANDIDATE_EXISTS")
            pq.write_table(table,candidate,compression="zstd")
            digest=C.digest(candidate)
            reason=None
        except ValueError as exc:
            status="STILL_UNRESOLVED"
            reason=str(exc) if str(exc).startswith(("HANDOFF_","Independent official DAY ","QMT materialized ","QMT zero-turnover ","OPEN_RECHECK_")) else type(exc).__name__
            reason=reason[:160]
        except Exception as exc:
            # Runtime/SDK/IO failures are not evidence of a missing or bad bar.
            # Preserve intent and any unsealed file, with no retry or admission.
            rec=interrupted_receipt(folder,key)
            verify()
            P.require(rec==interrupted_receipt(folder,key),"HANDOFF_OPEN_RECOVERY_EVIDENCE_CHANGED")
            S._save(receipt,rec)
            print("FINAL_OPENING_REVIEW="+json.dumps(rec,sort_keys=True),flush=True)
            return 0
        P.require(U.P.sha_bytes(U.P.canonical(S._json(calibration_path)))==calsha,
                  "HANDOFF_OPEN_CALIBRATION_CHANGED")
        verify()
        rec=dict(format=OPEN_FORMAT,key=list(key),status=status,reason=reason,
            candidate_sha256=digest,minute_report_sha256=REPORT_SHA,
            calibration_sha256=calsha,cache_reads=1,append_authorized=False,
            formal_market_files_written=False,qmt_download_calls=0)
        S._save(receipt,rec)
        print("FINAL_OPENING_REVIEW="+json.dumps(rec,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,type=Path)
    p.add_argument("--module",required=True,type=Path)
    p.add_argument("--probe-opening",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.probe_opening)

if __name__=="__main__":sys.exit(main())
