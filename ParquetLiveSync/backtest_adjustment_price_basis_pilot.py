#!/usr/bin/env python3
"""Pinned six-symbol event-window diagnostic and factor-only XBSE normalization.

Cash-only implied previous close is conditional on dr = P/(P-cash).
No price-basis certification, price transformation or historical code relabeling.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import re
import pyarrow.dataset as ds
import pyarrow.parquet as pq
import backtest_adjustment_event_alignment as E
import backtest_adjustment_value_pilot as A
import backtest_exact_gap_source_pilot as P
import backtest_targeted_day_repair as H
import local_layout as L

def factor_symbol(raw):
    s=L.normal_symbol(raw)
    m=re.fullmatch(r"(920[0-9]{3})\.XBSE",s)
    return "BJ"+m[1] if m else s

def inventory(rows):
    keys=set();symbols=set();mapped=set();counts=Counter()
    for r in rows:
        raw=r["symbol"];d=r["d"];v=r["hfq_factor"]
        P.require(type(raw) is str and type(d) is date and E.positive(v),"FACTOR_INVENTORY_ROW")
        old=L.normal_symbol(raw);s=factor_symbol(raw)
        if not A.CODE.fullmatch(s):
            counts["unrecognized"]+=1;continue
        P.require((s,d) not in keys,"FACTOR_NORMALIZED_COLLISION:"+s)
        keys.add((s,d));symbols.add(s)
        counts["recognized"]+=1
        if old!=s:
            mapped.add(s);counts["new_xbse_rows"]+=1
            if d<date(2025,10,9):counts["new_xbse_before_unified_switch"]+=1
    return {"rows":len(rows),"counts":dict(counts),"distinct_keys":len(keys),
            "distinct_symbols":len(symbols),"new_xbse_symbols":len(mapped),
            "historical_identity_certified":False,"factor_only_alias":True}

def implied_close(payload):
    if not all(k in payload for k in ("dr","interest","allotNum","allotPrice","stockBonus","stockGift","gugai")):
        return None
    if not all(type(payload[k]) in (int,float) and math.isfinite(payload[k]) for k in
               ("dr","interest","allotNum","allotPrice","stockBonus","stockGift","gugai")):return None
    if any(payload[k]!=0 for k in ("allotNum","stockBonus","stockGift","gugai")):return None
    dr=payload["dr"];cash=payload["interest"]
    if cash<=0 or dr<=1.0005:return None
    return cash*dr/(dr-1)

def diagnose(event,bars):
    d=date.fromisoformat(event["day"])
    prior=sorted(k for k in bars if d-timedelta(days=7)<=k<d)
    row={"day":str(d),"previous_observed_day":str(prior[-1]) if prior else None}
    if not prior or d not in bars or not H.valid(bars[prior[-1]]) or not H.valid(bars[d]):
        return {**row,"classification":"MISSING_OR_NONTRADED_EVENT_WINDOW"}
    payload=event["qmt_event"]["event_payload"];expected=implied_close(payload)
    if expected is None:return {**row,"classification":"CASH_ONLY_FORMULA_NOT_APPLICABLE"}
    c=bars[prior[-1]]["close"];o=bars[d]["open"]
    factor=event["previous_factor"]
    P.require(E.positive(factor),"PRICE_BASIS_FACTOR")
    raw_error=abs(c/expected-1);hfq_error=abs(c/factor/expected-1)
    # Diagnostic only: rounded dr and differing dividend accounting can affect the residual.
    raw=math.isclose(c,expected,rel_tol=.002,abs_tol=.05)
    hfq=math.isclose(c/factor,expected,rel_tol=.002,abs_tol=.05)
    cls=("RAW_CLOSE_COMPATIBLE_ONLY" if raw and not hfq else
         "HFQ_CLOSE_COMPATIBLE_ONLY" if hfq and not raw else
         "BOTH_HYPOTHESES_COMPATIBLE" if raw and hfq else "NEITHER_HYPOTHESIS_COMPATIBLE")
    return {**row,"classification":cls,"implied_unadjusted_previous_close":expected,
            "observed_previous_close":c,"event_open":o,"prior_hfq_factor":factor,
            "raw_relative_error":raw_error,"hfq_relative_error":hfq_error,
            "previous_observed_not_independent_session_certification":True}

def run(root,work,pin):
    import market_month_storage as S
    base=L.storage_root(root);report=work/"adjustment-event-alignment.json"
    P.require(report.is_file() and not report.is_symlink() and L.hash_file(report)==pin,"PRICE_ALIGNMENT_PIN")
    doc=P.load(report)
    P.require(doc["format"]=="backtest_adjustment_event_alignment_v1"
              and doc["formal_market_files_written"] is False,"PRICE_ALIGNMENT_FORMAT")
    sources={}
    for raw,h in doc["source_sha256"].items():
        p=A.safe_file(Path(raw),base)
        P.require(L.hash_file(p)==h,"PRICE_SOURCE_PIN")
        sources[p]=h
    factor=A.safe_file(base/"复权因子"/"all.parquet",base)
    P.require(factor in sources,"PRICE_FACTOR_PIN")
    with pq.ParquetFile(factor) as pf:
        P.require(pf.metadata.num_rows==doc["purchased_rows"]<=A.MAX_ROWS
                  and sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))<=A.MAX_BYTES,
                  "PRICE_FACTOR_BUDGET")
        inv=inventory(pf.read(columns=["symbol","d","hfq_factor"]).to_pylist())
    print("FACTOR_XBSE_INVENTORY="+json.dumps(inv,sort_keys=True),flush=True)
    targets=defaultdict(list);windows=defaultdict(set)
    for symbol,result in doc["results"].items():
        P.require(symbol in A.SYMBOLS,"PRICE_SYMBOL_SCOPE")
        for event in result["factor_records"]:
            if event["classification"]!=E.MATCH or event["day"]<"2024-01-01":continue
            d=date.fromisoformat(event["day"])
            targets[symbol].append(event)
            for i in range(8):
                t=d-timedelta(days=i)
                path=H.annual(base,"day",t.year) if t.year<2026 else base/"day"/(t.strftime("%Y-%m")+".parquet")
                windows[path].add((symbol,t))
    P.require(sum(map(len,targets.values()))<=100 and len(windows)<=20,"PRICE_WINDOW_BUDGET")
    bars=defaultdict(dict);day_sources={}
    for path,keys in sorted(windows.items()):
        P.require(path.is_file() and not any(p.is_symlink() for p in (path,*path.parents))
                  and path.resolve().is_relative_to(base.resolve()),"PRICE_DAY_PATH")
        before=L.hash_file(path);day_sources[path]=before
        dataset=ds.dataset(str(path),format="parquet");L.validate_schema(dataset.schema)
        lo=min(d for s,d in keys);hi=max(d for s,d in keys)+timedelta(days=1)
        start=int(datetime(lo.year,lo.month,lo.day,tzinfo=L.UTC8).timestamp()*1000)
        end=int(datetime(hi.year,hi.month,hi.day,tzinfo=L.UTC8).timestamp()*1000)
        aliases=H.aliases({s for s,d in keys})
        predicate=(ds.field("ts")>=start)&(ds.field("ts")<end)&ds.field("symbol").isin(aliases+[x.lower() for x in aliases])
        for batch in dataset.scanner(columns=list(L.COLS),filter=predicate,batch_size=65536).to_batches():
            for r in batch.to_pylist():
                s=L.normal_symbol(r["symbol"]);d=L.market_ts_day(r["ts"])
                if (s,d) not in keys:continue
                P.require(d not in bars[s],"PRICE_DAY_DUPLICATE")
                bars[s][d]=r
        P.require(L.hash_file(path)==before,"PRICE_DAY_CHANGED")
    records=[];counts=Counter()
    for s,events in sorted(targets.items()):
        for e in events:
            r={"symbol":s,**diagnose(e,bars[s])};records.append(r);counts[r["classification"]]+=1
    for path,h in {**sources,**day_sources}.items():
        P.require(L.hash_file(path)==h,"PRICE_FINAL_SHA")
    P.require(L.hash_file(report)==pin,"PRICE_ALIGNMENT_CHANGED")
    result={"format":"backtest_adjustment_price_basis_pilot_v1","alignment_sha256":pin,
            "factor_inventory":inv,"event_windows":len(records),"counts":dict(counts),"records":records,
            "day_source_sha256":{str(p):h for p,h in day_sources.items()},
            "historical_price_basis_certified":False,"historical_pit_certified":False,
            "formal_market_files_written":False,"qmt_download_calls":0,"provider_queries":0}
    dest=work/"adjustment-price-basis-pilot.json";S._save(dest,result)
    print("ADJUSTMENT_PRICE_BASIS="+json.dumps({**{k:v for k,v in result.items() if k!="day_source_sha256"},
            "report_sha256":L.hash_file(dest)},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--alignment-sha256",required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink() and re.fullmatch(r"[0-9a-f]{64}",a.alignment_sha256),"PRICE_WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.alignment_sha256)
if __name__=="__main__":main()
