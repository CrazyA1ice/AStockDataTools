#!/usr/bin/env python3
"""Combine exact gap evidence without promoting weaker tiers or writing bars."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_day_status_evidence as D
import backtest_lifecycle_evidence_pilot as E
import backtest_stock_basic_evidence as S
import backtest_exchange_delist_evidence as X

def key(r):
    return (int(r["year"]),r["symbol"],r["day"])

def index(rows):
    result={key(r):r for r in rows}
    P.require(len(result)==len(rows),"CLOSEOUT_DUPLICATE_KEY")
    return result

def combine(day,exchange):
    base=index(day["records"]);cross=index(exchange["records"])
    supported=set(E.NONTRADING_CLASSES)|{D.STRICT}
    expected={k for k,r in base.items() if r["status"] not in supported}
    P.require(set(cross)==expected,"CLOSEOUT_CROSS_SCOPE")
    P.require(dict(Counter(r["status"] for r in base.values()))==day["counts"]
              and len(base)==day["gap_keys"],"CLOSEOUT_DAY_COUNTS")
    P.require(dict(Counter(r["exchange_review"] for r in cross.values()))==exchange["counts"],
              "CLOSEOUT_EXCHANGE_COUNTS")
    counts=Counter();years=defaultdict(Counter);residual=Counter();groups=defaultdict(list)
    records=[]
    for k,r in sorted(base.items()):
        extra=cross.get(k)
        status=r["status"]
        if extra:
            P.require(extra["previous_status"]==status,"CLOSEOUT_PRIOR_STATUS")
        if status in E.NONTRADING_CLASSES:tier="NOTICE_NONTRADING"
        elif status==D.STRICT:tier="STRICT_PROVIDER_NONTRADING"
        elif extra and extra["exchange_review"]==X.MATCH:tier="SZ_TERMINATION_CORROBORATION"
        elif extra and extra["exchange_review"]==X.SH_MATCH:tier="SH_DELIST_FIELD_CORROBORATION_NOT_CERTIFIED"
        else:
            tier="RESIDUAL_REVIEW"
            residual[status]+=1
            groups[(k[0],k[1],status)].append(k[2])
        counts[tier]+=1;years[str(k[0])][tier]+=1
        records.append({**r,"evidence_tier":tier,"exchange_review":extra,
                        "allow_synthetic_bar":False,"authorize_trade_from_gap":False})
    return {"gap_keys":len(base),"counts":dict(counts),
            "counts_by_year":{y:dict(c) for y,c in sorted(years.items())},
            "residual_by_prior_status":dict(residual),
            "residual_jobs":[{"year":y,"symbol":s,"prior_status":status,"keys":len(days),
                              "dates":days} for (y,s,status),days in sorted(groups.items())],
            "records":records,"gap_only_not_universe":True,
            "historical_pit_master_certified":False,"formal_market_files_written":False,
            "provider_queries":0,"qmt_download_calls":0}

def run(root,work):
    import backtest_targeted_day_repair as H
    _,reports,_,_=P.plan(work)
    ep=work/"day-status-evidence.json";mp=work/"stock-basic-evidence.json"
    sp=work/"baostock-stock-basic-snapshot.json";xp=work/"exchange-delist-evidence.json"
    day,meta,snapshot,exchange=(P.load(p) for p in (ep,mp,sp,xp))
    P.require(day["format"]=="backtest_day_status_evidence_v1"
              and meta["format"]=="backtest_stock_basic_evidence_v1"
              and snapshot["format"]=="baostock_stock_basic_snapshot_v1"
              and exchange["format"]=="backtest_exchange_delist_evidence_v1"
              and meta["day_status_sha256"]==exchange["prior_day_status_sha256"]==H.L.hash_file(ep)
              and exchange["prior_metadata_sha256"]==H.L.hash_file(mp)
              and meta["source_snapshot_sha256"]==H.L.hash_file(sp),"CLOSEOUT_EVIDENCE_BINDING")
    base=H.L.storage_root(root);hashes={}
    for y,doc in reports.items():
        p=H.annual(base,"day",int(y));expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(p)==expected==day["annual_day_sha256"][y]
                  ==meta["annual_day_sha256"][y]==exchange["annual_day_sha256"][y],"CLOSEOUT_DAY_SHA:"+y)
        hashes[y]=expected
    original={(int(y),r["symbol"],r["day"]) for y,doc in reports.items() for r in doc["records"]}
    P.require(original==set(index(day["records"])),"CLOSEOUT_FROZEN_SCOPE")
    rebuilt=S.review(reports,day,snapshot["metadata"])
    for field in ("records","counts","counts_by_year"):
        P.require(rebuilt[field]==meta[field],"CLOSEOUT_METADATA_REPLAY:"+field)
    run_dir=Path(exchange["run_dir"])
    P.require(run_dir.is_dir() and not run_dir.is_symlink() and run_dir.resolve().parent==work.resolve()
              and run_dir.name.startswith("exchange-delist-evidence-"),"CLOSEOUT_EXCHANGE_DIR")
    listed={};enabled={}
    for market,name in (("SH","SH.json"),("SZ","SZ.xlsx")):
        raw=run_dir/name;source=exchange["sources"][market]
        P.require(raw.is_file() and not raw.is_symlink() and raw.stat().st_size<=10*1024*1024
                  and H.L.hash_file(raw)==source["raw_sha256"],"CLOSEOUT_RAW_SHA:"+market)
        listed[market]=X.parse_list(market,X.decode(market,raw.read_bytes()))
        enabled[market],checks=X.controls(market,listed[market])
        P.require(enabled[market]==source["control_pass"] and checks==source["controls"],"CLOSEOUT_CONTROL_REPLAY")
    replay=X.review(meta,snapshot["metadata"],listed,enabled)
    for field in ("records","counts","counts_by_year"):
        P.require(replay[field]==exchange[field],"CLOSEOUT_EXCHANGE_REPLAY:"+field)
    result=combine(day,exchange)
    result.update(format="backtest_day_evidence_closeout_v1",annual_day_sha256=hashes,
                  evidence_input_sha256={p.name:H.L.hash_file(p) for p in (ep,mp,sp,xp)})
    for y,digest in hashes.items():
        P.require(H.L.hash_file(H.annual(base,"day",int(y)))==digest,"CLOSEOUT_DAY_CHANGED")
    path=work/"day-evidence-closeout.json";H.S._save(path,result)
    summary={k:v for k,v in result.items() if k not in ("records","residual_jobs","annual_day_sha256")}
    summary["residual_job_groups"]=len(result["residual_jobs"])
    summary["output_sha256"]=H.L.hash_file(path)
    print("DAY_EVIDENCE_CLOSEOUT="+json.dumps(summary,sort_keys=True),flush=True)
    for group in sorted(result["residual_jobs"],key=lambda r:(-r["keys"],r["year"],r["symbol"]))[:30]:
        print("DAY_RESIDUAL_JOB="+json.dumps({k:v for k,v in group.items() if k!="dates"},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)
if __name__=="__main__":main()
