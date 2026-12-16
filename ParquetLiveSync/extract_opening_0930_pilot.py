#!/usr/bin/env python3
"""Extract bounded, private 09:30 observations from the sealed Dec15 241 source.

The 09:30 record is a provider-labelled bar, NOT independently verified
09:25 auction execution. Zero-turnover quotes are never candidate fills.
No QMT, no downloads, no formal market writes, no historical backfill.
"""
from __future__ import annotations
import argparse,hashlib,json,math,re,sys
from collections import Counter
from datetime import date,datetime,time,timedelta,timezone
from pathlib import Path
import audit_market_quarantine_readonly as AUDIT
import audit_etf_index_inventory as A

DAY=date(2026,12,15)
RUN_SHA="92b9accd1f4975d0b0499a7049eaf65f554fcd6befb504f6eec6bb8922369961"
SOURCE_SHA="f29c4ad32e1e96b9e675fb3504ac3640ec22e94c059a2a661f1168c603a6de7d"
FORMAT="opening_0930_observation_pilot_v1"
CONTRACT="purchased_241_opening_plus_240_end_v2"
FIELDS=("open","high","low","close","volume","amount")
SYMBOL=re.compile(r"(SH|SZ|BJ)[0-9]{6}")
UTC8=timezone(timedelta(hours=8))
GRID=[9*60+30]+list(range(9*60+31,11*60+31))+list(range(13*60+1,15*60+1))
LIMIT=60

def need(ok,reason):
    if not ok:raise ValueError("OPENING_OBSERVATION_"+reason)

def sha(path):
    return AUDIT.sha_file(A.safe(path))

