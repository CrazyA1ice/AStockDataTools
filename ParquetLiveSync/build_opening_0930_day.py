#!/usr/bin/env python3
"""Materialize one complete accepted daily 241 candidate as private 09:30 observations.

General daily reader with explicit scheduled receipt and SHA; the initial
Dec15 acceptance additionally requires exact source, symbol and pilot parity.
No QMT, no downloads, no production writes or historical backfill.
"""
from __future__ import annotations
import argparse,hashlib,json,re,sys
from collections import Counter
from datetime import date
from pathlib import Path
import audit_etf_index_inventory as A
import audit_market_quarantine_readonly as AUDIT
import extract_opening_0930_pilot as P

FORMAT="opening_0930_daily_observations_v1"
PILOT_SHA="83497dd88db6bf3a25b2e0837f44348ff41c818386be882d1badf33454f2a686"
META_SHA="a20fa936e0c2f1b63e2bb6cf45c293c01c3b2511716a8eb99b899ef1d8fbed9d"
ACCEPTED_SHA="ab777a51ccadad2cc5a1270b45da1425642659624c90fabf07b8e4163b267b1a"
EXPECTED_SHA="71fb981e1bf8ce1db19a514363dadf784b34c7a7ba8337b2e77a01f3e1c56422"
MAX_STOCKS=10000
GROUP_BATCH=64
need=P.need

def symbols_sha(symbols):
    raw=(json.dumps(sorted(symbols),sort_keys=True,ensure_ascii=False,
        separators=(",",":"),allow_nan=False)+"\n").encode("utf-8")
    return hashlib.sha256(raw).hexdigest()

def partition(rows,meta):
    accepted={r["symbol"] for r in rows}
    bad=meta["quarantined"];n=meta["stock_days_accepted"];expected=meta["expected_stock_days"]
    need(type(n) is int and 0<n<=MAX_STOCKS and type(expected) is int
        and isinstance(bad,dict) and len(rows)==len(accepted)==n
        and not accepted&set(bad) and n+len(bad)==expected
        and all(P.SYMBOL.fullmatch(c) for c in accepted|set(bad)),"DAILY_SYMBOL_PARTITION")
    p=dict(expected=expected,accepted=n,quarantine=len(bad),
        accepted_symbol_sha256=symbols_sha(accepted),expected_symbol_sha256=symbols_sha(accepted|set(bad)))
    need(meta["exact_symbol_partition"]==p,"DAILY_SYMBOL_PIN")
    return p

def extract_all(pf,day,n):
    import pyarrow as pa
    expected=pa.schema([("ts",pa.int64()),("symbol",pa.string()),*[(f,pa.float64()) for f in P.FIELDS]])
    need(type(n) is int and 0<n<=MAX_STOCKS and pf.schema_arrow==expected
        and pf.num_row_groups==n and pf.metadata.num_rows==241*n,"DAILY_LAYOUT")
    result=[]
    for start in range(0,n,GROUP_BATCH):
        indices=list(range(start,min(n,start+GROUP_BATCH)))
        need(all(pf.metadata.row_group(i).num_rows==241 for i in indices),"DAILY_GROUP_LAYOUT")
        batch=pf.read_row_groups(indices,use_threads=False).to_pylist()
        need(len(batch)==241*len(indices),"DAILY_BATCH_ROWS")
        result.extend(P.extract(batch[i:i+241],day) for i in range(0,len(batch),241))
    return result

def sample_parity(rows,sample):
    indexes=P.sample_indexes(len(rows),60)
    need(len(sample)==60 and sample==[rows[i] for i in indexes],"PILOT_PARITY")
    return True

