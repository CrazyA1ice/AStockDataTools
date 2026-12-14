#!/usr/bin/env python3
"""Resumable narrow-field historical ST backfill; provider evidence only.

No historical OHLC download, no QMT calls, no inferred dates or formal writes.
One full-range BaoStock request per security, subject to provider pagination.
"""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
from datetime import date
import json
from pathlib import Path
import re
import time
import pyarrow.parquet as pq
import backtest_exact_gap_source_pilot as P
import backtest_adjustment_price_basis_pilot as B
import backtest_historical_st_evidence as ST
import local_layout as L
import market_month_storage as S

FIELDS=("date","code","preclose","adjustflag","tradestatus","isST")
START=date(2011,1,1)
PRIORITY=("SH600898","SH603963","SZ000584","SH600190","SH600290","SH601268",
          "SH600519","SZ000001","SZ300750","SH688001","SH600036","SZ000858")

def parse(rows,symbol,end):
    code=symbol[:2].lower()+"."+symbol[2:];out={}
    for row in rows:
        P.require(len(row)==len(FIELDS),"ST_BACKFILL_FIELDS")
        r=dict(zip(FIELDS,row));d=date.fromisoformat(r["date"])
        P.require(START<=d<=end and d not in out and r["code"]==code and r["adjustflag"]=="3"
                  and r["tradestatus"] in ("0","1","") and r["isST"] in ("0","1",""),
                  "ST_BACKFILL_ROW_SCOPE")
        out[d]=r
    return out

def collect(bs,symbol,end):
    code=symbol[:2].lower()+"."+symbol[2:]
    rs=bs.query_history_k_data_plus(code,",".join(FIELDS),start_date=str(START),
                                   end_date=str(end),frequency="d",adjustflag="3")
    P.require(rs.error_code=="0","ST_BACKFILL_QUERY:"+str(rs.error_msg))
    P.require(tuple(rs.fields)==FIELDS,"ST_BACKFILL_SCHEMA")
    rows=[]
    while rs.next():
        rows.append(rs.get_row_data())
        P.require(len(rows)<=(end-START).days+1,"ST_BACKFILL_ROW_BUDGET")
    P.require(rs.error_code=="0","ST_BACKFILL_CURSOR:"+str(rs.error_msg))
    return rows

def compare(raw,existing):
    counts=Counter()
    for d,st in existing.items():
        r=raw.get(d)
        if r is None:counts["CONTROL_DATE_ABSENT"]+=1
        elif r["isST"] not in ("0","1"):counts["CONTROL_ST_UNKNOWN"]+=1
        elif (r["isST"]=="1")!=st:counts["CONTROL_ST_CONFLICT"]+=1
        else:counts["CONTROL_ST_MATCH"]+=1
    return dict(counts)

def choose(symbols,folder,limit):
    order=[s for s in PRIORITY if s in symbols]+sorted(set(symbols)-set(PRIORITY))
    return [s for s in order if not (folder/(s+".json")).exists()][:limit]

