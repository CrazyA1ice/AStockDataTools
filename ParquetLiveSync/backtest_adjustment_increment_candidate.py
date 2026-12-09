#!/usr/bin/env python3
"""Offline post-cutoff factor candidate inventory. No formal factor promotion.

A snapshot with no newer events is not evidence of complete event coverage.
Historical aliases, ambiguous snapshots and inconsistent overlap fail closed.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import re
import pyarrow.parquet as pq
import backtest_adjustment_event_alignment as E
import backtest_adjustment_value_pilot as A
import backtest_adjustment_price_basis_pilot as B
import backtest_exact_gap_source_pilot as P
import local_layout as L

CUTOFF=date(2026,9,30)
OVERLAP_START=date(2024,1,1)
SNAPSHOT_NAME=re.compile(r"(\d{4}-\d{2}-\d{2})-[0-9a-f]+\.parquet")
READY="POST_CUTOFF_CANDIDATE_OVERLAP_MATCHED"

def select_snapshot(paths):
    dated=defaultdict(list)
    for p in paths:
        m=SNAPSHOT_NAME.fullmatch(p.name)
        if not m:return None,"UNRECOGNIZED_SNAPSHOT_NAME"
        d=date.fromisoformat(m[1])
        dated[d].append(p)
    if not dated:return None,"SNAPSHOT_ABSENT"
    latest=max(dated)
    if len(dated[latest])!=1:return None,"AMBIGUOUS_LATEST_SNAPSHOT"
    if latest<CUTOFF:return None,"SNAPSHOT_BEFORE_CUTOFF"
    return dated[latest][0],None

def review(factors,events,asof):
    P.require(type(asof) is date and asof>=CUTOFF and bool(factors)
              and all(type(d) is date and d<=CUTOFF and E.positive(v) for d,v in factors.items())
              and all(type(d) is date and d<=asof and E.positive(e["dr"]) for d,e in events.items()),
              "INCREMENT_INPUT")
    future=sorted(d for d in events if d>CUTOFF)
    result={"snapshot_asof":str(asof),"post_cutoff_events":len(future),"candidates":[]}
    if not future:return {**result,"status":"NO_POST_CUTOFF_EVENT_IN_SNAPSHOT"}
    aligned=E.align(factors,events,CUTOFF)
    controls=[r for r in aligned["factor_records"]
              if r["day"]>=str(OVERLAP_START) and r["classification"]==E.MATCH]
    allowed={E.MATCH,"UNCHANGED_FACTOR_NO_SAME_DATE_EVENT","INITIAL_FACTOR_BASELINE"}
    conflicts=[r["day"] for r in aligned["factor_records"]
               if r["day"]>=str(OVERLAP_START) and r["classification"] not in allowed]
    missing=[r["day"] for r in aligned["unmatched_qmt_events"]
             if str(OVERLAP_START)<=r["day"]<=str(CUTOFF)]
    result.update(recent_matched_events=len(controls),recent_factor_conflicts=conflicts,
                  recent_qmt_only_dates=missing)
    if conflicts or missing:return {**result,"status":"RECENT_OVERLAP_CONFLICT"}
    if not controls:return {**result,"status":"NO_RECENT_MATCHED_EVENT_CONTROL"}
    last=max(factors);v=factors[last]
    result.update(base_day=str(last),base_factor=v)
    for d in future:
        event=events[d];before=v;v*=event["dr"]
        P.require(E.positive(v),"INCREMENT_NONFINITE_FACTOR")
        result["candidates"].append({"day":str(d),"previous_factor":before,"dr":event["dr"],
                  "candidate_hfq_factor":v,"qmt_event":event,
                  "formal_admission":False,"historical_pit_certified":False})
    return {**result,"status":READY}

def run(root,work,pin,limit):
    import market_month_storage as S
    base=L.storage_root(root)
    report=work/"adjustment-price-basis-pilot.json"
    P.require(report.is_file() and not report.is_symlink() and L.hash_file(report)==pin,"INCREMENT_PRICE_PIN")
    price=P.load(report)
    P.require(price["format"]=="backtest_adjustment_price_basis_pilot_v1"
              and price["formal_market_files_written"] is False,"INCREMENT_PRICE_FORMAT")
    alignment=work/"adjustment-event-alignment.json"
    P.require(L.hash_file(alignment)==price["alignment_sha256"],"INCREMENT_ALIGNMENT_PIN")
    prior=P.load(alignment)
    factor=A.safe_file(base/"复权因子"/"all.parquet",base)
    digest=prior["source_sha256"][str(factor)]
    P.require(L.hash_file(factor)==digest,"INCREMENT_FACTOR_PIN")
    with pq.ParquetFile(factor) as pf:
        P.require(pf.metadata.num_rows==prior["purchased_rows"]<=A.MAX_ROWS
                  and sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))
                  <=A.MAX_BYTES,"INCREMENT_FACTOR_BUDGET")
        raw=pf.read(columns=["symbol","d","hfq_factor"]).to_pylist()
    inv=B.inventory(raw)
    P.require(inv==price["factor_inventory"] and max(r["d"] for r in raw)==CUTOFF,"INCREMENT_INVENTORY")
    factors=defaultdict(dict)
    for r in raw:
        s=B.factor_symbol(r["symbol"]);d=r["d"]
        P.require(d not in factors[s],"INCREMENT_DUPLICATE")
        factors[s][d]=r["hfq_factor"]
    folder=base/"qmt_extra"/"adjustments"
    P.require(folder.is_dir() and not folder.is_symlink(),"INCREMENT_QMT_FOLDER")
    dirs=defaultdict(list)
    for child in sorted(folder.iterdir()):
        if child.is_dir() and not child.is_symlink():
            dirs[L.normal_symbol(child.name)].append(child)
    P.require(len(dirs)<=10000,"INCREMENT_DIRECTORY_BUDGET")
    # Include all purchased SH/SZ names. BJ historical identity remains separate.
    eligible=sorted(s for s in factors if s.startswith(("SH","SZ")))
    if limit:eligible=eligible[:limit]
    counts=Counter();results={};pinned={};candidates=[]
    for i,s in enumerate(eligible,1):
        if i==1 or i%250==0:print("ADJUSTMENT_INCREMENT_PROGRESS="+str(i)+"/"+str(len(eligible)),flush=True)
        info={"status":"QMT_DIRECTORY_ABSENT_OR_AMBIGUOUS"}
        if len(dirs.get(s,[]))==1:
            snap=dirs[s][0]/"snapshots"
            if snap.is_dir() and not snap.is_symlink():
                files=sorted(snap.glob("*.parquet"))
                if len(files)>1000:info={"status":"SNAPSHOT_COUNT_BUDGET"}
                else:
                    try:
                        p,error=select_snapshot(files)
                        if error:info={"status":error}
                        else:
                            p=A.safe_file(p,folder);h=L.hash_file(p)
                            with pq.ParquetFile(p) as pf:
                                P.require(pf.metadata.num_rows<=20000 and
                                          sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))
                                          <=A.MAX_BYTES,"INCREMENT_SNAPSHOT_BUDGET")
                                rows=pf.read(columns=["asof","symbol","item","index","payload_json"]).to_pylist()
                            P.require(L.hash_file(p)==h,"INCREMENT_SNAPSHOT_CHANGED")
                            pinned[p]=h
                            asof=date.fromisoformat(p.name[:10]);events={}
                            for row in rows:
                                d,e=E.parse_event(row,s)
                                P.require(d not in events and e["snapshot_asof"]==str(asof),"INCREMENT_SNAPSHOT_IDENTITY")
                                events[d]=e
                            info=review(factors[s],events,asof) if rows else {"status":"EMPTY_SNAPSHOT_UNKNOWN"}
                            info.update(file=str(p),sha256=h)
                    except (ValueError,KeyError,TypeError,OverflowError,OSError) as exc:
                        info={"status":"SNAPSHOT_REJECTED","reason":str(exc)[:160]}
            else:info={"status":"SNAPSHOT_DIRECTORY_ABSENT"}
        counts[info["status"]]+=1;results[s]=info
        for row in info.get("candidates",[]):candidates.append({"symbol":s,**row})
    for p,h in pinned.items():P.require(L.hash_file(p)==h,"INCREMENT_FINAL_SNAPSHOT_SHA")
    P.require(L.hash_file(factor)==digest and L.hash_file(report)==pin
              and L.hash_file(alignment)==price["alignment_sha256"],"INCREMENT_FINAL_PIN")
    result={"format":"backtest_adjustment_increment_candidate_v1","cutoff":str(CUTOFF),
            "price_pilot_sha256":pin,"factor_sha256":digest,"symbols_reviewed":len(eligible),
            "bj_symbols_excluded":sum(s.startswith("BJ") for s in factors),
            "counts":dict(counts),"candidate_events":len(candidates),
            "candidate_symbols":len({r["symbol"] for r in candidates}),
            "snapshot_hashes":{str(p):h for p,h in pinned.items()},"results":results,"candidates":candidates,
            "event_coverage_certified":False,"historical_pit_certified":False,
            "formal_market_files_written":False,"formal_factor_files_written":False,
            "provider_queries":0,"qmt_download_calls":0}
    dest=work/"adjustment-increment-candidate.json";S._save(dest,result)
    summary={k:v for k,v in result.items() if k not in ("results","snapshot_hashes","candidates")}
    summary["post_cutoff_events_seen"]=sum(r.get("post_cutoff_events",0) for r in results.values())
    summary["report_sha256"]=L.hash_file(dest)
    print("ADJUSTMENT_INCREMENT_CANDIDATE="+json.dumps(summary,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--price-pilot-sha256",required=True);p.add_argument("--limit",type=int,default=0)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink() and re.fullmatch(r"[0-9a-f]{64}",a.price_pilot_sha256)
              and 0<=a.limit<=6000,"INCREMENT_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.price_pilot_sha256,a.limit)
if __name__=="__main__":main()
