#!/usr/bin/env python3
"""Read-only listing/delisting metadata review for exact unresolved gap keys.

BaoStock stock-basic is a current metadata snapshot, not a PIT security master.
Date-boundary hints stay separate from exchange-confirmed lifecycle evidence.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
from pathlib import Path
import subprocess
import sys
import backtest_exact_gap_source_pilot as P
import backtest_day_status_evidence as D
import backtest_lifecycle_evidence_pilot as E

FIELDS=("code","code_name","ipoDate","outDate","type","status")
SUPPORTED=set(E.NONTRADING_CLASSES)|{D.STRICT,"REPAIRED_REAL_TRADED_DAY"}

def parse_metadata(rows,symbols):
    result=defaultdict(list)
    for row in rows:
        P.require(len(row)==len(FIELDS),"STOCK_BASIC_SCHEMA")
        item=dict(zip(FIELDS,row))
        code=item["code"]
        symbol=code[:2].upper()+code[3:] if len(code)==9 and code[2]=="." else ""
        if symbol in symbols:result[symbol].append(item)
    return dict(result)

def boundaries(items):
    if len(items)!=1:return None
    r=items[0]
    if r["type"]!="1" or r["status"] not in ("0","1"):return None
    try:
        ipo=date.fromisoformat(r["ipoDate"])
        out=date.fromisoformat(r["outDate"]) if r["outDate"] else None
    except (TypeError,ValueError):return None
    if (r["status"]=="0")!=(out is not None) or (out is not None and out<ipo):return None
    return ipo,out

def review(reports,evidence,metadata):
    observed=defaultdict(set)
    for year,doc in reports.items():
        cal={date.fromisoformat(d) for d in doc["calendar"]}
        missing=defaultdict(set)
        for r in doc["records"]:
            if r["classification"]!="REPAIRED_REAL_TRADED_DAY":
                missing[r["symbol"]].add(date.fromisoformat(r["day"]))
        for s in doc["sample_symbols"]:
            observed[s].update(cal-missing[s])
    candidates=[];counts=Counter();by_year=defaultdict(Counter)
    for r in evidence["records"]:
        if r["status"] in SUPPORTED:continue
        s=r["symbol"];d=date.fromisoformat(r["day"])
        items=metadata.get(s,[])
        limits=boundaries(items)
        if not limits:
            kind="METADATA_MISSING_OR_AMBIGUOUS"
        else:
            ipo,out=limits
            conflict=any(x<ipo or (out is not None and x>out) for x in observed[s])
            if conflict:kind="METADATA_CONFLICTS_WITH_FORMAL_OBSERVATIONS"
            elif r["status"].startswith("TRADED_CANDIDATE") or r.get("provider_trade_status")=="1":
                kind="PROVIDER_TRADED_STATUS_REVIEW"
            elif d<ipo:kind="PRELISTING_METADATA_HINT"
            elif out is not None and d>out:kind="POSTDELIST_METADATA_HINT"
            else:kind="WITHIN_METADATA_LIFETIME_OR_BOUNDARY"
        counts[kind]+=1;by_year[str(r["year"])][kind]+=1
        candidates.append({"symbol":s,"day":str(d),"year":r["year"],
                           "previous_status":r["status"],"metadata_review":kind})
    P.require(len(candidates)==evidence["not_supported_nontrading_keys"],"STOCK_BASIC_GAP_CONSERVATION")
    return {"counts":dict(counts),"counts_by_year":{y:dict(c) for y,c in sorted(by_year.items())},
            "records":candidates,"metadata_snapshot_not_pit":True,
            "formal_market_files_written":False,"qmt_download_calls":0}

def run(root,work):
    import baostock as bs
    import backtest_targeted_day_repair as H
    _,reports,_,_=P.plan(work)
    ep=work/"day-status-evidence.json"
    evidence=P.load(ep)
    P.require(evidence["format"]=="backtest_day_status_evidence_v1","STOCK_BASIC_EVIDENCE_FORMAT")
    base=H.L.storage_root(root)
    hashes={}
    for year,doc in reports.items():
        p=H.annual(base,"day",int(year))
        expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(p)==expected==evidence["annual_day_sha256"][year],"STOCK_BASIC_STALE_DAY:"+year)
        hashes[year]=expected
    actual={(int(y),r["symbol"],r["day"]) for y,doc in reports.items() for r in doc["records"]}
    keys={(r["year"],r["symbol"],r["day"]) for r in evidence["records"]}
    P.require(actual==keys and len(keys)==len(evidence["records"]),"STOCK_BASIC_EVIDENCE_KEYS")
    symbols={r["symbol"] for r in evidence["records"] if r["status"] not in SUPPORTED}
    snapshot=work/"baostock-stock-basic-snapshot.json"
    if snapshot.exists():
        cached=P.load(snapshot)
        P.require(cached["format"]=="baostock_stock_basic_snapshot_v1"
                  and set(cached["requested_symbols"])>=symbols,"STOCK_BASIC_SNAPSHOT_SCOPE")
        metadata=cached["metadata"];queries=0
    else:
        login=bs.login()
        P.require(login.error_code=="0","STOCK_BASIC_LOGIN")
        try:
            rs=bs.query_stock_basic()
            P.require(rs.error_code=="0" and tuple(rs.fields)==FIELDS,"STOCK_BASIC_QUERY_SCHEMA")
            rows=[]
            while rs.next():
                rows.append(rs.get_row_data())
                P.require(len(rows)<=20000,"STOCK_BASIC_ROW_LIMIT")
            P.require(rs.error_code=="0" and bool(rows),"STOCK_BASIC_CURSOR")
        finally:bs.logout()
        metadata=parse_metadata(rows,symbols)
        H.S._save(snapshot,{"format":"baostock_stock_basic_snapshot_v1",
                 "retrieved_at":datetime.now(H.L.UTC8).isoformat(),"requested_symbols":sorted(symbols),
                 "provider_rows":len(rows),"metadata":metadata})
        queries=1
    result=review(reports,evidence,metadata)
    result.update(format="backtest_stock_basic_evidence_v1",provider_queries=queries,
                  metadata_symbols=len(metadata),target_symbols=len(symbols),
                  source_snapshot_sha256=H.L.hash_file(snapshot),day_status_sha256=H.L.hash_file(ep),
                  annual_day_sha256=hashes)
    for year,expected in hashes.items():
        P.require(H.L.hash_file(H.annual(base,"day",int(year)))==expected,"STOCK_BASIC_DAY_CHANGED")
    H.S._save(work/"stock-basic-evidence.json",result)
    print("STOCK_BASIC_EVIDENCE="+json.dumps({k:v for k,v in result.items() if k not in ("records","annual_day_sha256")},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--worker",action="store_true")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    if not a.worker:
        try:sys.exit(subprocess.run([sys.executable,"-u","-B",str(Path(__file__).resolve()),
                       "--root",str(a.root),"--work",str(a.work),"--worker"],timeout=180).returncode)
        except subprocess.TimeoutExpired:
            print("STOCK_BASIC_TIMEOUT=180",flush=True)
            sys.exit(124)
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)

if __name__=="__main__":main()
