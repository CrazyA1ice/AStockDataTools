#!/usr/bin/env python3
"""Build the October candidate from verified sources; keep exact unresolved legacy stockdays.
No official data writes. 240 legacy exceptions are never represented as 241.
Read the remaining seven BJ keys individually from cache only before building.
"""
from __future__ import annotations
import argparse,json,os
from collections import defaultdict,Counter
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
import local_layout as L
import market_month_storage as S
import paid241_repair_inventory_readonly as I
import qmt_backtest_bulk_private as Q
import qmt_backtest_calibrated_overlay as O
import qmt_1m_private_month_bridge as B
import paid241_bj_calibration as BJ
import paid241_nov_missing_cache_stage as N
import build_paid241_nov_private_candidate as V

MONTH="2026-10"
OLD="ca56f61861136577c18de7ad8ad2caa0c32d8f2bf171c08fe7d049bd980e3b48"
BRIDGE_SHA="ec6c8bb53f15ab885b122e0a15b43d39c41169ddfbf4cc4066561202c43753e0"
BJ_SHA="79ab127bcce0c2173cec17f4e2d6e67710a8c62a8507b3a044c58608acaf98b2"
FORMAT="paid241_oct_exact_exception_preserving_private_candidate_v1"
SZ={("2026-10-"+d,"SZ301139") for d in ("08","09","12","13")}
BJ_KEYS={("2026-10-08","BJ"+c) for c in ("920088","920445","920701","920957","920992")}|{
    ("2026-10-09","BJ"+c) for c in ("920021","920779")}
ALLOWED=SZ|BJ_KEYS

def plan(old,bridge,overlay):
    chosen=old&bridge
    late=(old-chosen)&overlay
    missing=old-chosen-late
    I.require(missing<=ALLOWED,"OCT_CANDIDATE_NEW_UNEXPECTED_GAP")
    return chosen,late,missing

