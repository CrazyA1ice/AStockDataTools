#!/usr/bin/env python3
"""Extract dated ST evidence from already accepted BaoStock receipt bytes.

No new provider requests, historical OHLC scan, forward fill or PIT claim.
Only the previously calibrated, non-conflicting receipt jobs and observed
formal trading dates are eligible for the retrospective research view.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import re
import pyarrow as pa
import pyarrow.parquet as pq
import backtest_exact_gap_source_pilot as P
import backtest_baostock_day_pilot as B
import backtest_day_status_evidence as D
import backtest_targeted_day_repair as H
import local_layout as L

SCHEMA=pa.schema([("symbol",pa.string()),("d",pa.date32()),("is_st",pa.bool_()),
                  ("provider_preclose",pa.float64()),("receipt_sha256",pa.string()),
                  ("formal_day_sha256",pa.string())])

def select_rows(raw,gaps,gate,conflict):
    rows=[];counts=Counter()
    for d,r in sorted(raw.items()):
        if d in gaps:
            counts["GAP_DATE_EXCLUDED"]+=1;continue
        if not gate or conflict:
            counts["UNCALIBRATED_OR_CONFLICTING_JOB"]+=1;continue
        if r["tradestatus"]!="1" or r.get("numeric_invalid") or not H.valid(r):
            counts["NONTRADED_OR_INVALID"]+=1;continue
        if r.get("isST") not in ("0","1"):
            counts["ST_UNKNOWN"]+=1;continue
        pre=B.numeric(r.get("preclose"))
        rows.append((d,r["isST"]=="1",pre if pre is not None and pre>0 else None))
        counts["ST_TRUE" if r["isST"]=="1" else "ST_FALSE"]+=1
    return rows,counts

def evidence_index(doc):
    groups=defaultdict(list)
    for r in doc["records"]:
        if r.get("provider_receipt_content_sha256"):
            groups[(str(r["year"]),r["symbol"])].append(r)
    result={}
    for key,rows in groups.items():
        values={(r["provider_receipt_content_sha256"],r["provider_calibrated"],r["provider_control_conflict"]) for r in rows}
        P.require(len(values)==1,"ST_EVIDENCE_JOB_CONFLICT")
        result[key]=next(iter(values))
    return result

def run(root,work,pin):
    report=work/"day-status-evidence.json"
    P.require(report.is_file() and not report.is_symlink() and L.hash_file(report)==pin,"ST_STATUS_PIN")
    doc=P.load(report)
    P.require(doc["format"]=="backtest_day_status_evidence_v1" and doc["gap_only_not_universe"] is True
              and doc["formal_market_files_written"] is False,"ST_STATUS_FORMAT")
    jobs,reports,_,_=P.plan(work)
    receipts=B.existing_receipts(work,jobs,reports)
    idx=evidence_index(doc)
    P.require(set(idx)==set(receipts) and len(idx)==doc["reviewed_provider_jobs"],"ST_RECEIPT_SCOPE")
    base=L.storage_root(root);hashes={}
    for y,rep in reports.items():
        p=H.annual(base,"day",int(y));h=rep.get("source_day_sha256_after") or rep["source_day_sha256"]
        P.require(doc["annual_day_sha256"][y]==h and L.hash_file(p)==h,"ST_ANNUAL_PIN:"+y)
        hashes[p]=h
    rows=[];counts=Counter();years=defaultdict(Counter);eligible=0
    for (y,s),receipt in sorted(receipts.items()):
        digest,calibrated,conflict=idx[(y,s)]
        P.require(D.receipt_digest(receipt)==digest and calibrated==(receipt["summary"]["calibration"] is not None),
                  "ST_RECEIPT_PIN")
        raw=B.parse_rows(receipt["provider_rows"],s,{date.fromisoformat(x) for x in reports[y]["calendar"]})
        selected,c=select_rows(raw,jobs[(y,s)],calibrated,conflict)
        if calibrated and not conflict:eligible+=1
        counts.update(c);years[y].update(c)
        h=doc["annual_day_sha256"][y]
        rows.extend(dict(symbol=s,d=d,is_st=st,provider_preclose=pre,receipt_sha256=digest,formal_day_sha256=h)
                    for d,st,pre in selected)
    rows.sort(key=lambda r:(r["symbol"],r["d"]))
    P.require(len({(r["symbol"],r["d"]) for r in rows})==len(rows)==counts["ST_TRUE"]+counts["ST_FALSE"],
              "ST_KEY_CONSERVATION")
    for p,h in hashes.items():P.require(L.hash_file(p)==h,"ST_ANNUAL_CHANGED")
    P.require(L.hash_file(report)==pin,"ST_STATUS_CHANGED")
    out=work/"historical-st-evidence.parquet";tmp=out.with_suffix(".parquet.part")
    P.require(not out.is_symlink() and not tmp.exists(),"ST_OUTPUT_SCOPE")
    table=pa.Table.from_pylist(rows,schema=SCHEMA);pq.write_table(table,tmp,compression="zstd")
    with pq.ParquetFile(tmp) as pf:P.require(pf.read().equals(table),"ST_ROUNDTRIP")
    tmp.replace(out)
    manifest={"format":"backtest_historical_st_evidence_v1","scope":"PR125_PR127_RECEIPT_OBSERVED_DATES_ONLY",
              "source_status_sha256":pin,"parquet_sha256":L.hash_file(out),"rows":len(rows),
              "symbols":len({r["symbol"] for r in rows}),"receipt_jobs":len(receipts),
              "eligible_jobs":eligible,"counts":dict(counts),"counts_by_year":{y:dict(c) for y,c in sorted(years.items())},
              "annual_day_sha256":doc["annual_day_sha256"],"unknown_key_policy":"UNKNOWN_NO_FORWARD_FILL",
              "historical_pit_certified":False,"st_universe_complete":False,"limit_prices_certified":False,
              "formal_market_files_written":False,"provider_queries":0,"qmt_download_calls":0}
    dest=work/"historical-st-evidence.json";H.S._save(dest,manifest)
    print("HISTORICAL_ST_EVIDENCE="+json.dumps({**manifest,"manifest_sha256":L.hash_file(dest)},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--status-sha256",required=True);a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink() and re.fullmatch(r"[0-9a-f]{64}",a.status_sha256),"ST_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.status_sha256)
if __name__=="__main__":main()
