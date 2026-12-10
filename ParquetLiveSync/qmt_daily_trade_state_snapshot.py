#!/usr/bin/env python3
"""Collect QMT current contract limits and dated tick evidence, separately from OHLCVA.
A matching tick supports, but does not certify, the effective date of contract metadata.
Never interpret IsTrading=False after close as a suspension.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date, datetime
import json
import math
from pathlib import Path
import re
import time
import uuid
import pyarrow as pa
import pyarrow.parquet as pq
import local_layout as L
import market_month_storage as S
import backtest_exact_gap_source_pilot as P
import qmt_trade_state_capability as C
import qmt_backtest_bulk_private as Q
from backtest_st_history_publish import safe

SAMPLE=C.BASE+("000010.SZ","000056.SZ","600180.SH","002789.SZ","600053.SH")
SCHEMA=pa.schema([("symbol",pa.string()),("observed_at",pa.string()),("observed_day",pa.date32()),
    ("name",pa.string()),("st_name_hint",pa.bool_()),("open_date",pa.date32()),("expire_date",pa.date32()),
    ("qmt_preclose",pa.float64()),("qmt_up_stop",pa.float64()),("qmt_down_stop",pa.float64()),
    ("qmt_price_tick",pa.float64()),("instrument_status_raw",pa.int64()),("is_trading_raw",pa.bool_()),
    ("tick_day",pa.date32()),("tick_last_close",pa.float64()),("tick_stock_status_raw",pa.int64()),
    ("tick_open_int_raw",pa.int64()),("detail_status",pa.string()),("session_evidence",pa.string()),
    ("ordered_limit_pair",pa.bool_()),("actual_limit_certified",pa.bool_()),("authorize_execution",pa.bool_())])

def int_field(v):
    v=C.scalar(v)
    return v if type(v) is int and -(2**63)<=v<2**63 else None

def as_date(v,observed):
    v=str(v)
    if not re.fullmatch(r"[0-9]{8}",v):return None
    try:d=datetime.strptime(v,"%Y%m%d").date()
    except ValueError:return None
    return d if date(1990,1,1)<=d<=observed else None

def tick_date(tick):
    stamp=int_field(tick.get("time"))
    if stamp is not None and 946684800000<=stamp<=4102444800000:
        return L.market_ts_day(stamp)
    tag=C.scalar(tick.get("timetag"))
    if isinstance(tag,str) and re.fullmatch(r"[0-9]{8} [0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?",tag):
        try:return datetime.strptime(tag[:17],"%Y%m%d %H:%M:%S").date()
        except ValueError:pass
    return None

def same_price(a,b):
    return a is not None and b is not None and abs(a-b)<=4*max(math.ulp(a),math.ulp(b))

def normalize(code,detail,tick,observed):
    rec=C.detail_record(code,detail);valid=rec["status"]=="DETAIL_RETURNED"
    f=rec.get("fields",{}) if valid else {}
    tick=tick if isinstance(tick,dict) else {}
    day=observed.date();td=tick_date(tick);pre=C.price(f.get("PreClose"));last=C.price(tick.get("lastClose"))
    op=as_date(f.get("OpenDate"),day);ex=as_date(f.get("ExpireDate"),day)
    if op is None or (ex is not None and ex<op):ex=None
    evidence=("DETAIL_IDENTITY_UNKNOWN" if not valid else
              "TICK_DATE_ABSENT" if td is None else
              "TICK_DATE_MISMATCH" if td!=day else
              "REFERENCE_UNKNOWN_OR_MISMATCH" if not same_price(pre,last) else
              "SAME_DATE_TICK_REFERENCE_MATCH")
    return {"symbol":code[7:]+code[:6],"observed_at":observed.isoformat(),"observed_day":day,
            "name":f.get("InstrumentName") if isinstance(f.get("InstrumentName"),str) else None,
            "st_name_hint":rec.get("st_name_hint") if valid else None,"open_date":op,"expire_date":ex,
            "qmt_preclose":pre,"qmt_up_stop":C.price(f.get("UpStopPrice")),"qmt_down_stop":C.price(f.get("DownStopPrice")),
            "qmt_price_tick":C.price(f.get("PriceTick")),"instrument_status_raw":int_field(f.get("InstrumentStatus")),
            "is_trading_raw":f.get("IsTrading") if type(f.get("IsTrading")) is bool else None,
            "tick_day":td,"tick_last_close":last,"tick_stock_status_raw":int_field(tick.get("stockStatus")),
            "tick_open_int_raw":int_field(tick.get("openInt")),"detail_status":rec["status"],
            "session_evidence":evidence,"ordered_limit_pair":valid and rec.get("finite_ordered_limit_pair",False),
            "actual_limit_certified":False,"authorize_execution":False}

def universe(xt):
    names=set(xt.get_sector_list() or [])
    codes=set();coverage={}
    for sector in ("沪深A股","北交所","北证A股"):
        if sector not in names and sector!="沪深A股":continue
        members=xt.get_stock_list_in_sector(sector) or []
        found={c for c in members if isinstance(c,str) and C.CODE.fullmatch(c)
               and (sector=="沪深A股" or c.endswith(".BJ"))}
        coverage[sector]=len(found);codes.update(found)
    P.require(any(c.endswith(".SH") for c in codes) and any(c.endswith(".SZ") for c in codes)
              and len(codes)<=10000,"DAILY_STATE_UNIVERSE")
    return sorted(codes),coverage

def collect(xt,codes,observed):
    rows=[];errors=[]
    for i in range(0,len(codes),100):
        chunk=codes[i:i+100]
        try:
            ticks=xt.get_full_tick(chunk)
            P.require(isinstance(ticks,dict),"DAILY_STATE_TICK_RESPONSE")
        except Exception as exc:
            ticks={};errors.append({"api":"get_full_tick","batch":i//100,"error":type(exc).__name__+": "+str(exc)[:150]})
        for code in chunk:
            try:detail=xt.get_instrument_detail(code)
            except Exception as exc:
                detail=None;errors.append({"api":"get_instrument_detail","code":code,"error":type(exc).__name__+": "+str(exc)[:150]})
            rows.append(normalize(code,detail,ticks.get(code),observed))
    return rows,errors

def run(root,work,xt,apply):
    now=datetime.now(L.UTC8);day=now.date();clock=time.monotonic()
    calendar=Q.read_calendar_before_download(xt,day,day)
    if day not in calendar:
        print("QMT_DAILY_STATE="+json.dumps({"status":"NON_TRADING_DAY_SKIP","observed_day":str(day)}),flush=True);return
    if apply:
        P.require(now.hour>=15 and (now.hour>15 or now.minute>=30),"DAILY_STATE_PRE_CLOSE")
        codes,sectors=universe(xt)
    else:codes=list(SAMPLE);sectors={}
    rows,errors=collect(xt,codes,now)
    P.require(datetime.now(L.UTC8).date()==day,"DAILY_STATE_OBSERVATION_CROSSED_DATE")
    evidence=Counter(r["session_evidence"] for r in rows)
    report={"format":"qmt_daily_trade_state_snapshot_v1","observed_at":now.isoformat(),
            "scope":"QMT_DISCOVERED_CURRENT_EQUITIES" if apply else "TWELVE_SYMBOL_SAMPLE",
            "universe_sectors":sectors,"rows":len(rows),"detail_returned":sum(r["detail_status"]=="DETAIL_RETURNED" for r in rows),
            "ordered_limit_pairs":sum(r["ordered_limit_pair"] for r in rows),
            "st_name_hints":sum(r["st_name_hint"] is True for r in rows),"session_evidence_counts":dict(evidence),
            "errors":errors,"error_count":len(errors),"elapsed_seconds":round(time.monotonic()-clock,3),
            "historical_pit_certified":False,"actual_limit_certified":False,"authorize_execution":False,
            "qmt_download_calls":0,"subscriptions_requested":0,"ohlcva_written":False,"formal_market_files_written":False}
    if apply:
        parent=safe(L.storage_root(root)/"交易状态"/"qmt-daily")
        parent.mkdir(exist_ok=True);date_dir=safe(parent/str(day));date_dir.mkdir(exist_ok=True)
        scratch=safe(date_dir/(".building-"+uuid.uuid4().hex));scratch.mkdir()
        dest=safe(date_dir/("observed-"+now.strftime("%H%M%S-%f")))
        table=pa.Table.from_pylist(rows,schema=SCHEMA);data=scratch/"snapshot.parquet"
        pq.write_table(table,data,compression="zstd")
        with pq.ParquetFile(data) as pf:P.require(pf.read().equals(table),"DAILY_STATE_ROUNDTRIP")
        report["parquet_sha256"]=L.hash_file(data);report["status"]="OBSERVATIONS_PUBLISHED"
        S._save(scratch/"manifest.json",report);scratch.rename(dest)
        report["path"]=str(dest);report["manifest_sha256"]=L.hash_file(dest/"manifest.json")
    else:
        report["status"]="SAMPLE_ONLY";report["sample_rows"]=rows
        path=safe(work/("qmt-daily-state-sample-"+now.strftime("%Y%m%d-%H%M%S-%f")+".json"))
        S._save(path,json.loads(json.dumps(report,default=str)))
        report["path"]=str(path);report["report_sha256"]=L.hash_file(path)
    print("QMT_DAILY_STATE="+json.dumps(report,default=str,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--apply",action="store_true");a=p.parse_args()
    P.require(a.work.is_dir() and a.work.name=="backtest_targeted_repair","DAILY_STATE_WORK")
    from xtquant import xtdata
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,xtdata,a.apply)
if __name__=="__main__":main()
