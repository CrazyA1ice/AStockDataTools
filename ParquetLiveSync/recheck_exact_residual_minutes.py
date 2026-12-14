#!/usr/bin/env python3
"""One bounded cache-only pass over the 90 extrema and 54 incomplete-grid keys.

Never download, fill timestamps, change prices or admit any formal rows.
Quote-only candidates remain diagnostic even if the existing permissive
daily gate accepts them. A separate five-period review is required.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import sys
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_closeout as C
from recheck_exact_open_conflicts import GATE_SHA, daily_priority_window

REPORT_SHA="af667c5f4fffff0203462054a8549389e44920a3f3ef8b7c622973a18ab38649"
EXPECTED={
    "2026-10":{"EXTREMA_CONFLICT":55,"QMT_INCOMPLETE_GRID":41,"QMT_DATE_UNAVAILABLE":182},
    "2026-11":{"EXTREMA_CONFLICT":35,"QMT_INCOMPLETE_GRID":13,"QMT_DATE_UNAVAILABLE":2459},
}
TARGETS={"EXTREMA_CONFLICT","QMT_INCOMPLETE_GRID"}
EXTREMA="QMT materialized minute extrema exceed official DAY envelope"
QUOTE="ZERO_TURNOVER_QUOTE_ONLY"
FORMAT="exact_residual_minute_cache_review_v1"
CANDIDATE_STATUSES={"STRICT_241_PRIVATE_CANDIDATE","QUOTE_ONLY_EXTREMA_PRIVATE_REVIEW"}

def select_keys(classes,month,done=()):
    P.require(month in EXPECTED,"RESIDUAL_MONTH")
    counts=Counter(v for (d,s),v in classes.items() if d[:7]==month)
    P.require(dict(counts)==EXPECTED[month],"RESIDUAL_CLASS_SCOPE")
    return sorted(k for k,v in classes.items()
                  if k[0][:7]==month and v in TARGETS and k not in done)

def grid_diagnostic(stamps,day,grid,raw_rows):
    counts=Counter((t.hour,t.minute) for t in stamps
                   if t.date()==day and not t.second and not t.microsecond)
    wrong_date=sum(t.date()!=day for t in stamps)
    subminute=sum(bool(t.second or t.microsecond) for t in stamps)
    missing=grid-set(counts)
    offgrid=set(counts)-grid
    duplicate=sum(n-1 for n in counts.values())
    invalid=raw_rows-len(stamps)
    if not raw_rows: kind="EMPTY_CACHE"
    elif invalid or wrong_date or subminute or offgrid or duplicate:
        kind="INVALID_OR_OFFGRID"
    elif not missing and raw_rows==241: kind="EXACT_241"
    elif missing=={(9,30)} and raw_rows==240: kind="ONLY_0930_MISSING"
    else: kind="INCOMPLETE_GRID"
    label=lambda slots:[f"{h:02d}:{m:02d}" for h,m in sorted(slots)]
    return dict(grid=kind,raw_rows=raw_rows,missing_slots=label(missing),
                offgrid_slots=label(offgrid),duplicate_slots=duplicate,
                wrong_date_rows=wrong_date,subminute_rows=subminute,
                unparseable_rows=invalid)

def inspect_frame(frame,day,Q,N):
    if frame is None:
        return grid_diagnostic([],day,Q.GRID,0)
    P.require(hasattr(frame,"iterrows"),"RESIDUAL_FRAME_SHAPE")
    stamps=[]
    for index,row in frame.iterrows():
        try:stamps.append(N.parse_time(row["time"] if "time" in frame.columns else index))
        except (ValueError,TypeError,OverflowError,KeyError):pass
    return grid_diagnostic(stamps,day,Q.GRID,len(frame))

def replay(U,E,M,raw,code,day,ref,calibration,bj_gate):
    args=dict(bj_gate=bj_gate)
    try:
        table=U.normal_qmt_day(raw,code,day,ref,calibration,
            allow_zero_turnover_quote_only=False,**args)
        status="STRICT_241_PRIVATE_CANDIDATE"
    except ValueError as exc:
        if str(exc)!=EXTREMA:raise
        notes=[]
        table=U.normal_qmt_day(raw,code,day,ref,calibration,
            allow_zero_turnover_quote_only=True,day_advisory=notes,**args)
        P.require(notes==[dict(symbol=code.split(".")[1]+code.split(".")[0],
            reason=EXTREMA,classification=QUOTE)],"RESIDUAL_NOT_QUOTE_ONLY")
        detail=E.exception_detail(table.to_pylist(),ref,EXTREMA)
        P.require(detail["classification"]==QUOTE and not detail["traded_field_differences"],
                  "RESIDUAL_TRADED_DAY_CONFLICT")
        status="QUOTE_ONLY_EXTREMA_PRIVATE_REVIEW"
    rows=table.to_pylist()
    P.require(table.num_rows==241 and M.grid_type(rows)=="NATIVE_241"
        and {M.key(r) for r in rows}=={(str(day),code.split(".")[1]+code.split(".")[0])},
        "RESIDUAL_CANDIDATE_GRID_KEY")
    return status,table

def prior_records(work,month,bindings,classes):
    done={}
    for path in sorted(work.glob("residual-minute-review-*/receipt.json")):
        r=P.load(path)
        if r.get("format")!=FORMAT or r.get("month")!=month:continue
        if r.get("bindings")!=bindings:continue
        P.require(r.get("formal_market_files_written") is False
            and r.get("append_authorized") is False and r.get("qmt_download_calls")==0,
            "RESIDUAL_PRIOR_RECEIPT_FLAGS")
        records=r["records"]
        n=sum(x["status"] in CANDIDATE_STATUSES for x in records)
        P.require(n==r["private_candidates"] and bool(n)==bool(r["candidate_sha256"]),
                  "RESIDUAL_PRIOR_COUNT")
        if n:P.require(C.digest(path.parent/"1min-review.parquet")==r["candidate_sha256"],
                       "RESIDUAL_PRIOR_CANDIDATE_SHA")
        for x in records:
            k=(x["day"],x["symbol"])
            P.require(k not in done and k[0][:7]==month and classes.get(k) in TARGETS
                and x["prior_class"]==classes[k],"RESIDUAL_PRIOR_KEY")
            done[k]=x
    return done

def emit(status,**kw):
    print("RESIDUAL_MINUTE_REVIEW="+json.dumps(dict(status=status,
        formal_market_files_written=False,qmt_download_calls=0,
        append_authorized=False,**kw),sort_keys=True),flush=True)

def run(root,module,month):
    if daily_priority_window():
        emit("DAILY_UPDATE_PRIORITY_WINDOW",month=month);return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import pyarrow as pa
    import pyarrow.parquet as pq
    import local_layout as L
    import update_market as U
    import market_month_storage as S
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    import qmt_backtest_bulk_private as Q
    import qmt_1m_probe as N
    import reconcile_paid241_nov_day_exceptions as E
    from xtquant import xtdata
    source=Path(U.__file__).resolve()
    P.require(source==module/"update_market.py" and L.hash_file(source)==GATE_SHA,
              "RESIDUAL_PRODUCTION_GATE")
    work=module/"work"/"backtest_targeted_repair";workspace=work.parent/"market_update"
    P.require(work.is_dir() and not any(p.is_symlink() for p in (work,*work.parents))
        and U.LIVE.WORK.resolve()==work.parent,"RESIDUAL_WORK_SCOPE")
    base=L.storage_root(root)
    with U.LIVE.exclusive_writer():
        if daily_priority_window():
            emit("DAILY_UPDATE_PRIORITY_WINDOW",month=month);return 75
        P.require(not list(workspace.glob("intent-*.json")),"RESIDUAL_WRITER_INTENT")
        report_path=work/"minute-exact-review.json"
        P.require(L.hash_file(report_path)==REPORT_SHA,"RESIDUAL_REPORT_PIN")
        _,_,jobs,report=P.plan(work)
        classes=C.classify_keys(work,jobs,report)
        day_file=M.month_path(base,"day",month);minute_file=M.month_path(base,"1min",month)
        day_sha=report["day_sha256"][month];minute_sha=report["minute_sha256"][month]
        P.require(L.hash_file(day_file)==day_sha and L.hash_file(minute_file)==minute_sha,
                  "RESIDUAL_FORMAL_SOURCE_STALE")
        state=S.state_for(root,workspace=workspace)
        P.require(state["periods"]["1min"][month]["sha256"]==minute_sha,
                  "RESIDUAL_MINUTE_LEDGER")
        calibration_path=U.P.BASE/"calibration"/"latest.json"
        calibration=S._json(calibration_path)
        calibration_sha=U.P.sha_bytes(U.P.canonical(calibration))
        P.require(calibration.get("calibration_passed") is True and
                  calibration_sha==state["qmt_calibration_sha256"],"RESIDUAL_CALIBRATION")
        bindings=dict(report_sha256=REPORT_SHA,day_sha256=day_sha,minute_sha256=minute_sha,
            gate_sha256=GATE_SHA,calibration_sha256=calibration_sha)
        done=prior_records(work,month,bindings,classes)
        keys=select_keys(classes,month,done)
        emit("PLAN",month=month,already_reviewed=len(done),selected=len(keys),
             date_unavailable_excluded=EXPECTED[month]["QMT_DATE_UNAVAILABLE"])
        if not keys:
            emit("ALREADY_REVIEWED",month=month,counts=dict(Counter(x["status"] for x in done.values())),
                grid_counts=dict(Counter(x.get("grid","NOT_READ") for x in done.values())),
                total_reviewed=len(done));return 0
        P.require(not any(M.minute_groups(minute_file,set(keys)).values()),"RESIDUAL_KEY_ALREADY_PRESENT")
        refs,actual_day=M.day_rows(base,month)
        P.require(actual_day==day_sha,"RESIDUAL_DAY_CHANGED")
        records=[];tables=[]
        for d,s in keys:
            if daily_priority_window():break
            rec=dict(day=d,symbol=s,prior_class=classes[(d,s)])
            try:
                ref=refs.get((d,s));P.require(H.valid(ref or {}),"RESIDUAL_NO_POSITIVE_DAY")
                day=date.fromisoformat(d);code=P.code(s)
                frame=Q.read_qmt(xtdata,[code],"1m",day,day).get(code)
                rec.update(inspect_frame(frame,day,Q,N))
                if rec["grid"]!="EXACT_241":
                    rec["status"]="GRID_STILL_UNRESOLVED"
                else:
                    raw=N.normalize_frame(frame,code,day,day)
                    U.P.validate_full_days(raw,[day],code)
                    rec["raw_normalized_sha256"]=hashlib.sha256(Q.canonical(raw)).hexdigest()
                    status,table=replay(U,E,M,raw,code,day,ref,calibration,
                        U.BJ_DAILY_GATE if s.startswith("BJ") else None)
                    rec["status"]=status
                    tables.append(table)
            except Exception as exc:
                # Don't print private prices or arbitrary provider error strings.
                msg=str(exc)
                known=msg if msg.startswith(("RESIDUAL_","Independent official DAY ","QMT materialized ","QMT zero-turnover ")) else type(exc).__name__
                rec.update(status="STILL_UNRESOLVED",reason=known[:160])
            records.append(rec)
            print("RESIDUAL_MINUTE_KEY="+json.dumps({k:v for k,v in rec.items()
                if k not in ("missing_slots","offgrid_slots")},sort_keys=True),flush=True)
        P.require(L.hash_file(day_file)==day_sha and L.hash_file(minute_file)==minute_sha
            and L.hash_file(report_path)==REPORT_SHA and L.hash_file(source)==GATE_SHA
            and U.P.sha_bytes(U.P.canonical(S._json(calibration_path)))==calibration_sha,
            "RESIDUAL_INPUT_CHANGED")
        if records:
            folder=work/("residual-minute-review-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
            folder.mkdir()
            digest=None
            if tables:
                table=pa.concat_tables(tables)
                P.require(table.num_rows==241*len(tables) and table.schema==S.SCHEMA,
                          "RESIDUAL_CANDIDATE_SCHEMA")
                p=folder/"1min-review.parquet"
                pq.write_table(table,p,compression="zstd")
                digest=L.hash_file(p)
            receipt=dict(format=FORMAT,month=month,bindings=bindings,records=records,
                private_candidates=len(tables),candidate_sha256=digest,append_authorized=False,
                formal_market_files_written=False,qmt_download_calls=0)
            S._save(folder/"receipt.json",receipt)
            emit("PRIVATE_REVIEW_SAVED",month=month,receipt_path=str(folder/"receipt.json"),
                receipt_sha256=L.hash_file(folder/"receipt.json"),candidate_sha256=digest,
                attempted=len(records),private_candidates=len(tables))
        all_records=list(done.values())+records
        emit("PARTIAL_DEFERRED" if len(records)<len(keys) else "REVIEW_COMPLETE",month=month,
            total_reviewed=len(all_records),remaining_unreviewed=len(keys)-len(records),
            counts=dict(Counter(x["status"] for x in all_records)),
            grid_counts=dict(Counter(x.get("grid","NOT_READ") for x in all_records)))
        return 75 if len(records)<len(keys) else 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,type=Path)
    p.add_argument("--module",required=True,type=Path)
    p.add_argument("--month",required=True,choices=tuple(EXPECTED))
    a=p.parse_args()
    return run(a.root,a.module,a.month)

if __name__=="__main__":sys.exit(main())
