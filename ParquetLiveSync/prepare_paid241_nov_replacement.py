#!/usr/bin/env python3
"""Prepare November replacement from already sealed candidate; no formal swap.
Compare the existing physical DAY file against the 241-minute candidate using
the updater's established OHLCVA acceptance gate. Back up the old 240 file
and ledger, never replace a formal file or enable a scheduled task.
A formal DAY file is not claimed to be an independently certified provider.
"""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
import json,os,shutil
from pathlib import Path

import local_layout as L
import market_month_storage as S
import paid241_repair_inventory_readonly as I

MONTH="2026-11"
OLD="2a04ebf7ab69002834ba48a20208d4db1c8c247caf2f6b4a40808565a6990c82"
CANDIDATE="c778e6c38dd3b8709f5d3190f64651db2dd17917e7ba95ed4abac12281a95473"

def backup_once(source,target,sha):
    source,target=Path(source),Path(target)
    I.require(not target.parent.is_symlink() and not target.is_symlink(),
              "NOV_PREFLIGHT_BACKUP_UNSAFE")
    I.require(source.is_file() and not source.is_symlink() and L.hash_file(source)==sha,
              "NOV_PREFLIGHT_BACKUP_SOURCE_SHA")
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():
        with source.open("rb") as src,target.open("xb") as out:
            shutil.copyfileobj(src,out,1024*1024)
            out.flush()
            os.fsync(out.fileno())
    I.require(L.hash_file(target)==sha,"NOV_PREFLIGHT_BACKUP_SHA_MISMATCH")
    return str(target)

def day_reference(rows):
    out={}
    for r in rows:
        key=(L.market_ts_day(r["ts"]).isoformat(),L.normal_symbol(r["symbol"]))
        I.require(key[0][:7]==MONTH and key not in out,
                  "NOV_PREFLIGHT_DAY_REFERENCE_DUPLICATE_OR_SCOPE")
        out[key]=r
    return out

def compare_group(rows,refs,seen,counts,samples):
    from update_market import verify_materialized_ohlc
    groups=defaultdict(list)
    for r in rows:
        key=(L.market_ts_day(r["ts"]).isoformat(),L.normal_symbol(r["symbol"]))
        groups[key].append(r)
    for key,part in groups.items():
        I.require(key not in seen,"NOV_PREFLIGHT_DUPLICATE_STOCKDAY")
        seen.add(key)
        part.sort(key=lambda r:r["ts"])
        I.stockday_counts_from_rows(((r["ts"],r["symbol"]) for r in part),MONTH,old=False)
        reason=None
        if key not in refs:
            reason="DAY_REFERENCE_MISSING"
        else:
            try:
                verify_materialized_ohlc(part,refs[key])
            except ValueError as e:
                reason=str(e)
        counts[reason or "PASS"]+=1
        if reason and len(samples)<30:
            samples.append({"day":key[0],"symbol":key[1],"reason":reason})

def run(root,workspace,work,emit=print):
    import pyarrow.parquet as pq
    import qmt_backtest_bulk_private as B
    from build_paid241_nov_private_candidate import FORMAT,EXPECTED_ROWS,EXPECTED_STOCKDAYS
    work=B.check_work(work)
    workspace=Path(workspace)
    old_keys,old_sha=I.old_month(root,workspace,MONTH)
    I.require(old_sha==OLD and len(old_keys)==EXPECTED_STOCKDAYS,
              "NOV_PREFLIGHT_OLD_SHA_OR_COUNT")
    ledger=workspace/"commits.json"
    I.require(ledger.is_file() and not ledger.is_symlink()
              and not list(workspace.glob("intent-*.json")),"NOV_PREFLIGHT_LEDGER_OR_INTENT")
    ledger_sha=L.hash_file(ledger)
    candidate=work/"repair_241_month"/(MONTH+".parquet")
    receipt=candidate.with_suffix(".receipt.json")
    I.require(candidate.is_file() and not candidate.is_symlink() and receipt.is_file()
              and not receipt.is_symlink() and not candidate.parent.is_symlink(),
              "NOV_PREFLIGHT_PRIVATE_CANDIDATE_MISSING")
    rec=json.loads(receipt.read_bytes())
    I.require(rec.get("format")==FORMAT and rec.get("sha256")==CANDIDATE
              and rec.get("old_240_physical_sha256")==OLD
              and rec.get("rows")==EXPECTED_ROWS and rec.get("stockdays")==EXPECTED_STOCKDAYS
              and L.hash_file(candidate)==CANDIDATE,"NOV_PREFLIGHT_CANDIDATE_SHA_OR_RECEIPT")
    daily=L.storage_root(root)/"day"/(MONTH+".parquet")
    I.require(daily.is_file() and not daily.is_symlink(),"NOV_PREFLIGHT_FORMAL_DAY_FILE_MISSING")
    day_sha=L.hash_file(daily)
    t=pq.read_table(daily,columns=list(L.COLS))
    L.validate_schema(t.schema)
    refs=day_reference(t.to_pylist())
    seen=set()
    counts=Counter()
    samples=[]
    reader=pq.ParquetFile(candidate)
    try:
        I.require(reader.schema_arrow==S.SCHEMA and reader.metadata.num_rows==EXPECTED_ROWS,
                  "NOV_PREFLIGHT_CANDIDATE_FOOTER")
        for i in range(reader.num_row_groups):
            compare_group(reader.read_row_group(i).to_pylist(),refs,seen,counts,samples)
            if (i+1)%1000==0:
                emit(f"NOV_PREFLIGHT_PROGRESS groups={i+1}/{reader.num_row_groups} stockdays={len(seen)}")
    finally:
        reader.close()
    I.require(seen==old_keys and sum(counts.values())==EXPECTED_STOCKDAYS,
              "NOV_PREFLIGHT_EXACT_STOCKDAY_CONSERVATION")
    I.require(L.hash_file(candidate)==CANDIDATE and L.hash_file(daily)==day_sha
              and L.hash_file(ledger)==ledger_sha,"NOV_PREFLIGHT_INPUT_CHANGED")
    old=S.target_path(root,MONTH)
    backups=workspace/"backups"
    physical_backup=backup_once(old,backups/(MONTH+"-"+OLD[:16]+".parquet"),OLD)
    ledger_backup=backup_once(ledger,backups/("commits-before-paid241-"+ledger_sha[:16]+".json"),ledger_sha)
    return {"status":"NOV_PRE_REPLACEMENT_DAY_COMPARISON_AND_BACKUPS",
            "stockdays":len(seen),"day_gate_pass":counts["PASS"],
            "day_gate_nonpass":len(seen)-counts["PASS"],"day_gate_counts":dict(counts),
            "examples":samples,"candidate_sha256":CANDIDATE,
            "formal_day_sha256":day_sha,"formal_day_independent_provider_certified":False,
            "physical_backup":physical_backup,"ledger_backup":ledger_backup,
            "formal_parquet_written":False,"market_task_changed":False,
            "derived_cycles_rebuilt":False,"physical_replacement_authorized":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    try:
        report=run(a.root,a.workspace,a.bulk_work)
        print("NOV_PRE_REPLACEMENT="+json.dumps(report,sort_keys=True),flush=True)
        return 0
    except Exception as e:
        print("NOV_PRE_REPLACEMENT_STOP="+json.dumps({"reason":str(e),
             "formal_parquet_written":False,"market_task_changed":False}),flush=True)
        return 3

if __name__=="__main__":
    raise SystemExit(main())
