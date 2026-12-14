#!/usr/bin/env python3
"""Read existing QMT daily reference fields in resumable, immutable shards.

No explicit download, subscription, OHLCVA write or inferred missing data.
A completed query is not a certificate that the underlying cache is complete.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date,datetime
import json
from pathlib import Path
import re
import time
import uuid
import pyarrow as pa
import pyarrow.parquet as pq
import local_layout as L
import market_month_storage as S
import backtest_exact_gap_source_pilot as P
import qmt_trade_state_capability as C
from backtest_st_history_publish import safe

START=date(2011,1,1)
END=date(2026,12,9)
BATCH_SIZE=20
SCHEMA=pa.schema([("symbol",pa.string()),("d",pa.date32()),
                  ("preclose",pa.float64()),("suspend_flag",pa.int8())])
FIELDS={"time","preClose","suspendFlag"}

def qmt_code(symbol):
    P.require(re.fullmatch(r"(SH|SZ)[0-9]{6}",symbol),"REFERENCE_SYMBOL")
    return symbol[2:]+"."+symbol[:2]

def normalize(symbol,frame,start=START,end=END):
    rows=[];counts=Counter();seen=set()
    if frame is None:return rows,{"rows":0,"status":"CACHE_SYMBOL_ABSENT","years":{}}
    P.require(FIELDS.issubset(frame.columns),"REFERENCE_FIELD_MISSING:"+symbol)
    raw=frame.to_dict(orient="records")
    P.require(len(raw)<=(end-start).days+1,"REFERENCE_ROW_BUDGET")
    years=Counter()
    for item in raw:
        stamp=C.scalar(item["time"])
        P.require(type(stamp) is int and 946684800000<=stamp<=4102444800000,
                  "REFERENCE_TIMESTAMP:"+symbol)
        d=L.market_ts_day(stamp)
        P.require(start<=d<=end and d not in seen,"REFERENCE_DUPLICATE_OR_OUTSIDE:"+symbol)
        seen.add(d);pre=C.price(item["preClose"]);flag=C.scalar(item["suspendFlag"])
        if type(flag) is not int or flag not in (-1,0,1):flag=None
        counts["PRECLOSE_VALID" if pre is not None else "PRECLOSE_UNKNOWN"]+=1
        counts["SUSPEND_FLAG_"+str(flag) if flag is not None else "SUSPEND_FLAG_UNKNOWN"]+=1
        years[str(d.year)]+=1
        rows.append({"symbol":symbol,"d":d,"preclose":pre,"suspend_flag":flag})
    rows.sort(key=lambda r:r["d"])
    return rows,{"rows":len(rows),"status":"CACHE_ROWS_RETURNED" if rows else "CACHE_EMPTY_UNKNOWN",
                 "first_date":str(rows[0]["d"]) if rows else None,
                 "last_date":str(rows[-1]["d"]) if rows else None,
                 "counts":dict(counts),"years":dict(years)}

def batches(symbols):
    return [symbols[i:i+BATCH_SIZE] for i in range(0,len(symbols),BATCH_SIZE)]

def read_batch(xt,symbols):
    codes=[qmt_code(s) for s in symbols]
    frames=C.read_history(xt,codes,START.strftime("%Y%m%d"),END.strftime("%Y%m%d"))
    P.require(set(frames)<=set(codes),"REFERENCE_UNEXPECTED_SYMBOL")
    rows=[];results={}
    for s,c in zip(symbols,codes):
        selected,summary=normalize(s,frames.get(c))
        rows.extend(selected);results[s]=summary
    return rows,results

def check_shard(folder,symbols,scope):
    manifest=safe(folder/"manifest.json");data=safe(folder/"reference.parquet")
    P.require(folder.is_dir() and manifest.is_file() and data.is_file(),"REFERENCE_INCOMPLETE_SHARD")
    m=P.load(manifest)
    P.require(m["format"]=="qmt_historical_reference_shard_v1" and m["scope"]==scope
              and m["symbols"]==symbols and set(m["results"])==set(symbols)
              and sum(r["rows"] for r in m["results"].values())==m["rows"]
              and L.hash_file(data)==m["parquet_sha256"],"REFERENCE_SHARD_PIN")
    with pq.ParquetFile(data) as pf:
        P.require(pf.schema_arrow==SCHEMA and pf.metadata.num_rows==m["rows"],"REFERENCE_SHARD_SCHEMA")
    return m

def protected():
    t=datetime.now(L.UTC8).strftime("%H:%M")
    return "19:00"<=t<"21:30"

def run(root,xt,pin,max_batches,seconds):
    base=L.storage_root(root);parent=safe(base/"交易状态")
    source=safe(parent/"history-2011-20261209-v1"/"manifest.json")
    P.require(L.hash_file(source)==pin,"REFERENCE_STATE_PIN")
    m=P.load(source)
    P.require(m["format"]=="astock_historical_provider_state_v1" and m["scope"]["end"]==str(END)
              and m["queried_symbols"]==5209,"REFERENCE_STATE_SCOPE")
    symbols=sorted(m["receipt_sha256"])
    P.require(len(symbols)==5209 and all(re.fullmatch(r"(SH|SZ)[0-9]{6}",s) for s in symbols),
              "REFERENCE_UNIVERSE")
    scope={"format":"qmt_historical_reference_scope_v1","source_state_manifest_sha256":pin,
           "start":str(START),"end":str(END),"batch_size":BATCH_SIZE,
           "symbols":len(symbols),"universe_scope":"EXACT_PUBLISHED_SH_SZ_PROVIDER_IDENTIFIERS"}
    dest=safe(parent/"qmt-reference-2011-20261209-v1");dest.mkdir(exist_ok=True)
    scopefile=safe(dest/"scope.json")
    if scopefile.exists():P.require(P.load(scopefile)==scope,"REFERENCE_SCOPE_CHANGED")
    else:S._save(scopefile,scope)
    groups=batches(symbols);done=0;calls=0;clock=time.monotonic()
    for i,group in enumerate(groups):
        path=safe(dest/("batch-%04d"%i))
        if path.exists():continue
        if calls>=max_batches or time.monotonic()-clock>=seconds or protected():break
        rows,results=read_batch(xt,group);calls+=1
        scratch=safe(dest/(".building-"+uuid.uuid4().hex));scratch.mkdir()
        data=scratch/"reference.parquet"
        table=pa.Table.from_pylist(rows,schema=SCHEMA)
        pq.write_table(table,data,compression="zstd",use_dictionary=["symbol"])
        with pq.ParquetFile(data) as pf:
            P.require(pf.read().equals(table),"REFERENCE_ROUNDTRIP")
        report={"format":"qmt_historical_reference_shard_v1","scope":scope,"symbols":group,
                "rows":len(rows),"results":results,"parquet_sha256":L.hash_file(data),
                "observed_at":datetime.now(L.UTC8).isoformat(),
                "qmt_download_calls":0,"subscriptions_requested":0,"complete_history_certified":False}
        S._save(scratch/"manifest.json",report);scratch.rename(path)
        done+=1
        print("QMT_REFERENCE_SHARD="+json.dumps({"batch":i,"symbols":len(group),"rows":len(rows),
              "nonempty_symbols":sum(bool(r["rows"]) for r in results.values())},sort_keys=True),flush=True)
    present=[i for i in range(len(groups)) if (dest/("batch-%04d"%i)).is_dir()]
    summary={"format":"qmt_historical_reference_progress_v1","scope":scope,"path":str(dest),
             "completed_shards":len(present),"total_shards":len(groups),
             "completed_symbols":sum(len(groups[i]) for i in present),
             "shards_written_this_run":done,"native_history_calls":calls,
             "qmt_download_calls":0,"subscriptions_requested":0,"ohlcva_written":False,
             "complete_history_certified":False,"elapsed_seconds":round(time.monotonic()-clock,3)}
    if len(present)==len(groups):
        counts=Counter();years=Counter();empty=[];latest=Counter();files={}
        for i,group in enumerate(groups):
            path=dest/("batch-%04d"%i);r=check_shard(path,group,scope)
            files[path.name]={"manifest_sha256":L.hash_file(path/"manifest.json"),
                              "parquet_sha256":r["parquet_sha256"],"rows":r["rows"]}
            for s,x in r["results"].items():
                counts.update(x.get("counts",{}));years.update(x["years"])
                if not x["rows"]:empty.append(s)
                else:latest[x["last_date"]]+=1
        P.require(sum(years.values())==sum(x["rows"] for x in files.values())
                  ==counts["PRECLOSE_VALID"]+counts["PRECLOSE_UNKNOWN"],"REFERENCE_TOTAL_ROWS")
        P.require(L.hash_file(source)==pin,"REFERENCE_SOURCE_CHANGED")
        final={"format":"qmt_historical_reference_v1","scope":scope,"files":files,
               "rows":sum(years.values()),"counts":dict(counts),"rows_by_year":dict(years),
               "empty_symbols":empty,"latest_dates":dict(latest),"complete_history_certified":False,
               "actual_limit_prices_certified":False,"historical_pit_certified":False,"authorize_execution":False,
               "source":"QMT_NATIVE_DAILY_NONE_FILL_FALSE","ohlcva_written":False}
        manifest=safe(dest/"manifest.json")
        if manifest.exists():P.require(P.load(manifest)==final,"REFERENCE_FINAL_CHANGED")
        else:S._save(manifest,final)
        summary.update(rows=final["rows"],counts=final["counts"],rows_by_year=final["rows_by_year"],
                       empty_symbol_count=len(empty),latest_dates=final["latest_dates"],
                       manifest_sha256=L.hash_file(manifest),status="QUERY_SCOPE_COMPLETE")
    else:summary["status"]="PAUSED_RESUMABLE"
    print("QMT_REFERENCE_BACKFILL="+json.dumps(summary,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--state-sha256",required=True)
    p.add_argument("--max-batches",type=int,default=10);p.add_argument("--seconds",type=int,default=600)
    a=p.parse_args()
    P.require(re.fullmatch(r"[0-9a-f]{64}",a.state_sha256) and 1<=a.max_batches<=50
              and 1<=a.seconds<=900,"REFERENCE_ARGS")
    from xtquant import xtdata
    import live_sync as LIVE
    with LIVE.exclusive_writer():run(a.root,xtdata,a.state_sha256,a.max_batches,a.seconds)
if __name__=="__main__":main()