def sample_indexes(total,limit):
    need(type(total) is int and total>0 and type(limit) is int and 1<=limit<=LIMIT,"SAMPLE")
    n=min(total,limit)
    return [(2*i+1)*total//(2*n) for i in range(n)]

def extract(rows,day=DAY):
    need(len(rows)==241,"GRID_COUNT")
    names={r["symbol"] for r in rows}
    need(len(names)==1 and all(isinstance(s,str) and SYMBOL.fullmatch(s) for s in names),"SYMBOL")
    stamps=[]
    for row in rows:
        ts=row["ts"]
        need(type(ts) is int and ts%60000==0,"TIMESTAMP")
        dt=datetime.fromtimestamp(ts/1000,UTC8)
        need(dt.date()==day,"DATE")
        stamps.append(dt.hour*60+dt.minute)
    need(stamps==GRID,"GRID_LABELS")
    r=rows[0]
    vals={k:r[k] for k in FIELDS}
    need(all(type(v) in (float,int) and math.isfinite(v) for v in vals.values()),"NUMBERS")
    o,h,l,c,v,a=(vals[k] for k in FIELDS)
    need(0<l<=min(o,c)<=max(o,c)<=h and v>=0 and a>=0,"OHLCVA")
    if v==a==0:
        status="ZERO_TURNOVER_QUOTE_ONLY";price=vol=amount=None
    elif v>0 and a>0:
        if o==h==l==c:
            status="POSITIVE_TURNOVER_SINGLE_PRICE_OBSERVATION";price=o
        else:
            status="POSITIVE_TURNOVER_PRICE_RANGE";price=None
        vol=v;amount=a
    else:
        status="MIXED_TURNOVER_UNVERIFIED";price=vol=amount=None
    return dict(symbol=next(iter(names)),trade_date=day.isoformat(),source_ts=r["ts"],
        source_time_label="09:30",source_open=o,source_high=h,source_low=l,source_close=c,
        source_volume=v,source_amount=a,opening_price_candidate=price,
        opening_volume_candidate=vol,opening_amount_candidate=amount,
        quality_status=status,auction_0925_verified=False,auction_units_verified=False,
        intraday_availability_verified=False,execution_authorized=False)

def schema():
    import pyarrow as pa
    return pa.schema([("symbol",pa.string()),("trade_date",pa.string()),("source_ts",pa.int64()),
        ("source_time_label",pa.string()),
        *[("source_"+f,pa.float64()) for f in FIELDS],
        ("opening_price_candidate",pa.float64()),("opening_volume_candidate",pa.float64()),
        ("opening_amount_candidate",pa.float64()),("quality_status",pa.string()),
        ("auction_0925_verified",pa.bool_()),("auction_units_verified",pa.bool_()),
        ("intraday_availability_verified",pa.bool_()),("execution_authorized",pa.bool_())])

def write_once(path,body):
    A.safe(path)
    if path.exists():
        need(path.is_file() and path.read_bytes()==body,"OUTPUT_DRIFT")
        return
    part=path.with_name(path.name+".part");A.safe(part)
    need(not part.exists(),"PARTIAL_OUTPUT_REVIEW")
    import os
    with part.open("xb") as f:
        f.write(body);f.flush();os.fsync(f.fileno())
    need(not path.exists(),"OUTPUT_ALREADY_EXISTS")
    # Windows rename fails if destination exists. No overwrite.
    part.rename(path)

def run(module,limit):
    import pyarrow as pa
    import pyarrow.parquet as pq
    module=A.safe(module)
    report=AUDIT.audit(module,DAY.isoformat(),RUN_SHA,True,
        receipt_relative="afternoon-20261215-pinned-receipt.json")
    need(report["accepted"]==5574 and report["quarantined"]==3 and report["expected"]==5577
        and report["stage_exit_code"]==0 and report["minute_grid_contract"]==CONTRACT
        and report["parquet_content_sha_verified"] is True,"RUN_SCOPE")
    src=A.safe(module/"work"/"market_update"/"daily"/(DAY.isoformat()+".parquet"))
    meta=A.safe(src.with_suffix(".json"))
    need(sha(src)==SOURCE_SHA,"SOURCE_PIN")
    meta_sha=sha(meta);doc=json.loads(AUDIT.bounded_bytes(meta).decode("utf-8-sig"))
    need(doc["sha256"]==SOURCE_SHA and doc["minute_grid_contract"]==CONTRACT
        and doc["stock_days_accepted"]==5574 and doc["rows"]==5574*241,"SOURCE_META")
    expected=pa.schema([("ts",pa.int64()),("symbol",pa.string()),*[(f,pa.float64()) for f in FIELDS]])
    rows=[]
    with pq.ParquetFile(src) as pf:
        need(pf.schema_arrow==expected and pf.metadata.num_rows==5574*241
            and pf.num_row_groups==5574,"SOURCE_LAYOUT")
        for index in sample_indexes(pf.num_row_groups,limit):
            need(pf.metadata.row_group(index).num_rows==241,"GROUP_LAYOUT")
            rows.append(extract(pf.read_row_group(index,use_threads=False).to_pylist()))
    need(len(rows)==limit and len({r["symbol"] for r in rows})==limit,"SAMPLE_PARTITION")
    need(sha(src)==SOURCE_SHA and sha(meta)==meta_sha,"SOURCE_CHANGED")
    # Only a project-private pilot, not a new production auction database.
    out=A.safe(module/"work"/"opening-observation-pilot"/("2026-12-15-n"+str(limit)))
    out.mkdir(parents=True,exist_ok=True)
    path=A.safe(out/"observations.parquet");receipt=A.safe(out/"receipt.json")
    table=pa.Table.from_pylist(rows,schema=schema())
    if path.exists():
        with pq.ParquetFile(path) as pf:
            need(pf.read(use_threads=False).equals(table),"PRIVATE_OUTPUT_DRIFT")
    else:
        sink=pa.BufferOutputStream();pq.write_table(table,sink,compression="zstd")
        body=sink.getvalue().to_pybytes()
        need(pq.read_table(pa.BufferReader(body)).equals(table),"PRIVATE_ROUNDTRIP")
        write_once(path,body)
    result=dict(format=FORMAT,status="PRIVATE_0930_OBSERVATIONS_READY",
        source_day=DAY.isoformat(),source_candidate_sha256=SOURCE_SHA,source_meta_sha256=meta_sha,
        run_receipt_sha256=RUN_SHA,observations_sha256=sha(path),observations_path=str(path),
        source_accepted=5574,source_quarantined=3,sampled=len(rows),
        quality_counts=dict(Counter(r["quality_status"] for r in rows)),
        exchange_counts=dict(Counter(r["symbol"][:2] for r in rows)),
        candidate_price_rows=sum(r["opening_price_candidate"] is not None for r in rows),
        candidate_volume_rows=sum(r["opening_volume_candidate"] is not None for r in rows),
        auction_0925_verified=False,auction_units_verified=False,
        intraday_availability_verified=False,execution_authorized=False,
        full_market_coverage=False,qmt_calls=0,formal_files_written=False)
    write_once(receipt,json.dumps(result,sort_keys=True,ensure_ascii=True,separators=(",",":")).encode("utf-8"))
    print("OPENING_0930_PILOT="+json.dumps(result,sort_keys=True),flush=True)
    return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--limit",type=int,default=LIMIT)
    a=p.parse_args();need(1<=a.limit<=LIMIT,"LIMIT")
    return run(a.module,a.limit)
if __name__=="__main__":sys.exit(main())