def run(module,day,receipt_relative,run_sha):
    import pyarrow as pa
    import pyarrow.parquet as pq
    module=A.safe(module)
    need(re.fullmatch(r"[0-9a-f]{64}",run_sha) is not None,"RUN_SHA")
    report=AUDIT.audit(module,day.isoformat(),run_sha,False,receipt_relative=receipt_relative)
    need(report["stage_exit_code"]==0 and report["minute_grid_contract"]==P.CONTRACT
        and 0<report["accepted"]<=MAX_STOCKS,"DAILY_RUN_SCOPE")
    src=A.safe(module/"work"/"market_update"/"daily"/(day.isoformat()+".parquet"))
    meta_path=A.safe(src.with_suffix(".json"))
    raw=AUDIT.bounded_bytes(meta_path);meta_sha=hashlib.sha256(raw).hexdigest()
    meta=json.loads(raw.decode("utf-8-sig"));source_sha=meta["sha256"]
    need(re.fullmatch(r"[0-9a-f]{64}",source_sha) and P.sha(src)==source_sha
        and meta["date"]==day.isoformat() and meta["stock_days_accepted"]==report["accepted"]
        and meta["expected_stock_days"]==report["expected"] and len(meta["quarantined"])==report["quarantined"],
        "DAILY_SOURCE_PIN")
    if day==P.DAY:
        need(run_sha==P.RUN_SHA and source_sha==P.SOURCE_SHA and meta_sha==META_SHA
            and report["accepted"]==5574 and report["quarantined"]==3,"DEC15_PIN")
    with pq.ParquetFile(src) as pf:
        rows=extract_all(pf,day,report["accepted"])
    part=partition(rows,meta)
    parity=None
    if day==P.DAY:
        need(part["accepted_symbol_sha256"]==ACCEPTED_SHA and part["expected_symbol_sha256"]==EXPECTED_SHA,
            "DEC15_SYMBOL_PINS")
        pilot=A.safe(module/"work"/"opening-observation-pilot"/"2026-12-15-n60"/"observations.parquet")
        need(P.sha(pilot)==PILOT_SHA,"PILOT_PIN")
        with pq.ParquetFile(pilot) as pf:
            need(pf.schema_arrow==P.schema(),"PILOT_SCHEMA")
            parity=sample_parity(rows,pf.read(use_threads=False).to_pylist())
        need(P.sha(pilot)==PILOT_SHA,"PILOT_CHANGED")
    need(P.sha(src)==source_sha and AUDIT.bounded_bytes(meta_path)==raw,"DAILY_INPUT_CHANGED")
    runpath=AUDIT.secure_receipt_in_work(module/"work",receipt_relative)
    need(P.sha(runpath)==run_sha,"DAILY_RUN_CHANGED")
    table=pa.Table.from_pylist(rows,schema=P.schema())
    out=A.safe(module/"work"/"opening-observations-daily"/(day.isoformat()+"-"+source_sha[:16]))
    out.mkdir(parents=True,exist_ok=True)
    path=A.safe(out/"observations.parquet");receipt=A.safe(out/"receipt.json")
    if path.exists():
        with pq.ParquetFile(path) as pf:
            need(pf.read(use_threads=False).equals(table),"DAILY_OUTPUT_DRIFT")
    else:
        sink=pa.BufferOutputStream();pq.write_table(table,sink,compression="zstd")
        body=sink.getvalue().to_pybytes()
        need(pq.read_table(pa.BufferReader(body)).equals(table),"DAILY_ROUNDTRIP")
        P.write_once(path,body)
    result=dict(format=FORMAT,status="PRIVATE_DAILY_0930_OBSERVATIONS_READY",
        trade_date=day.isoformat(),source_candidate_sha256=source_sha,source_meta_sha256=meta_sha,
        run_receipt_sha256=run_sha,observations_sha256=P.sha(path),observations_path=str(path),
        accepted_observations=len(rows),source_expected=report["expected"],source_quarantined=report["quarantined"],
        excluded_quarantined_symbols=sorted(meta["quarantined"]),
        symbol_partition=part,pilot_sample_parity=parity,
        quality_counts=dict(Counter(r["quality_status"] for r in rows)),
        exchange_counts=dict(Counter(r["symbol"][:2] for r in rows)),
        candidate_price_rows=sum(r["opening_price_candidate"] is not None for r in rows),
        candidate_volume_rows=sum(r["opening_volume_candidate"] is not None for r in rows),
        all_accepted_stockdays_extracted=True,full_market_coverage=False,
        auction_0925_verified=False,auction_units_verified=False,intraday_availability_verified=False,
        execution_authorized=False,qmt_calls=0,formal_files_written=False)
    P.write_once(receipt,json.dumps(result,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode("utf-8"))
    print("OPENING_0930_DAILY="+json.dumps(result,sort_keys=True),flush=True)
    return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--day",type=date.fromisoformat,required=True)
    p.add_argument("--receipt-relative",required=True)
    p.add_argument("--run-sha256",required=True)
    a=p.parse_args();return run(a.module,a.day,a.receipt_relative,a.run_sha256)
if __name__=="__main__":sys.exit(main())
