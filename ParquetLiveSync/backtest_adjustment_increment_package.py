#!/usr/bin/env python3
"""Materialize a private post-cutoff candidate Parquet with replayable evidence.

Only replay symbols with observed post-cutoff events. Non-event inventories
remain reported assertions, not a certified complete corporate-action universe.
"""
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
import argparse
import json
import re
import pyarrow as pa
import pyarrow.parquet as pq
import backtest_adjustment_increment_candidate as I
import backtest_adjustment_event_alignment as E
import backtest_adjustment_value_pilot as A
import backtest_adjustment_price_basis_pilot as B
import backtest_exact_gap_source_pilot as P
import local_layout as L

SCHEMA=pa.schema([("symbol",pa.string()),("d",pa.date32()),("hfq_factor",pa.float64()),
                  ("previous_factor",pa.float64()),("dr",pa.float64()),
                  ("snapshot_asof",pa.date32()),("snapshot_sha256",pa.string()),
                  ("formal_admission",pa.bool_())])

def validate_report(doc, symbols):
    P.require(doc["format"]=="backtest_adjustment_increment_candidate_v1"
              and doc["cutoff"]==str(I.CUTOFF)
              and all(doc[k] is False for k in ("formal_market_files_written",
                    "formal_factor_files_written","event_coverage_certified","historical_pit_certified")),
              "PACKAGE_POLICY")
    results=doc["results"]
    P.require(set(results)==set(symbols) and len(results)==doc["symbols_reviewed"],
              "PACKAGE_SYMBOL_SCOPE")
    P.require(dict(Counter(r["status"] for r in results.values()))==doc["counts"],
              "PACKAGE_COUNTS")
    flat=[]
    for s,r in sorted(results.items()):
        items=r.get("candidates",[])
        P.require((r["status"]==I.READY)==bool(items),"PACKAGE_CANDIDATE_STATUS")
        if items:
            P.require(len(items)==r["post_cutoff_events"],"PACKAGE_EVENT_COUNT")
        for item in items:flat.append({"symbol":s,**item})
    P.require(flat==doc["candidates"] and len(flat)==doc["candidate_events"]
              and len({r["symbol"] for r in flat})==doc["candidate_symbols"],
              "PACKAGE_FLAT_RECONCILIATION")
    return results

def replay_symbol(symbol,factors,events,asof,prior):
    replay=I.review(factors,events,asof)
    P.require(replay=={k:v for k,v in prior.items() if k not in ("file","sha256")},
              "PACKAGE_REPLAY:"+symbol)
    rows=[];blocked=[]
    if replay["status"]==I.READY:
        for item in replay["candidates"]:
            d=date.fromisoformat(item["day"])
            P.require(d>I.CUTOFF and d not in factors and item["formal_admission"] is False
                      and item["historical_pit_certified"] is False,"PACKAGE_APPEND_ONLY")
            rows.append(dict(symbol=symbol,d=d,hfq_factor=item["candidate_hfq_factor"],
                  previous_factor=item["previous_factor"],dr=item["dr"],
                  snapshot_asof=asof,snapshot_sha256=prior["sha256"],formal_admission=False))
    else:
        for d,event in sorted(events.items()):
            if d>I.CUTOFF:blocked.append({"symbol":symbol,"day":str(d),
                "status":replay["status"],"event":event,"snapshot_sha256":prior["sha256"],
                "recent_factor_conflicts":replay.get("recent_factor_conflicts",[]),
                "recent_qmt_only_dates":replay.get("recent_qmt_only_dates",[])})
    P.require(len(rows)+len(blocked)==replay["post_cutoff_events"],"PACKAGE_EVENT_CONSERVATION")
    return rows,blocked

