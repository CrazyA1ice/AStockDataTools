#!/usr/bin/env python3
"""Publish a separate dated provider-state dataset, never OHLC or prices.

Replay completed receipt batches, retain unknown states, and isolate exact
contradictions against the earlier ST controls. No provider calls.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
import json
import re
import uuid
import pyarrow as pa
import pyarrow.parquet as pq
import backtest_st_history_backfill as B
import backtest_historical_st_evidence as ST
import backtest_exact_gap_source_pilot as P
import local_layout as L
import market_month_storage as S

SCHEMA=pa.schema([("symbol",pa.string()),("d",pa.date32()),("is_st",pa.bool_()),
                  ("trade_status",pa.int8()),("control_conflict",pa.bool_())])
END=date(2026,12,9)
EXPECTED_ROWS=13632328
EXPECTED_SYMBOLS=5209
EXPECTED_LAST_BATCH="b2f1f569b8c7accc86ffb8a1e358a22ce4aa424296141733bc2e3b6ef0a14ab8"
BUFFER_ROWS=16384

def safe(path):
    p=Path(path)
    P.require(not any(x.is_symlink() for x in (p,*p.parents)),"STATE_LINKED_PATH")
    return p

def batch_index(folder,scope):
    index={};hashes={};progress=0
    for path in sorted(folder.glob("batch-*.json")):
        safe(path)
        P.require(re.fullmatch(r"batch-[0-9]+\.json",path.name) and path.stat().st_size<=8*1024*1024,
                  "STATE_BATCH_FILE")
        digest=L.hash_file(path);doc=P.load(path)
        P.require(L.hash_file(path)==digest and doc["format"]=="historical_st_backfill_batch_v1"
                  and doc["scope"]==scope and doc["formal_market_files_written"] is False
                  and doc["qmt_download_calls"]==0,"STATE_BATCH_SCOPE")
        items=doc["receipts"];progress+=len(items)
        P.require(len(items)==doc["completed_this_batch"]==doc["provider_queries"]
                  and sum(r["row_count"] for r in items)==doc["rows_this_batch"]
                  and doc["receipt_files_present"]==progress,"STATE_BATCH_COUNTS")
        for r in items:
            symbol=r["symbol"]
            P.require(re.fullmatch(r"(SH|SZ)[0-9]{6}",symbol) and symbol not in index
                      and re.fullmatch(r"[0-9a-f]{64}",r["sha256"]),"STATE_BATCH_DUPLICATE_OR_ID")
            index[symbol]=r
        hashes[path.name]=digest
    return index,hashes

def normalized_rows(symbol,raw,controls):
    counts=Counter();rows=[]
    for d,r in sorted(raw.items()):
        st={"0":False,"1":True,"":None}[r["isST"]]
        trade={"0":0,"1":1,"":None}[r["tradestatus"]]
        conflict=d in controls and ((st is not None and st!=controls[d]) or trade==0)
        if conflict:
            st=None;trade=None;counts["CONTROL_CONFLICT"]+=1
        counts["ST_UNKNOWN" if st is None else "ST_TRUE" if st else "ST_FALSE"]+=1
        counts["TRADE_UNKNOWN" if trade is None else "TRADE_STATUS_"+str(trade)]+=1
        rows.append({"symbol":symbol,"d":d,"is_st":st,"trade_status":trade,"control_conflict":conflict})
    counts["PRIOR_CONTROL_DATE_ABSENT"]=sum(d not in raw for d in controls)
    return rows,counts

def run(root,work,factor_pin,st_pin):
    base=L.storage_root(root);factor=safe(base/"复权因子"/"all.parquet")
    old_manifest=safe(work/"historical-st-evidence.json")
    old_parquet=safe(work/"historical-st-evidence.parquet")
    P.require(L.hash_file(factor)==factor_pin and L.hash_file(old_manifest)==st_pin,"STATE_BASE_PIN")
    m=P.load(old_manifest)
    P.require(m["format"]=="backtest_historical_st_evidence_v1" and L.hash_file(old_parquet)==m["parquet_sha256"],"STATE_OLD_PIN")
    with pq.ParquetFile(factor) as pf:
        P.require(0<pf.metadata.num_rows<=200000,"STATE_FACTOR_BUDGET")
        symbols={B.B.factor_symbol(r["symbol"]) for r in pf.read(columns=["symbol"]).to_pylist()}
    symbols={s for s in symbols if re.fullmatch(r"(SH|SZ)[0-9]{6}",s)}
    folder=safe(work/("st-history-backfill-"+str(END)))
    scope={"format":"historical_st_backfill_scope_v1","start":str(B.START),"end":str(END),
           "factor_sha256":factor_pin,"st_manifest_sha256":st_pin,"universe_symbols":len(symbols),
           "universe_scope":"PURCHASED_FACTOR_SH_SZ_IDENTIFIERS_ONLY"}
    P.require(len(symbols)==EXPECTED_SYMBOLS and P.load(safe(folder/"scope.json"))==scope,"STATE_SCOPE")
    index,batches=batch_index(folder,scope)
    actual={p.stem for p in folder.glob("*.json") if re.fullmatch(r"(SH|SZ)[0-9]{6}",p.stem)}
    P.require(set(index)==symbols==actual and sum(r["row_count"] for r in index.values())==EXPECTED_ROWS
              and len(batches)==27 and batches[sorted(batches)[-1]]==EXPECTED_LAST_BATCH,"STATE_COMPLETED_SCOPE")
    controls=defaultdict(dict)
    with pq.ParquetFile(old_parquet) as pf:
        P.require(pf.schema_arrow==ST.SCHEMA and pf.metadata.num_rows==m["rows"]<=1000000,"STATE_CONTROL_SCHEMA")
        for r in pf.read(columns=["symbol","d","is_st"]).to_pylist():
            P.require(r["d"] not in controls[r["symbol"]],"STATE_CONTROL_DUPLICATE")
            controls[r["symbol"]][r["d"]]=r["is_st"]
    parent=safe(base/"交易状态");parent.mkdir(exist_ok=True)
    dest=safe(parent/"history-2011-20261209-v1")
    P.require(not dest.exists(),"STATE_VERSION_EXISTS")
    scratch=safe(parent/(".building-"+uuid.uuid4().hex));scratch.mkdir()
    buffers=defaultdict(list);writers={};years=defaultdict(Counter);counts=Counter();status_counts=Counter()
    empty=[];conflicted=[];receipt_hashes={}
    def flush(year):
        if not buffers[year]:return
        if year not in writers:
            writers[year]=pq.ParquetWriter(scratch/(str(year)+".parquet"),SCHEMA,compression="zstd",use_dictionary=["symbol"])
        writers[year].write_table(pa.Table.from_pylist(buffers[year],schema=SCHEMA))
        buffers[year].clear()
    try:
        for i,s in enumerate(sorted(symbols),1):
            path=safe(folder/(s+".json"));item=index[s]
            P.require(path.is_file() and path.stat().st_size<=4*1024*1024,"STATE_RECEIPT_FILE")
            digest=L.hash_file(path);P.require(digest==item["sha256"],"STATE_RECEIPT_PIN:"+s)
            doc=P.load(path)
            P.require({k:v for k,v in doc.items() if k!="provider_rows"}=={k:v for k,v in item.items() if k!="sha256"}
                      and doc["format"]=="historical_st_provider_receipt_v1" and doc["symbol"]==s
                      and doc["start"]==str(B.START) and doc["end"]==str(END) and tuple(doc["fields"])==B.FIELDS,
                      "STATE_RECEIPT_IDENTITY:"+s)
            raw=B.parse(doc["provider_rows"],s,END)
            check=B.compare(raw,controls[s])
            source_counts=Counter("ST_TRUE" if r["isST"]=="1" else "ST_FALSE" if r["isST"]=="0" else "ST_UNKNOWN" for r in raw.values())
            P.require(len(raw)==doc["row_count"] and dict(source_counts)==doc["counts"]
                      and check==doc["control_counts"] and L.hash_file(path)==digest,"STATE_RECEIPT_REPLAY:"+s)
            receipt_hashes[s]=digest;status_counts[doc["status"]]+=1
            if not raw:empty.append(s)
            rows,c=normalized_rows(s,raw,controls[s]);counts.update(c)
            if c["CONTROL_CONFLICT"]:conflicted.append(s)
            for r in rows:
                y=r["d"].year;years[y]["rows"]+=1
                years[y]["ST_UNKNOWN" if r["is_st"] is None else "ST_TRUE" if r["is_st"] else "ST_FALSE"]+=1
                years[y]["TRADE_UNKNOWN" if r["trade_status"] is None else "TRADE_STATUS_"+str(r["trade_status"])]+=1
                buffers[y].append(r)
                if len(buffers[y])>=BUFFER_ROWS:flush(y)
            if i%500==0:print("STATE_PUBLISH_PROGRESS="+str(i)+"/"+str(len(symbols)),flush=True)
        for y in sorted(buffers):flush(y)
    finally:
        for writer in writers.values():writer.close()
    files={}
    for y,c in sorted(years.items()):
        path=scratch/(str(y)+".parquet")
        with pq.ParquetFile(path) as pf:
            P.require(pf.schema_arrow==SCHEMA and pf.metadata.num_rows==c["rows"],"STATE_PARQUET_METADATA")
        files[path.name]={"sha256":L.hash_file(path),"rows":c["rows"]}
    P.require(sum(c["rows"] for c in years.values())==EXPECTED_ROWS
              ==sum(counts[k] for k in ("ST_TRUE","ST_FALSE","ST_UNKNOWN"))
              ==sum(counts[k] for k in ("TRADE_STATUS_0","TRADE_STATUS_1","TRADE_UNKNOWN")),"STATE_ROW_CONSERVATION")
    for name,digest in batches.items():P.require(L.hash_file(folder/name)==digest,"STATE_BATCH_CHANGED")
    P.require(L.hash_file(factor)==factor_pin and L.hash_file(old_manifest)==st_pin
              and L.hash_file(old_parquet)==m["parquet_sha256"],"STATE_FINAL_BASE_PIN")
    report={"format":"astock_historical_provider_state_v1","status":"PUBLISHED_PROVIDER_EVIDENCE",
            "source":"BaoStock","scope":scope,"rows":EXPECTED_ROWS,"queried_symbols":len(symbols),
            "nonempty_symbols":len(symbols)-len(empty),"empty_symbols":empty,
            "control_conflict_symbols":conflicted,"counts":dict(counts),
            "counts_by_year":{str(y):dict(c) for y,c in sorted(years.items())},
            "receipt_status_counts":dict(status_counts),"files":files,"batch_sha256":batches,
            "receipt_sha256":receipt_hashes,"previous_st_manifest_sha256":st_pin,
            "prior_control_symbols_outside_scope":len(set(controls)-symbols),
            "unknown_key_policy":"UNKNOWN_NO_FORWARD_FILL","trade_status_meaning":"PROVIDER_0_SUSPENDED_1_TRADING_NULL_UNKNOWN",
            "prices_written":False,"ohlcva_written":False,"formal_market_files_written":False,
            "historical_pit_certified":False,"complete_history_certified":False,"authorize_execution":False,
            "provider_queries":0,"qmt_download_calls":0}
    S._save(scratch/"manifest.json",report)
    scratch.rename(dest)
    summary={k:v for k,v in report.items() if k not in ("receipt_sha256","batch_sha256","empty_symbols","control_conflict_symbols")}
    summary.update(path=str(dest),manifest_sha256=L.hash_file(dest/"manifest.json"),
                   empty_symbol_count=len(empty),control_conflict_symbol_count=len(conflicted))
    print("HISTORICAL_STATE_PUBLISHED="+json.dumps(summary,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--factor-sha256",required=True);p.add_argument("--st-sha256",required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and all(re.fullmatch(r"[0-9a-f]{64}",x) for x in (a.factor_sha256,a.st_sha256)),"STATE_WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,safe(a.work),a.factor_sha256,a.st_sha256)
if __name__=="__main__":main()
