#!/usr/bin/env python3
"""Replay pinned factor and QMT snapshots; compare events, not price series.

A same-date ratio match is evidence of factor compatibility only. It is not
an effective-date, historical price-basis, or point-in-time certification.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
import math
from pathlib import Path
import re
import pyarrow.parquet as pq
import backtest_adjustment_value_pilot as A
import backtest_exact_gap_source_pilot as P
import local_layout as L

TOLERANCE=0.001
MATCH="SAME_DATE_RATIO_WITHIN_DIAGNOSTIC_TOLERANCE"

def positive(value):
    return type(value) in (int,float) and math.isfinite(value) and value>0

def strict_pairs(pairs):
    result={}
    for k,v in pairs:
        P.require(k not in result,"ADJUSTMENT_DUPLICATE_JSON_KEY")
        result[k]=v
    return result

def parse_event(row,symbol):
    P.require(L.normal_symbol(row["symbol"])==symbol and row["item"]=="divid_factors",
              "ADJUSTMENT_EVENT_IDENTITY")
    payload=json.loads(row["payload_json"],object_pairs_hook=strict_pairs)
    token=payload["_index"]
    P.require(type(token) is str and re.fullmatch(r"[0-9]{8}",token),"ADJUSTMENT_EVENT_DATE")
    d=date.fromisoformat(token[:4]+"-"+token[4:6]+"-"+token[6:])
    t=payload["time"]
    P.require(positive(t) and int(t)==t and
              datetime.fromtimestamp(t/1000,L.UTC8).date()==d,"ADJUSTMENT_EVENT_CLOCK")
    asof=row["asof"]
    if type(asof) is str:asof=date.fromisoformat(asof)
    P.require(type(asof) is date and d<=asof and positive(payload["dr"]),
              "ADJUSTMENT_EVENT_VALUE")
    return d,{"dr":payload["dr"],"snapshot_asof":str(asof),
              "event_payload":payload}

def align(factors,events,cutoff):
    """factors: dated cumulative multipliers; events: dated QMT increments."""
    ordered=sorted(factors)
    P.require(bool(ordered) and all(type(d) is date and positive(factors[d]) for d in ordered),
              "ADJUSTMENT_FACTOR_VALUES")
    P.require(all(type(d) is date and positive(e["dr"]) for d,e in events.items()),
              "ADJUSTMENT_EVENT_VALUES")
    rows=[];counts=Counter()
    prev=None
    for d in ordered:
        value=factors[d]
        event=events.get(d)
        row={"day":str(d),"factor":value,"previous_day":str(prev) if prev else None,
             "previous_factor":factors[prev] if prev else None,"qmt_event":event}
        if prev is None:
            cls="INITIAL_FACTOR_BASELINE" if value==1 and event is None else "INITIAL_FACTOR_UNRESOLVED"
        else:
            ratio=value/factors[prev]
            P.require(positive(ratio),"ADJUSTMENT_FACTOR_RATIO")
            row["factor_ratio"]=ratio
            interval=sorted(k for k in events if prev<k<=d)
            row["qmt_dates_since_previous_factor"]=[str(k) for k in interval]
            if event is not None:
                err=abs(ratio/event["dr"]-1)
                row["relative_error"]=err
                cls=("INTERVAL_HAS_MULTIPLE_QMT_EVENTS" if len(interval)!=1 else
                     MATCH if err<=TOLERANCE else "SAME_DATE_RATIO_DISAGREEMENT")
            elif ratio==1 and not interval:cls="UNCHANGED_FACTOR_NO_SAME_DATE_EVENT"
            elif ratio==1:cls="UNCHANGED_FACTOR_WITH_QMT_INTERVAL_EVENT"
            else:cls="FACTOR_CHANGE_WITHOUT_SAME_DATE_QMT_EVENT"
        row["classification"]=cls;counts[cls]+=1;rows.append(row)
        prev=d
    missing=[]
    for d,e in sorted(events.items()):
        if d in factors:continue
        cls="QMT_EVENT_AFTER_PURCHASED_CUTOFF" if d>cutoff else "QMT_EVENT_WITHOUT_SAME_DATE_FACTOR"
        counts[cls]+=1
        missing.append({"day":str(d),"classification":cls,"qmt_event":e})
    errors=[r["relative_error"] for r in rows if r["classification"]==MATCH]
    return {"counts":dict(counts),"factor_rows":len(factors),"qmt_events":len(events),
            "same_date_event_keys":len(set(factors)&set(events)),
            "max_matched_relative_error":max(errors) if errors else None,
            "factor_records":rows,"unmatched_qmt_events":missing}

def unknown_pattern(s):
    # Only describe spelling, never infer exchange identity.
    return re.sub(r"[0-9]+",lambda m:"<"+str(len(m.group()))+" digits>",s)

def run(root,work,pin):
    import market_month_storage as S
    base=L.storage_root(root)
    report=work/"adjustment-value-pilot.json"
    P.require(report.is_file() and not report.is_symlink() and L.hash_file(report)==pin,
              "ADJUSTMENT_PILOT_PIN")
    doc=P.load(report)
    P.require(doc["format"]=="backtest_adjustment_value_pilot_v1" and
              doc["formal_market_files_written"] is False,"ADJUSTMENT_PILOT_FORMAT")
    purchased=doc["purchased"];path=A.safe_file(base/"复权因子"/"all.parquet",base)
    P.require(path.resolve()==Path(purchased["file"]).resolve() and
              L.hash_file(path)==purchased["sha256"],"ADJUSTMENT_FACTOR_PIN")
    with pq.ParquetFile(path) as pf:
        P.require(set(pf.schema_arrow.names)=={"symbol","d","hfq_factor"} and
                  pf.metadata.num_rows==purchased["rows"]<=A.MAX_ROWS and
                  sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))
                  <=A.MAX_BYTES,"ADJUSTMENT_FACTOR_SCHEMA")
        rows=pf.read(columns=["symbol","d","hfq_factor"]).to_pylist()
    factors=defaultdict(dict);unknown=Counter();cutoff=max(r["d"] for r in rows)
    for r in rows:
        raw=r["symbol"];d=r["d"];v=r["hfq_factor"]
        P.require(type(raw) is str and type(d) is date and positive(v),"ADJUSTMENT_FACTOR_ROW")
        s=L.normal_symbol(raw)
        if not A.CODE.fullmatch(s):
            unknown[raw]+=1;continue
        P.require(d not in factors[s],"ADJUSTMENT_FACTOR_DUPLICATE")
        factors[s][d]=v
    profiles=Counter()
    for raw,n in unknown.items():profiles[unknown_pattern(raw)]+=n
    P.require(sum(len(v) for v in factors.values())+sum(unknown.values())==len(rows),
              "ADJUSTMENT_FACTOR_CONSERVATION")
    pinned={path:purchased["sha256"]};results={};totals=Counter()
    for s in A.SYMBOLS:
        info=doc["qmt"]["samples"][s]
        P.require(info["status"]=="READ" and s in factors,"ADJUSTMENT_SAMPLE_MISSING:"+s)
        p=A.safe_file(Path(info["file"]),base/"qmt_extra"/"adjustments")
        P.require(L.hash_file(p)==info["sha256"],"ADJUSTMENT_QMT_PIN:"+s)
        pinned[p]=info["sha256"]
        with pq.ParquetFile(p) as pf:
            P.require(pf.metadata.num_rows==info["rows"]<=20000 and
                      sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))
                      <=A.MAX_BYTES,"ADJUSTMENT_QMT_BUDGET")
            raw=pf.read(columns=["asof","symbol","item","index","payload_json"]).to_pylist()
        events={}
        for r in raw:
            d,e=parse_event(r,s)
            P.require(d not in events,"ADJUSTMENT_QMT_DUPLICATE:"+s)
            events[d]=e
        result=align(factors[s],events,cutoff)
        results[s]=result;totals.update(result["counts"])
        summary={k:v for k,v in result.items() if k not in ("factor_records","unmatched_qmt_events")}
        summary["symbol"]=s
        summary["unresolved_dates"]=[{"day":r["day"],"classification":r["classification"],
              "relative_error":r.get("relative_error")} for r in result["factor_records"]
              if r["classification"] not in (MATCH,"INITIAL_FACTOR_BASELINE","UNCHANGED_FACTOR_NO_SAME_DATE_EVENT")]
        summary["qmt_only_dates"]=[{"day":r["day"],"classification":r["classification"]}
                                  for r in result["unmatched_qmt_events"]]
        print("ADJUSTMENT_EVENT_SYMBOL="+json.dumps(summary,sort_keys=True),flush=True)
    for p,digest in pinned.items():
        P.require(L.hash_file(p)==digest,"ADJUSTMENT_ALIGNMENT_SOURCE_CHANGED")
    P.require(L.hash_file(report)==pin,"ADJUSTMENT_PILOT_CHANGED")
    result={"format":"backtest_adjustment_event_alignment_v1","input_pilot_sha256":pin,
            "purchased_cutoff":str(cutoff),"purchased_rows":len(rows),
            "recognized_symbols":len(factors),"recognized_factor_rows":sum(len(v) for v in factors.values()),
            "unrecognized_rows":sum(unknown.values()),"unrecognized_distinct_raw_symbols":len(unknown),
            "unrecognized_patterns":dict(profiles),"unrecognized_examples":unknown.most_common(20),
            "diagnostic_relative_tolerance":TOLERANCE,"sample_symbols":list(A.SYMBOLS),
            "counts":dict(totals),"results":results,
            "source_sha256":{str(p):h for p,h in pinned.items()},
            "factor_direction_certified":False,"effective_event_dates_certified":False,
            "historical_price_basis_certified":False,"historical_pit_certified":False,
            "formal_market_files_written":False,"qmt_download_calls":0,"provider_queries":0}
    dest=work/"adjustment-event-alignment.json";S._save(dest,result)
    summary={k:v for k,v in result.items() if k not in ("results","source_sha256")}
    summary.update(report=str(dest),report_sha256=L.hash_file(dest))
    print("ADJUSTMENT_EVENT_ALIGNMENT="+json.dumps(summary,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--pilot-sha256",required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink() and re.fullmatch(r"[0-9a-f]{64}",a.pilot_sha256),
              "ADJUSTMENT_ALIGNMENT_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.pilot_sha256)
if __name__=="__main__":main()
