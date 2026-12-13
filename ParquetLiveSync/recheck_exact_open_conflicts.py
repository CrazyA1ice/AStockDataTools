#!/usr/bin/env python3
"""Target only still-absent exact historical open-price conflicts.

Read existing QMT data with fill_data=False, never download history, never
write formal Parquet. Only the already deployed narrow first-traded-open
exception is eligible, not the broader zero-turnover extrema exception.
A private candidate is NOT an approved patch or a committed stock-day.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date,datetime,timedelta,timezone
import json
from pathlib import Path
import sys
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_closeout as C

OPEN_ERROR="Independent official DAY materialized OHLC discrepancy: open"
ADVISORY="ZERO_TURNOVER_OPEN_WITH_OFFICIAL_TERMINAL_CLOSE"
MONTHS=("2026-10","2026-11")
GATE_SHA="d1f57a8b99ba2ae2fecd80c8be0b01bf7bbc50ee4df68ca301e653d1c104efaf"

def targets(classes,month,limit,already=()):
    P.require(month in MONTHS and type(limit) is int and 1<=limit<=150,"OPEN_RECHECK_SCOPE")
    done=set(already)
    return sorted(k for k,v in classes.items() if k[0][:7]==month
                  and v=="OPEN_PRICE_CONFLICT" and k not in done)[:limit]

def narrow_replay(U,raw,code,day,ref,calibration,bj_gate):
    """Strict old gate must reproduce the exact opening conflict first."""
    args=dict(bj_gate=bj_gate)
    try:
        U.normal_qmt_day(raw,code,day,ref,calibration,
                         allow_zero_turnover_quote_only=False,**args)
    except ValueError as exc:
        P.require(str(exc)==OPEN_ERROR,"OPEN_RECHECK_NOT_SAME_CONFLICT:"+str(exc)[:160])
    else:
        raise ValueError("OPEN_RECHECK_STRICT_NOW_PASSES_DIFFERENT_EVIDENCE")
    notes=[]
    table=U.normal_qmt_day(raw,code,day,ref,calibration,
                          allow_zero_turnover_quote_only=True,day_advisory=notes,**args)
    # Explicitly reject the general historical quote-only exception.
    P.require(len(notes)==1 and notes[0].get("reason")==OPEN_ERROR
              and notes[0].get("classification")==ADVISORY
              and notes[0].get("symbol")==code.split(".")[1]+code.split(".")[0]
              and table.num_rows==241,"OPEN_RECHECK_NARROW_GATE")
    rows=table.to_pylist()
    U.verify_materialized_ohlc(rows,ref,first_traded_open=True)
    return table,notes[0]

def daily_priority_window(now=None):
    china=timezone(timedelta(hours=8))
    now=datetime.now(china) if now is None else now.astimezone(china)
    return (19,25)<=(now.hour,now.minute)<(21,30)

def defer_for_daily_update(month):
    print("OPEN_CONFLICT_RECHECK_DEFERRED="+json.dumps(dict(
        status="DAILY_UPDATE_PRIORITY_WINDOW",month=month,attempted=0,
        private_candidates=0,formal_market_files_written=False,qmt_download_calls=0),
        sort_keys=True),flush=True)
    return 75

def run(root,module,month,limit):
    P.require(month in MONTHS and type(limit) is int and 1<=limit<=150,"OPEN_RECHECK_SCOPE")
    # Before importing any market/QMT component, avoid the scheduled run.
    if daily_priority_window():return defer_for_daily_update(month)
    import pyarrow as pa
    import pyarrow.parquet as pq
    # Production module contains the exact, previously deployed opening fix.
    # Resolve its calibration and work directories, not the temporary checkout.
    module=module.resolve()
    sys.path.insert(0,str(module))
    import update_market as U
    import local_layout as L
    import market_month_storage as S
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    from xtquant import xtdata
    source=Path(U.__file__).resolve()
    P.require(source==module/"update_market.py" and L.hash_file(source)==GATE_SHA,
              "OPEN_RECHECK_DEPLOYED_GATE_CHANGED")
    work=module/"work"/"backtest_targeted_repair"
    P.require(work.is_dir() and not any(p.is_symlink() for p in (work,*work.parents)),
              "OPEN_RECHECK_WORK_SCOPE")
    base=L.storage_root(root);workspace=work.parent/"market_update"
    P.require(U.LIVE.WORK.resolve()==work.parent,"OPEN_RECHECK_CANONICAL_WORK")
    if daily_priority_window():return defer_for_daily_update(month)
    with U.LIVE.exclusive_writer():
        P.require(not list(workspace.glob("intent-*.json")),"OPEN_RECHECK_PENDING_WRITER_INTENT")
        _,_,jobs,report=P.plan(work)
        report_path=work/"minute-exact-review.json";report_sha=L.hash_file(report_path)
        day_file=M.month_path(base,"day",month);minute_file=M.month_path(base,"1min",month)
        day_sha=report["day_sha256"][month];minute_sha=report["minute_sha256"][month]
        P.require(L.hash_file(day_file)==day_sha and L.hash_file(minute_file)==minute_sha,
                  "OPEN_RECHECK_FORMAL_SOURCE_STALE")
        state=S.state_for(root,workspace=workspace)
        P.require(state["periods"]["1min"][month]["sha256"]==minute_sha,
                  "OPEN_RECHECK_FORMAL_LEDGER_STALE")
        classes=C.classify_keys(work,jobs,report)
        # Existing private candidates are not committed, but do not re-read
        # exact cache keys already attempted under this identical gate/source.
        done=set()
        for receipt in work.glob("open-conflict-recheck-*/receipt.json"):
            doc=P.load(receipt)
            if (doc.get("format")!="open_conflict_recheck_v1" or
                doc.get("month")!=month or doc.get("day_sha256")!=day_sha or
                doc.get("minute_sha256")!=minute_sha or doc.get("gate_sha256")!=GATE_SHA):
                continue
            if doc.get("candidate_sha256") is not None:
                P.require(C.digest(receipt.parent/"1min-candidates.parquet")==doc["candidate_sha256"],
                          "OPEN_RECHECK_PRIOR_CANDIDATE_CHANGED")
            done.update((r["day"],r["symbol"]) for r in doc["records"])
        keys=targets(classes,month,limit,done)
        counts=Counter(v for (d,s),v in classes.items() if d[:7]==month)
        print("OPEN_CONFLICT_RECHECK_PLAN="+json.dumps(dict(month=month,
            residual_counts=dict(counts),previous_rechecks=len(done),selected=len(keys),
            formal_market_files_written=False,qmt_download_calls=0),sort_keys=True),flush=True)
        if not keys:return 0
        P.require(not any(M.minute_groups(minute_file,set(keys)).values()),
                  "OPEN_RECHECK_KEY_ALREADY_PRESENT")
        refs,actual_day=M.day_rows(base,month)
        P.require(actual_day==day_sha,"OPEN_RECHECK_DAY_CHANGED")
        calibration=S._json(U.P.BASE/"calibration"/"latest.json")
        P.require(calibration.get("calibration_passed") is True and
                  U.P.sha_bytes(U.P.canonical(calibration))==state["qmt_calibration_sha256"],
                  "OPEN_RECHECK_CALIBRATION_DRIFT")
        records=[];tables=[]
        for d,s in keys:
            if daily_priority_window():break
            rec=dict(day=d,symbol=s)
            try:
                ref=refs.get((d,s));P.require(H.valid(ref or {}),"OPEN_RECHECK_NO_POSITIVE_DAY")
                day=date.fromisoformat(d);code=P.code(s)
                raw=U._native_cache_day(xtdata,code,day)
                table,note=narrow_replay(U,raw,code,day,ref,calibration,
                    U.BJ_DAILY_GATE if s.startswith("BJ") else None)
                rows=table.to_pylist()
                P.require(M.grid_type(rows)=="NATIVE_241" and {M.key(r) for r in rows}=={(d,s)},
                          "OPEN_RECHECK_GRID_OR_KEY")
                tables.append(table)
                rec.update(status="VERIFIED_PRIVATE_NARROW_OPEN_CANDIDATE",advisory=note)
            except Exception as exc:
                rec.update(status="STILL_UNRESOLVED",reason=type(exc).__name__+":"+str(exc)[:220])
            records.append(rec)
            print("OPEN_CONFLICT_RECHECK_KEY="+json.dumps(rec,sort_keys=True),flush=True)
        P.require(L.hash_file(day_file)==day_sha and L.hash_file(minute_file)==minute_sha
                  and L.hash_file(report_path)==report_sha and L.hash_file(source)==GATE_SHA,
                  "OPEN_RECHECK_INPUT_CHANGED")
        folder=work/("open-conflict-recheck-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
        folder.mkdir()
        digest=None
        if tables:
            table=pa.concat_tables(tables)
            P.require(table.num_rows==241*len(tables) and table.schema==S.SCHEMA,
                      "OPEN_RECHECK_CANDIDATE_SCHEMA")
            path=folder/"1min-candidates.parquet"
            pq.write_table(table,path,compression="zstd")
            digest=L.hash_file(path)
        doc=dict(format="open_conflict_recheck_v1",month=month,day_sha256=day_sha,
            minute_sha256=minute_sha,gate_sha256=GATE_SHA,minute_report_sha256=report_sha,
            candidate_sha256=digest,records=records,private_candidates=len(tables),
            formal_market_files_written=False,qmt_download_calls=0,
            append_authorized=False)
        S._save(folder/"receipt.json",doc)
        print("OPEN_CONFLICT_RECHECK_RESULT="+json.dumps(dict(
            **{k:v for k,v in doc.items() if k!="records"},
            attempted=len(records),not_attempted_in_selection=len(keys)-len(records),
            still_unresolved=len(records)-len(tables),
            receipt_path=str(folder/"receipt.json")),sort_keys=True),flush=True)
        return 75 if len(records)<len(keys) else 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,type=Path)
    p.add_argument("--module",required=True,type=Path)
    p.add_argument("--month",choices=MONTHS,required=True)
    p.add_argument("--max-keys",type=int,default=20,help="At most 150 exact keys in one month; cache only")
    a=p.parse_args()
    return run(a.root,a.module,a.month,a.max_keys)

if __name__=="__main__":sys.exit(main())
