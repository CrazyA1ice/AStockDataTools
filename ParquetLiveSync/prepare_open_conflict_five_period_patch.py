#!/usr/bin/env python3
"""Consolidate exact narrow-opening recovery receipts into five private patches.

No QMT call or formal replacement. Recheck original price/turnover gates,
current file/ledger bindings, all selected keys and all derived collisions.
Keep each month separate for the existing transactional staging workflow.
"""
from collections import defaultdict
from datetime import datetime
import argparse,json,sys
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_closeout as C
from recheck_exact_open_conflicts import (
    MONTHS,GATE_SHA,OPEN_ERROR,ADVISORY,daily_priority_window,
)
import backtest_exact_gap_transaction_prepare as T

KIND="CONFIRMED_ZERO_TURNOVER_OPEN_CLOSE_HISTORY"
READY="VERIFIED_PRIVATE_NARROW_OPEN_CANDIDATE"

def receipt_keys(doc,month,day_sha,minute_sha,report_sha,classes):
    P.require(doc.get("format")=="open_conflict_recheck_v1"
        and doc.get("month")==month and doc.get("day_sha256")==day_sha
        and doc.get("minute_sha256")==minute_sha and doc.get("minute_report_sha256")==report_sha
        and doc.get("gate_sha256")==GATE_SHA
        and doc.get("formal_market_files_written") is False
        and doc.get("append_authorized") is False and doc.get("qmt_download_calls")==0,
        "OPEN_PATCH_RECEIPT_BINDING")
    attempted=set();verified=set()
    for row in doc["records"]:
        key=(row["day"],row["symbol"])
        P.require(key not in attempted and key[0][:7]==month
            and classes.get(key)=="OPEN_PRICE_CONFLICT","OPEN_PATCH_KEY_SCOPE")
        attempted.add(key)
        if row.get("status")==READY:
            P.require(row.get("advisory")==dict(classification=ADVISORY,
                reason=OPEN_ERROR,symbol=key[1]),"OPEN_PATCH_ADVISORY")
            verified.add(key)
        else:P.require(row.get("status")=="STILL_UNRESOLVED","OPEN_PATCH_STATUS")
    P.require(len(verified)==doc["private_candidates"] and
        bool(verified)==bool(doc.get("candidate_sha256")),"OPEN_PATCH_CANDIDATE_COUNT")
    return attempted,verified

def verify_rows(U,M,key,rows,ref):
    P.require(len(rows)==241 and M.grid_type(rows)=="NATIVE_241"
        and {M.key(r) for r in rows}=={key},"OPEN_PATCH_GRID")
    try:U.verify_materialized_ohlc(rows,ref)
    except ValueError as exc:
        P.require(str(exc)==OPEN_ERROR,"OPEN_PATCH_NOT_OPEN_ONLY:"+str(exc))
    else:raise ValueError("OPEN_PATCH_STRICT_NOW_PASSES")
    U.verify_materialized_ohlc(rows,ref,first_traded_open=True)

