#!/usr/bin/env python3
"""Collect QMT current contract limits and dated tick evidence, separately from OHLCVA.
A matching tick supports, but does not certify, the effective date of contract metadata.
Never interpret IsTrading=False after close as a suspension.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date, datetime, timedelta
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
# Standalone production module: no dependency on private backtest pilot scripts.
CODE=re.compile(r"[0-9]{6}\.(SH|SZ|BJ)")
FIELDS=("ExchangeID","InstrumentID","InstrumentName","OpenDate","ExpireDate","PreClose",
        "UpStopPrice","DownStopPrice","PriceTick","InstrumentStatus","IsTrading")
BASE=("600519.SH","600036.SH","000001.SZ","000858.SZ","300750.SZ","688001.SH","920002.BJ")

def require(ok,reason):
    if not ok:raise ValueError(reason)

def safe(path):
    p=Path(path)
    require(not any(x.is_symlink() for x in (p,*p.parents)),"DAILY_STATE_LINKED_PATH")
    return p

def scalar(v):
    if hasattr(v,"item"):
        try:v=v.item()
        except (ValueError,TypeError):return None
    if type(v) in (str,bool,int) or v is None:return v
    if type(v) is float:return v if math.isfinite(v) else None
    return None

def price(v):
    v=scalar(v)
    return float(v) if type(v) in (int,float) and 0<v<1e7 else None

def detail_record(code,raw):
    if not isinstance(raw,dict) or not raw:return {"code":code,"status":"DETAIL_ABSENT"}
    fields={k:scalar(raw.get(k)) for k in FIELDS}
    name=fields["InstrumentName"]
    name_hint=(bool(re.match(r"^(?:S\*ST|SST|\*ST|ST)",name.strip(),re.I))
               if isinstance(name,str) and name.strip() else None)
    pre,up,down=(price(fields[k]) for k in ("PreClose","UpStopPrice","DownStopPrice"))
    valid=pre is not None and up is not None and down is not None and down<pre<up
    identity=(str(fields["InstrumentID"])==code[:6] and fields["ExchangeID"]==code[7:])
    return {"code":code,"status":"DETAIL_RETURNED" if identity else "DETAIL_IDENTITY_UNVERIFIED",
            "fields":fields,"st_name_hint":name_hint,"finite_ordered_limit_pair":valid,
            "source_session_certified":False,"authorize_execution":False}


def trading_days(xt,day):
    start=day-timedelta(days=14)
    raw=xt.get_trading_dates("SH",start_time=start.strftime("%Y%m%d"),end_time=day.strftime("%Y%m%d"),count=-1)
    require(raw is not None and not isinstance(raw,(str,bytes,dict)),"DAILY_STATE_CALENDAR_TYPE")
    days=set()
    for value in raw:
        v=scalar(value);sv=str(v)
        if re.fullmatch(r"[0-9]{8}",sv):
            d=datetime.strptime(sv,"%Y%m%d").date()
        elif (type(v) is int or isinstance(v,str)) and re.fullmatch(r"[0-9]{13}",sv) and 946684800000<=int(sv)<=4102444800000:
            d=L.market_ts_day(int(sv))
        else:raise ValueError("DAILY_STATE_CALENDAR_VALUE")
        require(start<=d<=day and d.weekday()<5,"DAILY_STATE_CALENDAR_SCOPE")
        days.add(d)
    require(bool(days),"DAILY_STATE_CALENDAR_EMPTY")
    return days

SAMPLE=BASE+("000010.SZ","000056.SZ","600180.SH","002789.SZ","600053.SH")
SCHEMA=pa.schema([("symbol",pa.string()),("observed_at",pa.string()),("observed_day",pa.date32()),
    ("name",pa.string()),("st_name_hint",pa.bool_()),("open_date",pa.date32()),("expire_date",pa.date32()),
    ("qmt_preclose",pa.float64()),("qmt_up_stop",pa.float64()),("qmt_down_stop",pa.float64()),
    ("qmt_price_tick",pa.float64()),("instrument_status_raw",pa.int64()),("is_trading_raw",pa.bool_()),
    ("tick_day",pa.date32()),("tick_last_close",pa.float64()),("tick_stock_status_raw",pa.int64()),
    ("tick_open_int_raw",pa.int64()),("detail_status",pa.string()),("session_evidence",pa.string()),
    ("ordered_limit_pair",pa.bool_()),("actual_limit_certified",pa.bool_()),("authorize_execution",pa.bool_())])

def int_field(v):
    v=scalar(v)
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
    tag=scalar(tick.get("timetag"))
    if isinstance(tag,str) and re.fullmatch(r"[0-9]{8} [0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?",tag):
        try:return datetime.strptime(tag[:17],"%Y%m%d %H:%M:%S").date()
        except ValueError:pass
    return None

def same_price(a,b):
    return a is not None and b is not None and abs(a-b)<=4*max(math.ulp(a),math.ulp(b))

def normalize(code,detail,tick,observed):
    rec=detail_record(code,detail);valid=rec["status"]=="DETAIL_RETURNED"
    f=rec.get("fields",{}) if valid else {}
    tick=tick if isinstance(tick,dict) else {}
    day=observed.date();td=tick_date(tick);pre=price(f.get("PreClose"));last=price(tick.get("lastClose"))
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
            "qmt_preclose":pre,"qmt_up_stop":price(f.get("UpStopPrice")),"qmt_down_stop":price(f.get("DownStopPrice")),
            "qmt_price_tick":price(f.get("PriceTick")),"instrument_status_raw":int_field(f.get("InstrumentStatus")),
            "is_trading_raw":f.get("IsTrading") if type(f.get("IsTrading")) is bool else None,
            "tick_day":td,"tick_last_close":last,"tick_stock_status_raw":int_field(tick.get("stockStatus")),
            "tick_open_int_raw":int_field(tick.get("openInt")),"detail_status":rec["status"],
            "session_evidence":evidence,"ordered_limit_pair":valid and rec.get("finite_ordered_limit_pair",False),
            "actual_limit_certified":False,"authorize_execution":False}

def universe(xt):
    names=set(xt.get_sector_list() or [])
    codes=set();coverage={}
    for sector in ("沪深A股","沪深京A股","北交所","北证A股","北交所A股","京市A股"):
        if sector not in names and sector!="沪深A股":continue
        members=xt.get_stock_list_in_sector(sector) or []
        found={c for c in members if isinstance(c,str) and CODE.fullmatch(c)
               and (sector in ("沪深A股","沪深京A股") or c.endswith(".BJ"))}
        coverage[sector]=len(found);codes.update(found)
    require(any(c.endswith(".SH") for c in codes) and any(c.endswith(".SZ") for c in codes)
              and len(codes)<=10000,"DAILY_STATE_UNIVERSE")
    return sorted(codes),coverage

def collect(xt,codes,observed,*,progress=print):
    rows=[];errors=[];clock=time.monotonic()
    def emit(tag,**data):
        progress(tag+"="+json.dumps(data,sort_keys=True))
    emit("QMT_DAILY_STATE_COLLECT_START",expected=len(codes),batch_size=100,
         observed_day=str(observed.date()))
    for i in range(0,len(codes),100):
        chunk=codes[i:i+100]
        chunk_clock=time.monotonic()
        emit("QMT_DAILY_STATE_BATCH_START",batch=i//100+1,completed=len(rows),
             expected=len(codes),elapsed_seconds=round(chunk_clock-clock,3))
        try:
            ticks=xt.get_full_tick(chunk)
            require(isinstance(ticks,dict),"DAILY_STATE_TICK_RESPONSE")
        except Exception as exc:
            ticks={};errors.append({"api":"get_full_tick","batch":i//100,"error":type(exc).__name__+": "+str(exc)[:150]})
        tick_seconds=round(time.monotonic()-chunk_clock,3)
        detail_clock=time.monotonic()
        for code in chunk:
            try:detail=xt.get_instrument_detail(code)
            except Exception as exc:
                detail=None;errors.append({"api":"get_instrument_detail","code":code,"error":type(exc).__name__+": "+str(exc)[:150]})
            rows.append(normalize(code,detail,ticks.get(code),observed))
        emit("QMT_DAILY_STATE_BATCH_DONE",batch=i//100+1,completed=len(rows),
             expected=len(codes),errors=len(errors),tick_seconds=tick_seconds,
             detail_seconds=round(time.monotonic()-detail_clock,3),
             elapsed_seconds=round(time.monotonic()-clock,3))
    return rows,errors

def run(root,work,xt,apply):
    now=datetime.now(L.UTC8);day=now.date();clock=time.monotonic()
    print("QMT_DAILY_STATE_PHASE=CALENDAR_START observed_at="+now.isoformat(),flush=True)
    calendar=trading_days(xt,day)
    print("QMT_DAILY_STATE_PHASE=CALENDAR_DONE elapsed_seconds="+str(round(time.monotonic()-clock,3)),flush=True)
    if day not in calendar:
        print("QMT_DAILY_STATE="+json.dumps({"format":"qmt_daily_trade_state_snapshot_v1","status":"NON_TRADING_DAY_SKIP","observed_day":str(day),"calendar_recent_sessions":len(calendar),"qmt_download_calls":0,"formal_market_files_written":False}),flush=True);return
    if apply:
        require(now.hour>=15 and (now.hour>15 or now.minute>=30),"DAILY_STATE_PRE_CLOSE")
        print("QMT_DAILY_STATE_PHASE=UNIVERSE_START",flush=True)
        codes,sectors=universe(xt)
        print("QMT_DAILY_STATE_PHASE=UNIVERSE_DONE count="+str(len(codes))+
              " elapsed_seconds="+str(round(time.monotonic()-clock,3)),flush=True)
    else:codes=list(SAMPLE);sectors={}
    rows,errors=collect(xt,codes,now,progress=lambda line:print(line,flush=True))
    require(datetime.now(L.UTC8).date()==day,"DAILY_STATE_OBSERVATION_CROSSED_DATE")
    evidence=Counter(r["session_evidence"] for r in rows)
    report={"format":"qmt_daily_trade_state_snapshot_v1","observed_at":now.isoformat(),
            "observed_day":str(day),"scope":"QMT_DISCOVERED_CURRENT_EQUITIES" if apply else "TWELVE_SYMBOL_SAMPLE",
            "universe_sectors":sectors,"exchange_counts":dict(Counter(r["symbol"][:2] for r in rows)),
            "same_date_ordered_pairs":sum(r["session_evidence"]=="SAME_DATE_TICK_REFERENCE_MATCH" and r["ordered_limit_pair"] for r in rows),"rows":len(rows),"detail_returned":sum(r["detail_status"]=="DETAIL_RETURNED" for r in rows),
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
        with pq.ParquetFile(data) as pf:require(pf.read().equals(table),"DAILY_STATE_ROUNDTRIP")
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
    require(a.work.is_dir() and a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work","DAILY_STATE_WORK")
    safe(a.work)
    from xtquant import xtdata
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,xtdata,a.apply)
if __name__=="__main__":main()
