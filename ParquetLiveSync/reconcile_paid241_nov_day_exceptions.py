#!/usr/bin/env python3
"""Classify November DAY discrepancies without modifying native quotes/trades.
The previous preflight retained 30 examples only, so stream the sealed candidate
once to recover the complete 317-key exception set. Compare all six fields, traded
bars only, opening quote/trade, and SHA-pinned old 240 backup for those keys.
Seal the full exception manifest for migration, not just another aggregate count.
No formal files, ledger, schedule, or QMT cache are changed.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import local_layout as L
import market_month_storage as S
import paid241_repair_inventory_readonly as I
import prepare_paid241_nov_replacement as P
import qmt_backtest_bulk_private as B

FORMAT="paid241_nov_full_day_exception_manifest_v1"
DAY_SHA="71c8dd005ef651f6a3f8bdbe0206ef9671242df9efc84e8143dd51dad50386ba"
EXPECTED=99098
EXPECTED_EXCEPTIONS=317
FIELDS=("open","high","low","close","volume","amount")

def aggregate(rows):
    if not rows:
        return None
    ordered=sorted(rows,key=lambda r:r["ts"])
    return {"open":float(ordered[0]["open"]),
            "high":max(float(r["high"]) for r in ordered),
            "low":min(float(r["low"]) for r in ordered),
            "close":float(ordered[-1]["close"]),
            "volume":math.fsum(float(r["volume"]) for r in ordered),
            "amount":math.fsum(float(r["amount"]) for r in ordered)}

def differences(actual,reference):
    if actual is None or reference is None:
        return ["REFERENCE_OR_TRADES_MISSING"]
    bad=[]
    for field in FIELDS:
        value,expected=float(actual[field]),float(reference[field])
        if not math.isclose(value,expected,
            rel_tol=.03 if field in ("volume","amount") else .006,
            abs_tol={"volume":200.,"amount":1000.}.get(field,.04)):
            bad.append(field)
    if actual["high"]>reference["high"]+.005:
        bad.append("high_envelope")
    if actual["low"]<reference["low"]-.005:
        bad.append("low_envelope")
    return bad

def exception_detail(rows,ref,reason):
    ordered=sorted(rows,key=lambda r:r["ts"])
    traded=[r for r in ordered if r["volume"]>0 and r["amount"]>0]
    full,trade=aggregate(ordered),aggregate(traded)
    fd,td=differences(full,ref),differences(trade,ref)
    price_only={"open","high","low","high_envelope","low_envelope"}
    quote_only=bool(fd) and set(fd)<=price_only and not td
    opening=ordered[0]
    return {"reason":reason,"classification":
            "ZERO_TURNOVER_QUOTE_ONLY" if quote_only else "UNRESOLVED_DAY_DIFFERENCE",
            "all_241":full,"positive_turnover_only":trade,
            "reference_day":{k:float(ref[k]) for k in FIELDS} if ref else None,
            "all_field_differences":fd,"traded_field_differences":td,
            "opening_0930":{k:float(opening[k]) for k in FIELDS},
            "zero_turnover_rows":len(ordered)-len(traded)}

def run(root,workspace,work,emit=print):
    import pyarrow.parquet as pq
    from update_market import verify_materialized_ohlc
    work=B.check_work(work)
    workspace=Path(workspace)
    folder=work/"repair_241_month"
    candidate=folder/(P.MONTH+".parquet")
    day=L.storage_root(root)/"day"/(P.MONTH+".parquet")
    old=workspace/"backups"/(P.MONTH+"-"+P.OLD[:16]+".parquet")
    ledger=workspace/"commits.json"
    out=folder/"2026-11-day-exceptions.json"
    I.require(not folder.is_symlink() and not out.is_symlink(),
              "NOV_EXCEPTION_OUTPUT_UNSAFE")
    inputs={str(candidate):P.CANDIDATE,str(day):DAY_SHA,str(old):P.OLD}
    for name,sha in inputs.items():
        path=Path(name)
        I.require(path.is_file() and not path.is_symlink() and L.hash_file(path)==sha,
                  "NOV_EXCEPTION_INPUT_SHA_DRIFT:"+name)
    I.require(L.hash_file(S.target_path(root,P.MONTH))==P.OLD,
              "NOV_EXCEPTION_FORMAL_MONTH_CHANGED")
    ledger_sha=L.hash_file(ledger)
    if out.exists():
        doc=json.loads(out.read_bytes())
        I.require(doc.get("format")==FORMAT and doc.get("input_sha256")==inputs
                  and doc.get("ledger_sha256")==ledger_sha
                  and len(doc.get("exceptions",[]))==EXPECTED_EXCEPTIONS
                  and doc.get("market_files_written") is False,
                  "NOV_EXCEPTION_EXISTING_MANIFEST_CHANGED")
        return {k:v for k,v in doc.items() if k!="exceptions"} | {"manifest":str(out),"manifest_sha256":L.hash_file(out),"reused":True}
    refs=P.day_reference(pq.read_table(day,columns=list(L.COLS)).to_pylist())
    seen=set()
    details={}
    with pq.ParquetFile(candidate) as reader:
        I.require(reader.schema_arrow==S.SCHEMA and reader.metadata.num_rows==EXPECTED*241,
                  "NOV_EXCEPTION_CANDIDATE_FOOTER")
        for i in range(reader.num_row_groups):
            groups=defaultdict(list)
            for r in reader.read_row_group(i).to_pylist():
                key=(L.market_ts_day(r["ts"]).isoformat(),L.normal_symbol(r["symbol"]))
                groups[key].append(r)
            for key,rows in groups.items():
                I.require(key not in seen and len(rows)==241,"NOV_EXCEPTION_CANDIDATE_STOCKDAY")
                seen.add(key)
                rows.sort(key=lambda r:r["ts"])
                ref=refs.get(key)
                try:
                    if ref is None: raise ValueError("DAY_REFERENCE_MISSING")
                    verify_materialized_ohlc(rows,ref)
                except ValueError as e:
                    details[key]=exception_detail(rows,ref,str(e))
            if (i+1)%1000==0:
                emit("NOV_EXCEPTION_PROGRESS="+str(len(seen)))
    I.require(len(seen)==EXPECTED and len(details)==EXPECTED_EXCEPTIONS,
              "NOV_EXCEPTION_PRIOR_PREFLIGHT_RESULT_CHANGED")
    # Old file is not ordered by the same row groups. Stream once and retain
    # only the exact exception keys, not the whole market month in memory.
    old_rows=defaultdict(list)
    wanted_symbols={s for _,s in details}
    with pq.ParquetFile(old) as reader:
        for batch in reader.iter_batches(batch_size=65536,columns=list(L.COLS)):
            for r in batch.to_pylist():
                symbol=L.normal_symbol(r["symbol"])
                if symbol not in wanted_symbols: continue
                key=(L.market_ts_day(r["ts"]).isoformat(),symbol)
                if key in details: old_rows[key].append(r)
    I.require(set(old_rows)==set(details),"NOV_EXCEPTION_OLD_KEY_MISSING")
    counts=Counter()
    for key,entry in details.items():
        rows=old_rows[key]
        I.require(len(rows)==240,"NOV_EXCEPTION_OLD_STOCKDAY_NOT_240")
        I.stockday_counts_from_rows(((r["ts"],r["symbol"]) for r in rows),P.MONTH,old=True)
        entry["day"],entry["symbol"]=key
        entry["old_240"]=aggregate(rows)
        entry["old_240_field_differences"]=differences(entry["old_240"],entry["reference_day"])
        counts[entry["classification"]]+=1
    for name,sha in inputs.items():
        I.require(L.hash_file(name)==sha,"NOV_EXCEPTION_INPUT_CHANGED_DURING_READ")
    I.require(L.hash_file(ledger)==ledger_sha and L.hash_file(S.target_path(root,P.MONTH))==P.OLD,
              "NOV_EXCEPTION_FORMAL_CHANGED")
    doc={"format":FORMAT,"status":"NOV_FULL_EXCEPTION_MANIFEST_SEALED",
         "input_sha256":inputs,"ledger_sha256":ledger_sha,
         "strict_day_pass":EXPECTED-EXPECTED_EXCEPTIONS,
         "exception_count":len(details),"classification_counts":dict(counts),
         "market_files_written":False,"market_task_changed":False,
         "formal_replacement_authorized":False,
         "reference_is_formal_day_not_independently_certified":True,
         "exceptions":[details[k] for k in sorted(details)]}
    B._write_once(out,B.canonical(doc))
    return {k:v for k,v in doc.items() if k!="exceptions"} | {"manifest":str(out),"manifest_sha256":L.hash_file(out),"reused":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    try:
        result=run(a.root,a.workspace,a.bulk_work)
        print("NOV_DAY_EXCEPTION_RESULT="+json.dumps(result,sort_keys=True),flush=True)
        return 0
    except Exception as e:
        print("NOV_DAY_EXCEPTION_STOP="+json.dumps({"reason":str(e),"market_files_written":False},sort_keys=True),flush=True)
        return 3

if __name__=="__main__":
    raise SystemExit(main())