def run(root,module,month,stage_november=False):
    P.require(month in MONTHS and (not stage_november or month=="2026-11"),"OPEN_PATCH_MONTH")
    if daily_priority_window():
        print("OPEN_PATCH_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import pyarrow as pa
    import pyarrow.parquet as pq
    import local_layout as L
    import update_market as U
    import market_month_storage as S
    import market_derived_cycles as D
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    import migrate_paid241_nov as N
    P.require(Path(U.__file__).resolve()==module/"update_market.py"
        and L.hash_file(Path(U.__file__))==GATE_SHA,"OPEN_PATCH_PRODUCTION_GATE")
    work=module/"work"/"backtest_targeted_repair";workspace=work.parent/"market_update"
    P.require(work.is_dir() and not any(p.is_symlink() for p in (work,*work.parents))
        and U.LIVE.WORK.resolve()==work.parent,"OPEN_PATCH_WORK_SCOPE")
    base=L.storage_root(root)
    with U.LIVE.exclusive_writer():
        if daily_priority_window():
            print("OPEN_PATCH_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
        P.require(not list(workspace.glob("intent-*.json")),"OPEN_PATCH_WRITER_INTENT")
        report_path=work/"minute-exact-review.json";report_sha=L.hash_file(report_path)
        _,_,jobs,report=P.plan(work);classes=C.classify_keys(work,jobs,report)
        expected={k for k,v in classes.items() if k[0][:7]==month and v=="OPEN_PRICE_CONFLICT"}
        refs,day_sha=M.day_rows(base,month)
        formal={p:M.month_path(base,p,month) for p in T.PERIOD_COUNTS}
        hashes={p:L.hash_file(path) for p,path in formal.items()}
        P.require(day_sha==report["day_sha256"][month]
            and hashes["1min"]==report["minute_sha256"][month],"OPEN_PATCH_SOURCE_STALE")
        state=S.state_for(root,workspace=workspace);derived=D._ledger(root,workspace)
        P.require(state["periods"]["1min"][month]["sha256"]==hashes["1min"],
            "OPEN_PATCH_MINUTE_LEDGER")
        for p in D.PERIODS:
            e=derived["months"][p][month]
            P.require(e["sha256"]==hashes[p] and e["source_month_sha256"]==hashes["1min"],
                "OPEN_PATCH_DERIVED_LEDGER:"+p)
        P.require((workspace/"four_cycle_paid_rules.json").is_file(),"OPEN_PATCH_SEALED_RULES_REQUIRED")
        rules=N.read_rules(root,workspace,state)["periods"]
        attempted=set();all_rows={};sources=[]
        for path in sorted(work.glob("open-conflict-recheck-*/receipt.json")):
            doc=P.load(path)
            if doc.get("month")!=month or doc.get("minute_sha256")!=hashes["1min"]:continue
            digest=L.hash_file(path)
            tries,verified=receipt_keys(doc,month,day_sha,hashes["1min"],report_sha,classes)
            P.require(not attempted&tries,"OPEN_PATCH_DUPLICATE_ATTEMPT")
            attempted.update(tries)
            candidate=path.parent/"1min-candidates.parquet"
            groups=defaultdict(list)
            if verified:
                P.require(C.digest(candidate)==doc["candidate_sha256"],"OPEN_PATCH_CANDIDATE_SHA")
                with pq.ParquetFile(candidate) as pf:
                    P.require(pf.schema_arrow==S.SCHEMA and pf.metadata.num_rows==241*len(verified),
                        "OPEN_PATCH_CANDIDATE_SCHEMA_COUNT")
                    for batch in pf.iter_batches(batch_size=65536):
                        for row in batch.to_pylist():groups[M.key(row)].append(row)
                P.require(set(groups)==verified and C.digest(candidate)==doc["candidate_sha256"],
                    "OPEN_PATCH_CANDIDATE_KEYS")
                for key,rows in groups.items():
                    P.require(H.valid(refs.get(key,{}) or {}),"OPEN_PATCH_POSITIVE_DAY")
                    rows.sort(key=lambda r:r["ts"])
                    verify_rows(U,M,key,rows,refs[key]);all_rows[key]=rows
            P.require(L.hash_file(path)==digest,"OPEN_PATCH_RECEIPT_CHANGED")
            sources.append(dict(path=str(path),receipt_sha256=digest,
                candidate_sha256=doc.get("candidate_sha256"),stockdays=len(verified)))
        P.require(attempted==expected,"OPEN_PATCH_QUEUE_NOT_COMPLETE:"+str(len(expected-attempted)))
        if not all_rows:
            print("OPEN_PATCH_RESULT="+json.dumps(dict(month=month,attempted=len(attempted),
                verified=0,formal_market_files_written=False,qmt_download_calls=0)),flush=True);return 0
        keys=set(all_rows)
        P.require(not any(any(M.minute_groups(path,keys).values()) for path in formal.values()),
            "OPEN_PATCH_FORMAL_KEY_COLLISION")
        patches={p:[] for p in T.PERIOD_COUNTS}
        for key in sorted(keys):
            rows=all_rows[key];patches["1min"].extend(rows)
            for p in D.PERIODS:
                rule=rules[p];bars=D.aggregate_stock_day(rows,p,one_minute_offset_ms=0,
                    period_label_shift_ms=rule["timestamp_shift_from_1min_last_ms"],
                    volume_factor=rule["volume_factor"],amount_factor=rule["amount_factor"])
                P.require(len(bars)==T.PERIOD_COUNTS[p] and {M.key(r) for r in bars}=={key},
                    "OPEN_PATCH_AGGREGATION")
                patches[p].extend(bars)
        P.require(L.hash_file(report_path)==report_sha and
            L.hash_file(M.month_path(base,"day",month))==day_sha and
            L.hash_file(Path(U.__file__))==GATE_SHA and
            all(L.hash_file(path)==hashes[p] for p,path in formal.items()),
            "OPEN_PATCH_SOURCE_CHANGED")
        out=work/("exact-five-period-patch-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
        folder=out/month;folder.mkdir(parents=True)
        files={}
        for p,rows in patches.items():
            path=folder/(p+".parquet")
            pq.write_table(pa.Table.from_pylist(rows,schema=S.SCHEMA),path,compression="zstd")
            files[p]=dict(path=str(path),rows=len(rows),sha256=L.hash_file(path))
        rec=dict(month=month,stockdays=len(keys),keys=[list(k) for k in sorted(keys)],
            formal_sha256=hashes,day_sha256=day_sha,patches=files,
            existing_derived_conflicts={},append_only_ready=True)
        doc=dict(format="backtest_exact_five_period_patch_v1",repair_kind=KIND,
            stockdays=len(keys),months=[rec],source_receipts=sources,run_dir=str(out),
            production_gate_sha256=GATE_SHA,minute_report_sha256=report_sha,
            formal_market_files_written=False,qmt_download_calls=0,append_only_ready=True)
        S._save(out/"receipt.json",doc)
        print("OPEN_PATCH_RESULT="+json.dumps(dict(month=month,attempted=len(attempted),
            verified=len(keys),still_unresolved=len(attempted)-len(keys),
            patch_dir=str(out),patch_receipt_sha256=L.hash_file(out/"receipt.json"),
            rows={p:v["rows"] for p,v in files.items()},formal_market_files_written=False,
            qmt_download_calls=0,october_production_guard_required=month=="2026-10"),sort_keys=True),flush=True)
        if stage_november:
            if daily_priority_window():
                print("OPEN_PATCH_STAGE_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
            T.run(root,work,out,month=month)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,type=Path);p.add_argument("--module",required=True,type=Path)
    p.add_argument("--month",choices=MONTHS,required=True)
    p.add_argument("--stage-november",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.month,a.stage_november)

if __name__=="__main__":sys.exit(main())
