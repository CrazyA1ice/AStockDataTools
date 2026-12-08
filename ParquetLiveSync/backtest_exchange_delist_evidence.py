#!/usr/bin/env python3
"""Corroborate exact post-delisting hints against official exchange lists.

No individual symbol queries, no new packages, no market writes. The SSE
DELIST_DATE field is conservatively retained as corroboration, not as an
explicit termination-date certification. SZSE uses its termination tab.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import backtest_exact_gap_source_pilot as P
import backtest_stock_basic_evidence as S
import backtest_lifecycle_evidence_pilot as E

SSE_URL="https://query.sse.com.cn/commonQuery.do"
SZSE_URL="https://www.szse.cn/api/report/ShowReport"
SSE_PARAMS={"sqlId":"COMMON_SSE_CP_GPJCTPZ_GPLB_GP_L","isPagination":"true",
            "STOCK_CODE":"","CSRC_CODE":"","REG_PROVINCE":"","STOCK_TYPE":"1,2,8",
            "COMPANY_STATUS":"3","type":"inParams","pageHelp.cacheSize":"1",
            "pageHelp.beginPage":"1","pageHelp.pageSize":"500","pageHelp.pageNo":"1","pageHelp.endPage":"1"}
SZSE_PARAMS={"SHOWTYPE":"xlsx","CATALOGID":"1793_ssgs","TABKEY":"tab2","random":"0.6935816432433362"}
MATCH="EXCHANGE_TERMINATION_DATE_CORROBORATED"
SH_MATCH="SSE_DELIST_FIELD_CORROBORATED_NOT_CERTIFIED"

def parse_date(value):
    s=str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?: 00:00:00)?",s):return None
    try:return date.fromisoformat(s[:10])
    except ValueError:return None

def parse_list(market,rows):
    by=defaultdict(list)
    for r in rows:
        if market=="SH":
            # Use the A-share security code if the response supplies it.
            code=str(r.get("A_STOCK_CODE") or r.get("COMPANY_CODE") or "").strip()
            ipo=parse_date(r.get("LIST_DATE"));out=parse_date(r.get("DELIST_DATE"))
            name=str(r.get("COMPANY_ABBR",""))
            if not re.fullmatch(r"6\d{5}",code):continue
        else:
            code=str(r.get("证券代码","")).strip()
            if not re.fullmatch(r"\d{1,6}",code):continue
            code=code.zfill(6)
            if not re.fullmatch(r"[03]\d{5}",code):continue
            ipo=parse_date(r.get("上市日期"));out=parse_date(r.get("终止上市日期"))
            name=str(r.get("证券简称",""))
        if ipo is None or out is None or out<ipo:continue
        by[market+code].append({"ipo":str(ipo),"out":str(out),"name":name})
    return dict(by)

def controls(market,listed):
    known={s:doc["delisted_from"] for s,doc in E.EVIDENCE.items()
           if s.startswith(market) and doc.get("delisted_from")}
    results={s:{"expected":d,"actual":sorted({r["out"] for r in listed.get(s,[])})}
             for s,d in sorted(known.items())}
    passed=bool(results) and all(r["actual"]==[r["expected"]] for r in results.values())
    return passed,results

def review(metadata_review,metadata,listed,enabled):
    rows=[];counts=Counter();years=defaultdict(Counter);symbols=defaultdict(Counter)
    for r in metadata_review["records"]:
        s=r["symbol"];market=s[:2];old=r["metadata_review"]
        status=old;entry=None
        if old=="POSTDELIST_METADATA_HINT":
            if not enabled.get(market):status="EXCHANGE_SOURCE_UNVERIFIED"
            else:
                matches=listed.get(market,{}).get(s,[])
                limits=S.boundaries(metadata.get(s,[]))
                if not matches:status="EXCHANGE_LIST_NO_MATCH"
                elif len(matches)!=1 or not limits or limits[1] is None:status="EXCHANGE_IDENTITY_AMBIGUOUS"
                else:
                    entry=matches[0];ipo,out=limits
                    if entry["ipo"]!=str(ipo) or entry["out"]!=str(out):
                        status="EXCHANGE_BAOSTOCK_DATE_DISAGREEMENT"
                    elif date.fromisoformat(r["day"])<=out:
                        status="EXCHANGE_DATE_BOUNDARY_UNRESOLVED"
                    else:status=MATCH if market=="SZ" else SH_MATCH
        row={**r,"exchange_review":status}
        if entry:row["exchange_entry"]=entry
        rows.append(row);counts[status]+=1;years[str(r["year"])][status]+=1;symbols[s][status]+=1
    P.require(len(rows)==sum(metadata_review["counts"].values()),"EXCHANGE_GAP_CONSERVATION")
    return {"counts":dict(counts),"counts_by_year":{y:dict(c) for y,c in sorted(years.items())},
            "records":rows,"symbols":{s:dict(c) for s,c in sorted(symbols.items())},
            "formal_market_files_written":False,"historical_pit_master_certified":False,
            "qmt_download_calls":0}

def fetch(market):
    import requests
    url,params=(SSE_URL,SSE_PARAMS) if market=="SH" else (SZSE_URL,SZSE_PARAMS)
    with requests.get(url,params=params,headers={"User-Agent":"Mozilla/5.0",
          "Referer":"https://www.sse.com.cn/" if market=="SH" else "https://www.szse.cn/"},
          timeout=(10,25),stream=True) as response:
        response.raise_for_status()
        chunks=[];size=0
        for chunk in response.iter_content(65536):
            size+=len(chunk);P.require(size<=10*1024*1024,"EXCHANGE_RESPONSE_SIZE")
            chunks.append(chunk)
        return b"".join(chunks)

def decode(market,payload):
    if market=="SH":
        doc=json.loads(payload)
        rows=doc["result"]
        P.require(isinstance(rows,list) and bool(rows),"SSE_EMPTY_RESULT")
        page=doc.get("pageHelp") or {}
        total=page.get("total")
        if total is not None:P.require(int(total)<=len(rows),"SSE_TRUNCATED_LIST")
        P.require(any("DELIST_DATE" in r for r in rows),"SSE_DATE_FIELD")
        return rows
    import pandas as pd
    df=pd.read_excel(BytesIO(payload),dtype=str).fillna("")
    P.require(set(("证券代码","证券简称","上市日期","终止上市日期"))<=set(df.columns)
              and not df.empty,"SZSE_TERMINATION_SCHEMA")
    return df.to_dict("records")

def run(root,work):
    import backtest_targeted_day_repair as H
    _,reports,_,_=P.plan(work)
    ep=work/"day-status-evidence.json";mp=work/"stock-basic-evidence.json"
    sp=work/"baostock-stock-basic-snapshot.json"
    evidence=P.load(ep);meta=P.load(mp);snapshot=P.load(sp)
    P.require(meta["format"]=="backtest_stock_basic_evidence_v1"
              and meta["day_status_sha256"]==H.L.hash_file(ep)
              and meta["source_snapshot_sha256"]==H.L.hash_file(sp),"EXCHANGE_EVIDENCE_STALE")
    base=H.L.storage_root(root);hashes={}
    for year,doc in reports.items():
        path=H.annual(base,"day",int(year))
        digest=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(path)==digest==evidence["annual_day_sha256"][year]
                  ==meta["annual_day_sha256"][year],"EXCHANGE_DAY_SOURCE:"+year)
        hashes[year]=digest
    recomputed=S.review(reports,evidence,snapshot["metadata"])
    for field in ("records","counts","counts_by_year"):
        P.require(recomputed[field]==meta[field],"EXCHANGE_METADATA_REPLAY:"+field)
    out=work/("exchange-delist-evidence-"+datetime.now(H.L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir();listed={};enabled={};sources={}
    for market in ("SH","SZ"):
        try:
            payload=fetch(market)
            raw=out/(market+(".json" if market=="SH" else ".xlsx"))
            raw.write_bytes(payload)
            rows=decode(market,payload)
            listed[market]=parse_list(market,rows)
            passed,checks=controls(market,listed[market])
            enabled[market]=passed
            sources[market]={"source_url":SSE_URL if market=="SH" else SZSE_URL,
                "raw_sha256":H.L.hash_file(raw),"raw_rows":len(rows),
                "parsed_symbols":len(listed[market]),"control_pass":passed,"controls":checks}
        except Exception as exc:
            enabled[market]=False
            sources[market]={"control_pass":False,"error":str(exc)[:300],"error_type":type(exc).__name__}
        print("EXCHANGE_DELIST_SOURCE="+json.dumps({"market":market,**sources[market]},sort_keys=True),flush=True)
    result=review(meta,snapshot["metadata"],listed,enabled)
    result.update(format="backtest_exchange_delist_evidence_v1",sources=sources,
                  prior_day_status_sha256=H.L.hash_file(ep),prior_metadata_sha256=H.L.hash_file(mp),
                  annual_day_sha256=hashes,run_dir=str(out))
    for year,digest in hashes.items():
        P.require(H.L.hash_file(H.annual(base,"day",int(year)))==digest,"EXCHANGE_DAY_CHANGED")
    H.S._save(out/"receipt.json",result)
    H.S._save(work/"exchange-delist-evidence.json",result)
    print("EXCHANGE_DELIST_EVIDENCE="+json.dumps({k:v for k,v in result.items()
         if k not in ("records","annual_day_sha256","symbols")},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--worker",action="store_true")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    if not a.worker:
        try:sys.exit(subprocess.run([sys.executable,"-u","-B",str(Path(__file__).resolve()),
              "--root",str(a.root),"--work",str(a.work),"--worker"],timeout=180).returncode)
        except subprocess.TimeoutExpired:
            print("EXCHANGE_DELIST_TIMEOUT=180",flush=True);sys.exit(124)
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)
if __name__=="__main__":main()