def run(root,work,end,limit,factor_pin,st_pin):
    import baostock as bs
    base=L.storage_root(root);factor=base/"复权因子"/"all.parquet"
    manifest=work/"historical-st-evidence.json";evidence=work/"historical-st-evidence.parquet"
    P.require(L.hash_file(factor)==factor_pin and L.hash_file(manifest)==st_pin,"ST_BACKFILL_INPUT_PIN")
    m=P.load(manifest)
    P.require(m["format"]=="backtest_historical_st_evidence_v1" and L.hash_file(evidence)==m["parquet_sha256"],
              "ST_BACKFILL_EVIDENCE")
    with pq.ParquetFile(factor) as pf:
        P.require(0<pf.metadata.num_rows<=200000,"ST_BACKFILL_FACTOR_BUDGET")
        symbols={B.factor_symbol(r["symbol"]) for r in pf.read(columns=["symbol"]).to_pylist()}
    symbols={s for s in symbols if re.fullmatch(r"(SH|SZ)[0-9]{6}",s)}
    folder=work/("st-history-backfill-"+str(end))
    P.require(not folder.is_symlink(),"ST_BACKFILL_FOLDER")
    folder.mkdir(exist_ok=True)
    scope={"format":"historical_st_backfill_scope_v1","start":str(START),"end":str(end),
           "factor_sha256":factor_pin,"st_manifest_sha256":st_pin,"universe_symbols":len(symbols),
           "universe_scope":"PURCHASED_FACTOR_SH_SZ_IDENTIFIERS_ONLY"}
    scopefile=folder/"scope.json"
    if scopefile.exists():P.require(P.load(scopefile)==scope,"ST_BACKFILL_SCOPE_CHANGED")
    else:S._save(scopefile,scope)
    selected=choose(symbols,folder,limit)
    controls=defaultdict(dict)
    with pq.ParquetFile(evidence) as pf:
        P.require(pf.schema_arrow==ST.SCHEMA and pf.metadata.num_rows==m["rows"]<=1000000,"ST_BACKFILL_EVIDENCE_SCHEMA")
        for r in pf.read(columns=["symbol","d","is_st"]).to_pylist():
            if r["symbol"] in selected and r["d"]<=end:controls[r["symbol"]][r["d"]]=r["is_st"]
    started=time.monotonic();done=[];queries=0
    if selected:
        login=bs.login()
        P.require(login.error_code=="0","ST_BACKFILL_LOGIN:"+str(login.error_msg))
        try:
            for s in selected:
                queries+=1
                rows=collect(bs,s,end);raw=parse(rows,s,end)
                counts=Counter("ST_TRUE" if r["isST"]=="1" else "ST_FALSE" if r["isST"]=="0" else "ST_UNKNOWN" for r in raw.values())
                checks=compare(raw,controls[s])
                status=("EMPTY_PROVIDER_UNKNOWN" if not raw else "CONTROL_CONFLICT_OR_GAP" if any(v for k,v in checks.items() if k!="CONTROL_ST_MATCH")
                        else "PROVIDER_ROWS_ONLY")
                receipt={"format":"historical_st_provider_receipt_v1","symbol":s,"start":str(START),"end":str(end),
                         "fields":list(FIELDS),"provider_rows":rows,"row_count":len(raw),
                         "first_date":str(min(raw)) if raw else None,"last_date":str(max(raw)) if raw else None,
                         "counts":dict(counts),"control_counts":checks,"status":status,
                         "historical_pit_certified":False,"complete_history_certified":False}
                path=folder/(s+".json");P.require(not path.exists(),"ST_BACKFILL_RECEIPT_EXISTS")
                S._save(path,receipt)
                item={k:v for k,v in receipt.items() if k!="provider_rows"}
                item["sha256"]=L.hash_file(path);done.append(item)
                print("ST_BACKFILL_SYMBOL="+json.dumps(item,sort_keys=True),flush=True)
        finally:bs.logout()
    P.require(L.hash_file(factor)==factor_pin and L.hash_file(manifest)==st_pin
              and L.hash_file(evidence)==m["parquet_sha256"],"ST_BACKFILL_INPUT_CHANGED")
    report={"format":"historical_st_backfill_batch_v1","scope":scope,"completed_this_batch":len(done),
            "receipt_files_present":sum((folder/(s+".json")).is_file() for s in symbols),
            "rows_this_batch":sum(r["row_count"] for r in done),"provider_queries":queries,
            "elapsed_seconds":round(time.monotonic()-started,3),"qmt_download_calls":0,
            "formal_market_files_written":False,"historical_pit_certified":False,
            "complete_history_certified":False,"receipts":done}
    dest=folder/("batch-"+str(time.time_ns())+".json");S._save(dest,report)
    print("ST_HISTORY_BACKFILL="+json.dumps({**{k:v for k,v in report.items() if k!="receipts"},
                    "report_sha256":L.hash_file(dest),"report":str(dest)},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--end",type=date.fromisoformat,required=True);p.add_argument("--limit",type=int,default=12)
    p.add_argument("--factor-sha256",required=True);p.add_argument("--st-sha256",required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink()
              and START<=a.end<=date.today() and 1<=a.limit<=500
              and all(re.fullmatch(r"[0-9a-f]{64}",v) for v in (a.factor_sha256,a.st_sha256)),"ST_BACKFILL_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.end,a.limit,a.factor_sha256,a.st_sha256)
if __name__=="__main__":main()
