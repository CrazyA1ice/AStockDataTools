#!/usr/bin/env python3
"""Bounded read-only inspection of purchased adjustment values and QMT snapshots.

No factor is applied to a price. Date sentinels and snapshot as-of dates
are not interpreted as corporate-action effective dates.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import pyarrow.parquet as pq
import local_layout as L
import backtest_exact_gap_source_pilot as P

SYMBOLS=("SH600519","SH600036","SH601318","SZ000001","SZ000858","SZ300750")
MAX_ROWS=200000
MAX_BYTES=64*1024*1024
CODE=re.compile(r"(?:SH|SZ|BJ)[0-9]{6}")

def safe_file(path,root):
    P.require(path.is_file() and path.resolve().is_relative_to(root.resolve())
              and not any(p.is_symlink() for p in (path,*path.parents))
              and path.stat().st_size<=MAX_BYTES,"ADJUSTMENT_FILE_SCOPE")
    return path

def scalar(v):
    if isinstance(v,(date,datetime)):return v.isoformat()
    if isinstance(v,Decimal):return str(v)
    if isinstance(v,float) and not math.isfinite(v):return str(v)
    if v is None or type(v) in (str,bool,int,float):return v
    return str(v)[:500]

def inspect_values(rows,fields):
    P.require(0<len(rows)<=MAX_ROWS and 0<len(fields)<=32,"FACTOR_ROW_FIELD_BUDGET")
    profiles={}
    for field in fields:
        values=[r[field] for r in rows]
        nums=[float(v) for v in values if type(v) in (int,float) or isinstance(v,Decimal)]
        finite=[v for v in nums if math.isfinite(v)]
        dates=[v.date() if isinstance(v,datetime) else v for v in values if isinstance(v,date)]
        codes=Counter(L.normal_symbol(v) for v in values if type(v) is str and v.strip()
                      and CODE.fullmatch(L.normal_symbol(v)))
        item={"nulls":sum(v is None for v in values),"numeric_values":len(nums),
              "nonfinite_numeric":len(nums)-len(finite),"positive":sum(v>0 for v in finite),
              "zero":sum(v==0 for v in finite),"negative":sum(v<0 for v in finite),
              "exact_one":sum(v==1 for v in finite),
              "min_numeric":min(finite) if finite else None,"max_numeric":max(finite) if finite else None,
              "typed_date_values":len(dates),"min_date":str(min(dates)) if dates else None,
              "max_date":str(max(dates)) if dates else None,
              "dates_before_1990":sum(d<date(1990,1,1) for d in dates),
              "normalized_security_values":sum(codes.values()),"distinct_normalized_securities":len(codes)}
        profiles[field]=item
    date_fields=[f for f,p in profiles.items() if p["typed_date_values"]>0]
    code_fields=[f for f,p in profiles.items() if p["normalized_security_values"]>0]
    # Use typed dates and explicit exchange-bearing identifiers only.
    # An unknown layout is reported, not guessed from a six-digit number.
    samples={};key_review=None
    if len(date_fields)==1 and len(code_fields)==1:
        df,sf=date_fields[0],code_fields[0];keys=Counter();by=defaultdict(list)
        for r in rows:
            if type(r[sf]) is not str or not r[sf].strip() or not isinstance(r[df],date):continue
            s=L.normal_symbol(r[sf]);d=r[df].date() if isinstance(r[df],datetime) else r[df]
            if not CODE.fullmatch(s):continue
            keys[(s,d)]+=1
            if s in SYMBOLS:by[s].append((d,r))
        key_review={"symbol_field":sf,"date_field":df,"valid_key_rows":sum(keys.values()),
                    "distinct_keys":len(keys),"duplicate_key_rows":sum(n-1 for n in keys.values()),
                    "distinct_symbols":len({s for s,d in keys}),
                    "sentinel_date_rows":sum(n for (s,d),n in keys.items() if d<date(1990,1,1))}
        for s,items in sorted(by.items()):
            items.sort(key=lambda x:x[0])
            selected=items if len(items)<=8 else items[:3]+items[-5:]
            samples[s]={"row_count":len(items),"first_date":str(items[0][0]),"last_date":str(items[-1][0]),
                        "rows":[{k:scalar(v) for k,v in r.items()} for d,r in selected]}
    return {"rows":len(rows),"field_profiles":profiles,"typed_date_fields":date_fields,
            "explicit_security_fields":code_fields,"key_review":key_review,"selected_symbol_samples":samples,
            "first_rows":[{k:scalar(v) for k,v in r.items()} for r in rows[:3]]}

def purchased(base):
    folder=base/"复权因子"
    P.require(folder.is_dir() and not folder.is_symlink(),"FACTOR_FOLDER")
    files=sorted(folder.rglob("*.parquet"))
    P.require(len(files)==1,"FACTOR_EXPECTED_SINGLE_FILE")
    path=safe_file(files[0],folder);digest=L.hash_file(path)
    with pq.ParquetFile(path) as pf:
        fields=pf.schema_arrow.names
        P.require(0<pf.metadata.num_rows<=MAX_ROWS and 0<len(fields)<=32
                  and len(set(fields))==len(fields),"FACTOR_FOOTER_BUDGET")
        size=sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))
        P.require(size<=MAX_BYTES,"FACTOR_DECODE_BUDGET")
        rows=pf.read().to_pylist()
        schema={f.name:str(f.type) for f in pf.schema_arrow}
    result=inspect_values(rows,fields)
    P.require(L.hash_file(path)==digest,"FACTOR_SOURCE_CHANGED")
    return {"file":str(path),"sha256":digest,"schema":schema,**result}

def qmt_samples(base):
    folder=base/"qmt_extra"/"adjustments"
    if not folder.is_dir() or folder.is_symlink():return {"status":"MISSING","samples":{}}
    matches=defaultdict(list)
    for child in sorted(folder.iterdir()):
        if child.is_dir() and not child.is_symlink() and L.normal_symbol(child.name) in SYMBOLS:
            matches[L.normal_symbol(child.name)].append(child)
    results={}
    for symbol in SYMBOLS:
        dirs=matches.get(symbol,[])
        if len(dirs)!=1:
            results[symbol]={"status":"DIRECTORY_NOT_FOUND_OR_AMBIGUOUS"};continue
        snapshots=dirs[0]/"snapshots"
        if not snapshots.is_dir() or snapshots.is_symlink():
            results[symbol]={"status":"SNAPSHOT_FOLDER_MISSING"};continue
        files=sorted(p for p in snapshots.glob("*.parquet") if p.is_file() and not p.is_symlink())
        if not files:
            results[symbol]={"status":"SNAPSHOT_MISSING"};continue
        p=safe_file(files[-1],folder);digest=L.hash_file(p)
        with pq.ParquetFile(p) as pf:
            fields=pf.schema_arrow.names
            P.require(set(("asof","symbol","item","index","payload_json"))<=set(fields)
                      and pf.metadata.num_rows<=20000 and
                      sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))
                      <=MAX_BYTES,"QMT_ADJUSTMENT_SCHEMA_BUDGET")
            rows=pf.read(columns=["asof","symbol","item","index","payload_json"]).to_pylist()
        P.require(L.hash_file(p)==digest,"QMT_ADJUSTMENT_CHANGED")
        # Do not assume index/asof is an effective event date.
        items=Counter(str(r["item"]) for r in rows)
        sample=[]
        for r in (rows if len(rows)<=6 else rows[:3]+rows[-3:]):
            sample.append({**{k:scalar(v) for k,v in r.items() if k!="payload_json"},
                           "payload_json_preview":str(r["payload_json"])[:1200]})
        results[symbol]={"status":"READ","file":str(p),"sha256":digest,"rows":len(rows),
                         "items":dict(items),"examples":sample}
    return {"status":"INSPECTED","samples":results}

def run(root,work):
    import market_month_storage as S
    base=L.storage_root(root)
    values=purchased(base);qmt=qmt_samples(base)
    result={"format":"backtest_adjustment_value_pilot_v1","purchased":values,"qmt":qmt,
            "factor_direction_certified":False,"effective_event_dates_certified":False,
            "historical_price_basis_certified":False,"historical_pit_certified":False,
            "formal_market_files_written":False,"qmt_download_calls":0,"provider_queries":0}
    P.require(L.hash_file(Path(values["file"]))==values["sha256"],"FACTOR_FINAL_SHA")
    for info in qmt["samples"].values():
        if info.get("status")=="READ":
            P.require(L.hash_file(Path(info["file"]))==info["sha256"],"QMT_FINAL_SHA")
    dest=work/"adjustment-value-pilot.json";S._save(dest,result)
    print("PURCHASED_FACTOR_VALUES="+json.dumps(values,ensure_ascii=True,sort_keys=True,allow_nan=False),flush=True)
    print("QMT_ADJUSTMENT_SAMPLES="+json.dumps(qmt,ensure_ascii=True,sort_keys=True),flush=True)
    print("ADJUSTMENT_VALUE_PILOT="+json.dumps({"report":str(dest),"report_sha256":L.hash_file(dest),
            "purchased_rows":values["rows"],"formal_market_files_written":False,
            "factor_direction_certified":False,"effective_event_dates_certified":False,
            "qmt_download_calls":0,"provider_queries":0},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"ADJUSTMENT_WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)
if __name__=="__main__":main()
