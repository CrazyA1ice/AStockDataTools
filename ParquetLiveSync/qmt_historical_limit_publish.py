#!/usr/bin/env python3
"""Exact-date join of historical provider states and native QMT references.
Publish nominal ordinary-session limit candidates, never actual exchange limits.
No historical OHLC scan, download, or provider price substitution.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import uuid
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import backtest_exact_gap_source_pilot as P
import backtest_st_history_publish as ST
import qmt_historical_reference_backfill as R
import backtest_historical_limit_candidates as A
import local_layout as L
import market_month_storage as S

SCHEMA=pa.schema(list(ST.SCHEMA)+[("qmt_reference_present",pa.bool_()),
    ("qmt_preclose",pa.float64()),("qmt_suspend_flag",pa.int8()),
    ("ordinary_rate",pa.float64()),("ordinary_limit_up",pa.float64()),
    ("ordinary_limit_down",pa.float64()),("rule_id",pa.string()),("limit_status",pa.string())])

def tick_price(v):
    # Correct only binary representation noise, not substantive sub-cent prices.
    if type(v) not in (float,int) or not math.isfinite(v) or not 0<v<1e7:return None
    normalized=round(v*100)/100
    return normalized if abs(v-normalized)<=4*math.ulp(float(v)) else None

def derive(row):
    out={k:row[k] for k in ST.SCHEMA.names}
    out.update(qmt_reference_present=row.get("qmt_reference_present") is True,
               qmt_preclose=row.get("preclose"),qmt_suspend_flag=row.get("suspend_flag"),
               ordinary_rate=None,ordinary_limit_up=None,ordinary_limit_down=None,rule_id=None)
    if row["control_conflict"]:status="STATE_CONTROL_CONFLICT"
    elif row["trade_status"]==0:status="PROVIDER_SUSPENDED_NO_CANDIDATE"
    elif row["trade_status"]!=1 or row["is_st"] is None:status="STATE_UNKNOWN"
    elif row.get("suspend_flag")==1:status="QMT_STATE_CONFLICT"
    elif not out["qmt_reference_present"]:status="QMT_REFERENCE_ABSENT"
    elif (pre:=tick_price(out["qmt_preclose"])) is None:status="QMT_PRECLOSE_UNKNOWN_OR_OFF_TICK"
    elif (rule:=A.ordinary_rule(row["symbol"],row["d"],row["is_st"])) is None:status="RULE_UNKNOWN"
    else:
        rate,rid=rule
        prices=A.nominal_prices(pre,rate)
        if prices is None:status="QMT_PRECLOSE_UNKNOWN_OR_OFF_TICK"
        else:
            out.update(ordinary_rate=rate/100,ordinary_limit_up=prices[0],ordinary_limit_down=prices[1],rule_id=rid)
            status="ORDINARY_SESSION_HYPOTHESIS_ONLY"
    out["limit_status"]=status
    return out

def join_year(state,reference):
    P.require(state.schema==ST.SCHEMA and reference.schema==R.SCHEMA,"LIMIT_JOIN_SCHEMA")
    P.require(state.group_by(["symbol","d"]).aggregate([("symbol","count")]).num_rows==state.num_rows,
              "LIMIT_STATE_DUPLICATE")
    P.require(reference.group_by(["symbol","d"]).aggregate([("symbol","count")]).num_rows==reference.num_rows,
              "LIMIT_REFERENCE_DUPLICATE")
    right=reference.append_column("qmt_reference_present",pa.array([True]*reference.num_rows,type=pa.bool_()))
    joined=state.join(right,keys=["symbol","d"],join_type="left outer")
    P.require(joined.num_rows==state.num_rows,"LIMIT_JOIN_ROW_CONSERVATION")
    return joined.sort_by([("symbol","ascending"),("d","ascending")])

def read_pinned(path,schema,pin,rows):
    ST.safe(path)
    P.require(L.hash_file(path)==pin,"LIMIT_INPUT_PIN:"+path.name)
    with pq.ParquetFile(path) as pf:
        P.require(pf.schema_arrow==schema and pf.metadata.num_rows==rows,"LIMIT_INPUT_SCHEMA")
        table=pf.read()
    P.require(L.hash_file(path)==pin,"LIMIT_INPUT_CHANGED")
    return table

def run(root,state_pin,ref_pin):
    base=L.storage_root(root);parent=ST.safe(base/"交易状态")
    state_dir=ST.safe(parent/"history-2011-20261209-v1")
    ref_dir=ST.safe(parent/"qmt-reference-2011-20261209-v1")
    sp=ST.safe(state_dir/"manifest.json");rp=ST.safe(ref_dir/"manifest.json")
    P.require(L.hash_file(sp)==state_pin and L.hash_file(rp)==ref_pin,"LIMIT_MANIFEST_PIN")
    state=P.load(sp);refs=P.load(rp)
    P.require(state["format"]=="astock_historical_provider_state_v1" and state["prices_written"] is False
              and state["rows"]==13632328 and refs["format"]=="qmt_historical_reference_v1"
              and refs["scope"]["source_state_manifest_sha256"]==state_pin
              and refs["rows"]==13219041 and len(refs["files"])==261,"LIMIT_MANIFEST_SCOPE")
    dest=ST.safe(parent/"historical-limits-2011-20261209-v1")
    P.require(not dest.exists(),"LIMIT_VERSION_EXISTS")
    scratch=ST.safe(parent/(".building-limits-"+uuid.uuid4().hex));scratch.mkdir()
    # Keep compact Arrow reference tables, split by year once, not Python objects.
    ref_year=defaultdict(list);reference_rows=0
    for name,item in sorted(refs["files"].items()):
        P.require(re.fullmatch(r"batch-[0-9]{4}",name),"LIMIT_SHARD_NAME")
        folder=ST.safe(ref_dir/name)
        P.require(L.hash_file(ST.safe(folder/"manifest.json"))==item["manifest_sha256"],"LIMIT_SHARD_MANIFEST")
        t=read_pinned(folder/"reference.parquet",R.SCHEMA,item["parquet_sha256"],item["rows"])
        reference_rows+=t.num_rows
        years=pc.year(t["d"])
        for y in pc.unique(years).to_pylist():
            P.require(type(y) is int and 2011<=y<=2026,"LIMIT_REFERENCE_YEAR")
            ref_year[y].append(t.filter(pc.equal(years,y)))
    P.require(reference_rows==refs["rows"],"LIMIT_REFERENCE_TOTAL")
    files={};totals=Counter();by_year={};rules=Counter()
    for y in range(2011,2027):
        name=str(y)+".parquet";item=state["files"][name]
        s=read_pinned(state_dir/name,ST.SCHEMA,item["sha256"],item["rows"])
        P.require(pc.all(pc.equal(pc.year(s["d"]),y)).as_py() is True,"LIMIT_STATE_YEAR")
        chunks=ref_year.pop(y,[])
        r=pa.concat_tables(chunks) if chunks else pa.Table.from_pylist([],schema=R.SCHEMA)
        j=join_year(s,r)
        matched=pc.sum(pc.cast(pc.fill_null(j["qmt_reference_present"],False),pa.int64())).as_py() or 0
        c=Counter(rows=j.num_rows,exact_reference_matches=matched,
                  state_only=j.num_rows-matched,qmt_only=r.num_rows-matched)
        path=scratch/name
        with pq.ParquetWriter(path,SCHEMA,compression="zstd",use_dictionary=["symbol","rule_id","limit_status"]) as writer:
            for batch in j.to_batches(max_chunksize=32768):
                rows=[derive(row) for row in batch.to_pylist()]
                c.update(row["limit_status"] for row in rows)
                rules.update(row["rule_id"] for row in rows if row["rule_id"] is not None)
                writer.write_table(pa.Table.from_pylist(rows,schema=SCHEMA))
        with pq.ParquetFile(path) as pf:
            P.require(pf.schema_arrow==SCHEMA and pf.metadata.num_rows==j.num_rows,"LIMIT_OUTPUT_SCHEMA")
        files[name]={"sha256":L.hash_file(path),"rows":j.num_rows}
        by_year[str(y)]=dict(c);totals.update(c)
        print("QMT_LIMIT_YEAR="+json.dumps({"year":y,**dict(c)},sort_keys=True),flush=True)
        del s,r,j,chunks
    P.require(totals["rows"]==state["rows"] and totals["exact_reference_matches"]+totals["qmt_only"]==refs["rows"]
              and totals["exact_reference_matches"]+totals["state_only"]==state["rows"],"LIMIT_TOTAL_CONSERVATION")
    P.require(L.hash_file(sp)==state_pin and L.hash_file(rp)==ref_pin,"LIMIT_MANIFEST_CHANGED")
    report={"format":"astock_qmt_historical_limit_candidates_v1","status":"PUBLISHED_NOMINAL_ONLY",
            "source_state_manifest_sha256":state_pin,"source_qmt_reference_manifest_sha256":ref_pin,
            "counts":dict(totals),"counts_by_year":by_year,"rule_counts":dict(rules),"files":files,
            "price_source":"QMT_ONLY","state_source":"HISTORICAL_PROVIDER_STATE",
            "special_session_status":"NOT_VERIFIED","actual_limit_certified":False,
            "historical_pit_certified":False,"authorize_execution":False,
            "unknown_key_policy":"UNKNOWN_NO_FORWARD_FILL","formal_market_files_written":False,
            "qmt_download_calls":0,"provider_queries":0}
    S._save(scratch/"manifest.json",report);scratch.rename(dest)
    print("QMT_HISTORICAL_LIMIT_PUBLISHED="+json.dumps({**report,"path":str(dest),
          "manifest_sha256":L.hash_file(dest/"manifest.json")},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--state-sha256",required=True)
    p.add_argument("--reference-sha256",required=True);a=p.parse_args()
    P.require(all(re.fullmatch(r"[0-9a-f]{64}",x) for x in (a.state_sha256,a.reference_sha256)),"LIMIT_ARGS")
    import live_sync as LIVE
    with LIVE.exclusive_writer():run(a.root,a.state_sha256,a.reference_sha256)
if __name__=="__main__":main()