def run(root,work,pin):
    import market_month_storage as S
    base=L.storage_root(root)
    report=A.safe_file(work/"adjustment-increment-candidate.json",work)
    P.require(L.hash_file(report)==pin,"PACKAGE_REPORT_PIN")
    doc=P.load(report)
    factor=A.safe_file(base/"复权因子"/"all.parquet",base)
    P.require(L.hash_file(factor)==doc["factor_sha256"],"PACKAGE_FACTOR_PIN")
    with pq.ParquetFile(factor) as pf:
        P.require(0<pf.metadata.num_rows<=A.MAX_ROWS and
                  sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))<=A.MAX_BYTES,
                  "PACKAGE_FACTOR_BUDGET")
        raw=pf.read(columns=["symbol","d","hfq_factor"]).to_pylist()
    inv=B.inventory(raw)
    P.require(inv["distinct_keys"]==len(raw) and max(r["d"] for r in raw)==I.CUTOFF,
              "PACKAGE_FACTOR_INVENTORY")
    factors=defaultdict(dict)
    for r in raw:
        s=B.factor_symbol(r["symbol"]);factors[s][r["d"]]=r["hfq_factor"]
    symbols=sorted(s for s in factors if s.startswith(("SH","SZ")))
    results=validate_report(doc,symbols)
    P.require(len(factors)-len(symbols)==doc["bj_symbols_excluded"],"PACKAGE_EXCLUDED_SCOPE")
    rows=[];blocked=[];pinned={}
    for s,r in sorted(results.items()):
        if not r.get("post_cutoff_events"):continue
        p=A.safe_file(Path(r["file"]),base/"qmt_extra"/"adjustments")
        h=r["sha256"]
        P.require(doc["snapshot_hashes"].get(str(p))==h and L.hash_file(p)==h,
                  "PACKAGE_SNAPSHOT_PIN:"+s)
        pinned[p]=h
        asof=date.fromisoformat(p.name[:10]);events={}
        with pq.ParquetFile(p) as pf:
            P.require(pf.metadata.num_rows<=20000 and
                      sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))<=A.MAX_BYTES,
                      "PACKAGE_SNAPSHOT_BUDGET")
            for row in pf.read(columns=["asof","symbol","item","index","payload_json"]).to_pylist():
                d,e=E.parse_event(row,s)
                P.require(d not in events and e["snapshot_asof"]==str(asof),"PACKAGE_EVENT_IDENTITY")
                events[d]=e
        a,b=replay_symbol(s,factors[s],events,asof,r)
        rows.extend(a);blocked.extend(b)
    rows.sort(key=lambda r:(r["symbol"],r["d"]))
    P.require(len(rows)==doc["candidate_events"] and len({(r["symbol"],r["d"]) for r in rows})==len(rows)
              and len(rows)+len(blocked)==sum(r.get("post_cutoff_events",0) for r in results.values()),
              "PACKAGE_FINAL_COUNTS")
    for p,h in pinned.items():P.require(L.hash_file(p)==h,"PACKAGE_SNAPSHOT_CHANGED")
    P.require(L.hash_file(factor)==doc["factor_sha256"] and L.hash_file(report)==pin,"PACKAGE_INPUT_CHANGED")
    out=work/("adjustment-increment-package-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir(exist_ok=False)
    file=out/"increment-candidates.parquet"
    table=pa.Table.from_pylist(rows,schema=SCHEMA)
    pq.write_table(table,file,compression="zstd")
    recovered=pq.read_table(file)
    P.require(recovered.equals(table),"PACKAGE_PARQUET_ROUNDTRIP")
    quarantine=out/"quarantined-events.json"
    S._save(quarantine,{"format":"adjustment_quarantine_v1","records":blocked})
    manifest={"format":"backtest_adjustment_increment_package_v1","status":"PRIVATE_CANDIDATE_ONLY",
              "input_report_sha256":pin,"purchased_factor_sha256":doc["factor_sha256"],
              "cutoff":str(I.CUTOFF),"candidate_rows":len(rows),"quarantined_events":len(blocked),
              "replayed_event_symbols":len(pinned),"snapshot_sha256":{str(p):h for p,h in pinned.items()},
              "candidate_date_min":str(min(r["d"] for r in rows)) if rows else None,
              "candidate_date_max":str(max(r["d"] for r in rows)) if rows else None,
              "candidate_events_by_month":dict(Counter(str(r["d"])[:7] for r in rows)),
              "quarantine_counts":dict(Counter(r["status"] for r in blocked)),
              "source_inventory_counts":doc["counts"],"bj_symbols_excluded":doc["bj_symbols_excluded"],
              "files":{"increment-candidates.parquet":L.hash_file(file),"quarantined-events.json":L.hash_file(quarantine)},
              "event_coverage_certified":False,"historical_price_basis_certified":False,
              "historical_pit_certified":False,"formal_admission":False,
              "formal_market_files_written":False,"formal_factor_files_written":False,
              "provider_queries":0,"qmt_download_calls":0}
    S._save(out/"manifest.json",manifest)
    summary={k:v for k,v in manifest.items() if k!="snapshot_sha256"}
    summary.update(package=str(out),manifest_sha256=L.hash_file(out/"manifest.json"))
    print("ADJUSTMENT_INCREMENT_PACKAGE="+json.dumps(summary,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--candidate-sha256",required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink() and re.fullmatch(r"[0-9a-f]{64}",a.candidate_sha256),"PACKAGE_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.candidate_sha256)
if __name__=="__main__":main()
