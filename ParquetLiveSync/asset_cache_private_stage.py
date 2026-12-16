"""Private retention of normalized asset-cache pilot values, not a market admission path."""
from __future__ import annotations
from collections import Counter
from datetime import datetime
import hashlib,math,re,os
from pathlib import Path
import audit_etf_index_inventory as A

FORMAT="asset_native_cache_private_stage_v1"
FIELDS=("open","high","low","close","volume","amount")
MAX_ROWS=100000
MAX_BYTES=32*1024*1024

def need(ok,reason):
    if not ok:raise ValueError("ASSET_PRIVATE_STAGE_"+reason)

def stage_folder(out,digest):
    need(isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest),"DIGEST")
    return A.safe(out/("private-native-cache-"+digest[:16]))

def schema():
    import pyarrow as pa
    return pa.schema([("ts",pa.int64()),("symbol",pa.string()),*[(f,pa.float64()) for f in FIELDS]])

def check_rows(rows,code,start,end):
    need(isinstance(rows,list) and 0<len(rows)<=MAX_ROWS,"ROWS")
    symbol=code[7:]+code[:6]
    days=[];last=None
    for r in rows:
        need(set(r)=={"ts","symbol",*FIELDS} and r["symbol"]==symbol,"ROW_IDENTITY")
        ts=r["ts"]
        need(type(ts) is int and 946684800000<=ts<=4102444800000 and (last is None or ts>last),"TIMESTAMP_ORDER")
        last=ts;d=datetime.fromtimestamp(ts/1000,A.UTC8).date()
        need(start<=d<=end,"DATE_SCOPE");days.append(d.isoformat())
        need(all(type(r[f]) in (float,int) and math.isfinite(r[f]) for f in FIELDS)
            and r["low"]>0 and r["volume"]>=0 and r["amount"]>=0,"VALUES")
    return days

def check_review(code,rows,period,start,end,review):
    days=Counter(check_rows(rows,code,start,end))
    expected=dict(status="NATIVE_ROWS_OBSERVED",rows=len(rows),first_date=min(days),
        last_date=max(days),observed_days=len(days))
    if period=="1min":expected["observed_rows_per_day"]=dict(Counter(str(n) for n in days.values()))
    need(review==expected,"REVIEW_MISMATCH")

def partition(codes,retained,review):
    need(len(codes)==len(set(codes))<=6 and set(review)==set(codes)
        and set(retained)=={c for c,r in review.items() if r["status"]=="NATIVE_ROWS_OBSERVED"},"PARTITION")
    need(all(A.CODE.fullmatch(c) for c in codes),"SYMBOL")
    need(sum(map(len,retained.values()))<=MAX_ROWS,"ROW_BUDGET")

def filename(kind,period):
    need(kind in A.KINDS and period in A.PERIODS,"SCOPE")
    return kind+"-"+period+".parquet"

def read_bytes(path):
    path=A.safe(path)
    need(path.is_file() and 0<path.stat().st_size<=MAX_BYTES,"FILE_BUDGET")
    with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
    need(0<len(raw)<=MAX_BYTES,"BYTE_BUDGET")
    return raw

def decode(raw):
    import pyarrow as pa
    import pyarrow.parquet as pq
    with pq.ParquetFile(pa.BufferReader(raw)) as pf:
        need(pf.schema_arrow==schema() and 0<pf.metadata.num_rows<=MAX_ROWS,"ARROW_SCHEMA")
        return pf.read(use_threads=False)

def persist(folder,kind,period,codes,start,end,retained,review):
    import pyarrow as pa
    import pyarrow.parquet as pq
    partition(codes,retained,review)
    for c,rows in retained.items():check_review(c,rows,period,start,end,review[c])
    joined=[r for c in sorted(retained) for r in retained[c]]
    if not joined:return dict(filename=None,sha256=None,rows=0,symbol_rows={})
    path=A.safe(folder/filename(kind,period));part=A.safe(path.with_name(path.name+".part"))
    need(not path.exists() and not part.exists(),"ARTIFACT_EXISTS")
    table=pa.Table.from_pylist(joined,schema=schema())
    sink=pa.BufferOutputStream();pq.write_table(table,sink,compression="zstd")
    raw=sink.getvalue().to_pybytes();need(len(raw)<=MAX_BYTES and decode(raw).equals(table),"ROUNDTRIP")
    with part.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    need(not path.exists(),"TARGET_EXISTS")
    part.rename(path)
    need(read_bytes(path)==raw,"READBACK")
    return dict(filename=path.name,sha256=hashlib.sha256(raw).hexdigest(),rows=len(joined),
        symbol_rows={c:len(v) for c,v in sorted(retained.items())})

def validate_result(out,digest,doc,samples,windows):
    # Legacy completed receipts remain readable without any second provider
    # query. They do not acquire staged-data or admission claims.
    if "private_stage_format" not in doc:
        need(not stage_folder(out,digest).exists(),"LEGACY_STAGE_AMBIGUITY")
        return False
    need(doc["private_stage_format"]==FORMAT and doc["status"]=="BOUNDED_NATIVE_CACHE_PROBE"
        and doc["plan_sha256"]==digest and doc["formal_admission_authorized"] is False
        and doc["formal_files_written"] is False and doc["history_download_calls"]==0
        and doc["source_units_certified"] is False and doc["historical_completeness_certified"] is False,"RESULT_SCOPE")
    folder=stage_folder(out,digest);need(folder.is_dir(),"FOLDER")
    stage=doc["private_stage"];findings=doc["findings"]
    need(set(stage)==set(findings)==set(samples)==set(A.KINDS),"RESULT_KINDS")
    expected_files=set();total=0
    for kind in A.KINDS:
        need(set(stage[kind])==set(findings[kind])==set(A.PERIODS),"RESULT_PERIODS")
        for period in A.PERIODS:
            start,end=windows(period)
            f=findings[kind][period];r=stage[kind][period];review=f["records"]
            need(f["start"]==str(start) and f["end"]==str(end),"RESULT_WINDOW")
            codes=samples[kind];retained={}
            if r["filename"] is not None:
                name=filename(kind,period);need(r["filename"]==name,"FILENAME")
                expected_files.add(name);raw=read_bytes(folder/name)
                need(hashlib.sha256(raw).hexdigest()==r["sha256"],"CONTENT_PIN")
                for row in decode(raw).to_pylist():
                    sym=row["symbol"];need(isinstance(sym,str) and re.fullmatch(r"(SH|SZ|BJ)[0-9]{6}",sym),"PHYSICAL_SYMBOL")
                    c=sym[2:]+"."+sym[:2];retained.setdefault(c,[]).append(row)
            else:need(r["sha256"] is None,"EMPTY_PIN")
            partition(codes,retained,review)
            need(r["symbol_rows"]=={c:len(v) for c,v in retained.items()}
                and r["rows"]==sum(map(len,retained.values())),"RESULT_ROWS")
            for c,rows in retained.items():check_review(c,rows,period,start,end,review[c])
            total+=r["rows"]
    need({p.name for p in folder.iterdir()}==expected_files and doc["private_stage_rows"]==total,"RESULT_ARTIFACTS")
    return True