def by_day(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[(L.market_ts_day(r["ts"]).isoformat(),L.normal_symbol(r["symbol"]))].append(r)
    return groups

def validate_group(rows,key,*,old=False):
    rows=sorted(rows,key=lambda r:r["ts"])
    I.require(I.stockday_counts_from_rows(((r["ts"],r["symbol"]) for r in rows),
                       MONTH,old=old)=={key},"OCT_CANDIDATE_EXACT_GRID")
    table=S._canonical(pa.Table.from_pylist(rows,schema=S.SCHEMA))
    if not old: V.validate_stock_ohlcva(table)
    return table

def run(root,workspace,stage,work,*,cache_recover=False,reader=None,emit=print):
    root,workspace,stage=map(Path,(root,workspace,stage));work=Q.check_work(work)
    dest=work/"repair_241_month"
    I.require(not dest.is_symlink(),"OCT_CANDIDATE_LINK")
    dest.mkdir(parents=True,exist_ok=True)
    final=dest/(MONTH+".parquet");rec=dest/(MONTH+".receipt.json")
    part=dest/(MONTH+".parquet.part")
    I.require(not any(p.is_symlink() for p in (final,rec,part)),"OCT_CANDIDATE_LINK")
    if final.exists() or rec.exists():
        doc=S._json(rec)
        I.require(doc["format"]==FORMAT and doc["old_sha256"]==OLD
                  and L.hash_file(final)==doc["sha256"],"OCT_CANDIDATE_PRIOR_DRIFT")
        return {**doc,"reused":True}
    old,old_sha=I.old_month(root,workspace,MONTH)
    I.require(old_sha==OLD and len(old)==89980,"OCT_CANDIDATE_OLD_SHA")
    bridge,identity=I.pinned_bridge_sources(root,stage)
    overlay,receipt_count=I.verified_overlay_sources(root,work)
    first,second,missing=plan(old,bridge,overlay)
    bj_cal,bj_sha=BJ.load(root,work)
    I.require(bj_sha==BJ_SHA,"OCT_CANDIDATE_BJ_CAL_CHANGED")
    if cache_recover and missing&BJ_KEYS:
        if reader is None:
            from xtquant import xtdata as reader
        for day,symbol in sorted(missing&BJ_KEYS):
            try:
                result=N.cache_one(root,work,day,[Q.normal_stock(symbol)],reader=reader,
                     calibration=(bj_cal,bj_sha),historical_gap_repair=True,emit=emit)
                if result[0]["status"]=="PRIVATE_241_RECOVERED_AND_CALIBRATED":
                    # Only this exact freshly saved and checked stockday is added.
                    overlay.add((day,symbol))
            except Exception as e:
                emit("OCT_FINAL_CACHE_REVIEW="+json.dumps({"day":day,"symbol":symbol,
                     "reason":str(e)[:180]}))
        first,second,missing=plan(old,bridge,overlay)
    sh_cal,sh_sha=O.load_cal(root,work)
    # Select one source per day; no second production database.
    indexed=V._index_overlay(work,second)
    pinned=stage/B.TARGET/(MONTH+".parquet")
    sealed=B._json(pinned.with_suffix(".receipt.json"))
    I.require(sealed["identity_sha256"]==identity and sealed["sha256"]==BRIDGE_SHA
              and L.hash_file(pinned)==BRIDGE_SHA,"OCT_CANDIDATE_BRIDGE_SHA")
    first_groups=V._bridge_indices(sealed,first)
    preserved=defaultdict(list)
    if missing:
        with pq.ParquetFile(S.target_path(root,MONTH)) as pf:
            symbols={s for _,s in missing}
            for batch in pf.iter_batches(batch_size=65536):
                for r in batch.to_pylist():
                    symbol=L.normal_symbol(r["symbol"])
                    if symbol in symbols:
                        k=(L.market_ts_day(r["ts"]).isoformat(),symbol)
                        if k in missing: preserved[k].append(r)
        I.require(set(preserved)==missing,"OCT_CANDIDATE_LEGACY_KEYS")
    by_symbol=defaultdict(list)
    for d,s in old: by_symbol[s].append(d)
    part.unlink(missing_ok=True)
    seen=set();count=Counter()
    with pq.ParquetFile(pinned) as bridge_reader,pq.ParquetWriter(part,S.SCHEMA,compression="zstd") as writer:
        for index,symbol in enumerate(sorted(by_symbol),1):
            tables=[]
            bridge_rows={}
            for i,g in first_groups.get(symbol,[]):
                table=bridge_reader.read_row_group(i)
                I.require(table.num_rows==g["rows"] and B._arrow_digest(table)==g["arrow_sha256"],
                          "OCT_CANDIDATE_BRIDGE_GROUP_SHA")
                for k,rows in by_day(table.to_pylist()).items():
                    I.require(k[1]==symbol and k not in bridge_rows,
                              "OCT_CANDIDATE_BRIDGE_DUPLICATE")
                    bridge_rows[k]=rows
            # Read each overlay shard once per security (rather than once per day).
            overlay_cache={}
            for day in sorted(by_symbol[symbol]):
                key=(day,symbol)
                if key in first:
                    t=validate_group(bridge_rows[key],key)
                    count["bridge"]+=1
                elif key in missing:
                    t=validate_group(preserved[key],key,old=True)
                    count["legacy_240"]+=1
                else:
                    path,r=indexed[key]
                    data=path.with_name(path.name.replace(".receipt.json",".parquet"))
                    if data not in overlay_cache:
                        cal,cal_sha=(bj_cal,bj_sha) if symbol.startswith("BJ") else (sh_cal,sh_sha)
                        gate=cal["categories"]["BJ" if symbol.startswith("BJ") else B.P.category(Q.normal_stock(symbol))]["gate"]
                        I.require(r["calibration_sha256"]==cal_sha and
                                  r["volume_factor"]==gate["volume"]["factor"] and
                                  r["amount_factor"]==gate["amount"]["factor"] and
                                  r["stock"]==Q.normal_stock(symbol) and
                                  r["native_0930_preserved"] is True and r["market_files_written"] is False and
                                  L.hash_file(data)==r["sha256"],"OCT_CANDIDATE_OVERLAY_SHA_OR_UNIT")
                        source=pq.read_table(data)
                        I.require(source.schema==S.SCHEMA and source.num_rows==r["rows"]
                                  and source.num_rows<=241*62,"OCT_CANDIDATE_OVERLAY_SCHEMA")
                        overlay_cache[data]=by_day(source.to_pylist())
                    t=validate_group(overlay_cache[data][key],key)
                    count["overlay"]+=1
                I.require(key not in seen,"OCT_CANDIDATE_DUPLICATE_KEY")
                seen.add(key);tables.append(t)
            table=pa.concat_tables(tables)
            writer.write_table(table,row_group_size=table.num_rows)
            if index%500==0: emit("OCT_CANDIDATE_BUILD_PROGRESS="+str(len(seen)))
    rows=89980*241-len(missing)
    I.require(seen==old and count["legacy_240"]==len(missing),"OCT_CANDIDATE_CONSERVATION")
    digest=S._verify_writer(part,rows)
    I.require(L.hash_file(S.target_path(root,MONTH))==OLD,"OCT_CANDIDATE_OLD_DRIFT")
    doc={"format":FORMAT,"status":"OCT_PRIVATE_CANDIDATE_SEALED",
         "month":MONTH,"old_sha256":OLD,"sha256":digest,"rows":rows,
         "stockdays":89980,"native_241_stockdays":89980-len(missing),
         "legacy_240_exceptions":[list(k) for k in sorted(missing)],
         "source_counts":dict(count),"bj_calibration_sha256":bj_sha,
         "formal_parquet_written":False,"market_task_changed":False,
         "all_stockdays_241":not missing}
    os.rename(part,final)
    Q._write_once(rec,Q.canonical(doc))
    return doc

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","stage","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--cache-recover",action="store_true")
    a=p.parse_args()
    try:
        print("OCT_CANDIDATE_RESULT="+json.dumps(run(a.root,a.workspace,a.stage,a.bulk_work,
                cache_recover=a.cache_recover),sort_keys=True),flush=True)
        return 0
    except Exception as e:
        print("OCT_CANDIDATE_STOP="+json.dumps({"reason":str(e),"formal_parquet_written":False}),flush=True)
        return 3
if __name__=="__main__":
    raise SystemExit(main())
