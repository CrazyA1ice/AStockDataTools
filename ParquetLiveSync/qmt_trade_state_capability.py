#!/usr/bin/env python3
"""Read current QMT instrument details and cached historical reference fields.

No historical download, subscription, trading or production data writes.
Observation date is not a certification of the instrument metadata trading date.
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
import local_layout as L
import market_month_storage as S
import backtest_exact_gap_source_pilot as P

BASE=("600519.SH","600036.SH","000001.SZ","000858.SZ","300750.SZ","688001.SH","920002.BJ")
FIELDS=("ExchangeID","InstrumentID","InstrumentName","OpenDate","ExpireDate","PreClose",
        "UpStopPrice","DownStopPrice","PriceTick","InstrumentStatus","IsTrading")
CODE=re.compile(r"[0-9]{6}\.(SH|SZ|BJ)")
WINDOWS=(("20150101","20150131"),("20250101","20250131"),("20261201","20261209"))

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

def history_record(code,frame,start,end):
    if frame is None:return {"code":code,"start":start,"end":end,"rows":0,"fields":[]}
    cols=list(frame.columns);rows=frame.to_dict(orient="records");counts=Counter();seen=set();samples=[]
    for row in rows:
        stamp=scalar(row.get("time"))
        try:
            d=L.market_ts_day(stamp) if type(stamp) is int else None
        except (ValueError,TypeError,OverflowError,OSError):d=None
        if d is None or not start<=d.strftime("%Y%m%d")<=end or d in seen:
            counts["DATE_UNVERIFIED_OR_DUPLICATE"]+=1;continue
        seen.add(d);counts["EXACT_DATE"]+=1
        pre=price(row.get("preClose"));flag=scalar(row.get("suspendFlag"))
        counts["PRECLOSE_VALID" if pre is not None else "PRECLOSE_UNKNOWN"]+=1
        counts["SUSPEND_FLAG_"+str(flag) if type(flag) is int and flag in (-1,0,1) else "SUSPEND_FLAG_OTHER_OR_UNKNOWN"]+=1
        if len(samples)<2:samples.append({"day":str(d),"preClose":pre,"suspendFlag":flag})
    return {"code":code,"start":start,"end":end,"rows":len(rows),"fields":cols,
            "counts":dict(counts),"samples":samples}

def read_history(xt,codes,start,end):
    """Native xtdata signature: no subscribe kwarg; no explicit subscriptions."""
    frames=xt.get_market_data_ex(field_list=["time","preClose","suspendFlag"],stock_list=codes,
        period="1d",start_time=start,end_time=end,count=-1,dividend_type="none",fill_data=False)
    P.require(isinstance(frames,dict),"QMT_HISTORY_RESPONSE")
    return frames

def run(xt,work):
    start=datetime.now(L.UTC8);clock=time.monotonic()
    names=xt.get_sector_list() or []
    candidates=sorted(n for n in names if isinstance(n,str) and
                      (re.search(r"(^|[^A-Za-z])ST([^A-Za-z]|$)",n,re.I) or "风险警示" in n))
    members={}
    for n in candidates[:12]:
        codes=sorted({c for c in (xt.get_stock_list_in_sector(n) or []) if isinstance(c,str) and CODE.fullmatch(c)})
        members[n]={"count":len(codes),"sample":codes[:2]}
    chosen=list(dict.fromkeys(BASE+tuple(c for r in members.values() for c in r["sample"])))[:16]
    details=[];hist=[];errors=[]
    for code in chosen:
        try:details.append(detail_record(code,xt.get_instrument_detail(code)))
        except Exception as e:errors.append({"code":code,"api":"get_instrument_detail","error":type(e).__name__+": "+str(e)[:150]})
    for a,b in WINDOWS:
        try:
            frames=read_history(xt,chosen,a,b)
            hist.extend(history_record(code,frames.get(code),a,b) for code in chosen)
        except Exception as e:errors.append({"start":a,"end":b,"api":"get_market_data_ex","error":type(e).__name__+": "+str(e)[:150]})
    counts=Counter()
    for row in hist:counts.update(row.get("counts",{}))
    report={"format":"qmt_trade_state_capability_v1","observed_at":start.isoformat(),
            "elapsed_seconds":round(time.monotonic()-clock,3),"chosen":chosen,
            "risk_sector_candidates":members,"details":details,"historical_cache":hist,"errors":errors,
            "detail_returned":sum(r["status"]=="DETAIL_RETURNED" for r in details),
            "ordered_limit_pairs":sum(r.get("finite_ordered_limit_pair",False) for r in details),
            "historical_counts":dict(counts),"history_api":"native_xtdata_get_market_data_ex_no_subscribe_argument","qmt_download_calls":0,"subscriptions_requested":0,
            "formal_market_files_written":False,"source_session_certified":False,"authorize_execution":False}
    path=work/("qmt-trade-state-capability-"+start.strftime("%Y%m%d-%H%M%S-%f")+".json")
    S._save(path,report)
    print("QMT_TRADE_STATE_CAPABILITY="+json.dumps({**report,"report":str(path),"report_sha256":L.hash_file(path)},ensure_ascii=True,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path,required=True);a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and
              a.work.is_dir() and not a.work.is_symlink(),"QMT_STATE_WORK_SCOPE")
    from xtquant import xtdata
    run(xtdata,a.work)
if __name__=="__main__":main()
