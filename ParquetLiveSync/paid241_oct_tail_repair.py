#!/usr/bin/env python3
"""Resolve only the exact remaining early-October keys, then independently calibrate BJ.
Private repair candidates only. Download is explicit, once per exact attempted key;
interrupted requests can be recovered from cache. No formal month or task writes.
"""
from __future__ import annotations
import argparse
from collections import defaultdict,Counter
from datetime import date
import hashlib,json
from pathlib import Path

import paid241_repair_inventory_readonly as I
import paid241_nov_missing_cache_stage as N
import paid241_bj_calibration as BJ
import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O

DAYS=("2026-10-08","2026-10-09","2026-10-12","2026-10-13")
FORMAT="paid241_oct_tail_repair_v1"
OLD_SHA="ca56f61861136577c18de7ad8ad2caa0c32d8f2bf171c08fe7d049bd980e3b48"

def jobs(keys, *, singleton=False):
    """Exact stockday requests, no covered middle trading session."""
    grouped=defaultdict(list)
    dates_by_stock=defaultdict(set)
    for day,sym in keys:
        I.require(day in DAYS and len(sym)==8 and sym[:2] in ("SH","SZ","BJ"),
                  "TAIL_KEY_OUTSIDE_SCOPE")
        dates_by_stock[B.normal_stock(sym)].add(day)
    for stock,dates in sorted(dates_by_stock.items()):
        run=[]
        for d in DAYS:
            if d in dates:
                run.append(d)
                if singleton:
                    grouped[tuple(run)].append(stock)
                    run=[]
            elif run:
                grouped[tuple(run)].append(stock)
                run=[]
        if run: grouped[tuple(run)].append(stock)
    size=1 if singleton else 20
    result=[(list(ds),stocks[i:i+size]) for ds,stocks in sorted(grouped.items())
            for i in range(0,len(stocks),size)]
    I.require(sum(len(ds)*len(cs) for ds,cs in result)==len(keys),
              "TAIL_KEY_CONSERVATION")
    return result

def attempt_keys(purpose, codes, days):
    codes=B.stock_list(codes)
    if purpose=="bj_anchor":
        I.require(days in (["2026-09-30"],["2026-10-08"]) and all(c.endswith(".BJ") for c in codes),
                  "TAIL_ANCHOR_SCOPE")
    elif purpose in ("bj","sz"):
        market=".BJ" if purpose=="bj" else ".SZ"
        I.require(days and all(d in DAYS for d in days)
                  and days==list(DAYS[DAYS.index(days[0]):DAYS.index(days[-1])+1])
                  and all(c.endswith(market) for c in codes),"TAIL_DOWNLOAD_SCOPE")
        if purpose=="sz":
            I.require(len(codes)==len(days)==1,"TAIL_SZ_SINGLE_STOCK_DAY")
    else:
        raise ValueError("TAIL_UNKNOWN_ATTEMPT_PURPOSE")
    return {(purpose,c,d) for c in codes for d in days}

class Attempts:
    def __init__(self,work,sha,identity,reader,emit):
        self.path=B.check_work(work)/"repair_241_attempts"/"oct_tail"
        I.require(not self.path.parent.is_symlink() and not self.path.is_symlink(),
                  "TAIL_INTENT_DIR_UNSAFE")
        self.path.mkdir(parents=True,exist_ok=True)
        self.sha,self.identity,self.reader,self.emit=sha,identity,reader,emit
        self.seen=set()
        self.calls=0
        for file in sorted(self.path.glob("*.json")):
            I.require(file.is_file() and not file.is_symlink() and file.stat().st_size<=65536,
                      "TAIL_INTENT_UNSAFE")
            doc=json.loads(file.read_bytes())
            I.require(doc.get("format")==FORMAT and doc.get("old_sha")==sha
                      and doc.get("identity")==identity and
                      doc.get("status")=="ATTEMPT_NOT_SUCCESS_RECEIPT",
                      "TAIL_INTENT_SOURCE_DRIFT")
            keys=attempt_keys(doc["purpose"],doc["stocks"],doc["days"])
            I.require(not self.seen&keys,"TAIL_DUPLICATE_INTENT")
            self.seen.update(keys)
    def once(self,purpose,codes,days):
        if isinstance(codes,str): codes=[codes]
        keys=attempt_keys(purpose,codes,days)
        if keys&self.seen:
            I.require(keys<=self.seen,"TAIL_PARTIALLY_ATTEMPTED_BATCH")
            return False
        start,end=map(date.fromisoformat,(days[0],days[-1]))
        I.require(B.read_calendar_before_download(self.reader,start,end)==
                  [date.fromisoformat(d) for d in days],"TAIL_CALENDAR_CHANGED")
        doc={"format":FORMAT,"old_sha":self.sha,"identity":self.identity,
             "purpose":purpose,"stocks":codes,"days":days,
             "status":"ATTEMPT_NOT_SUCCESS_RECEIPT"}
        file=self.path/(hashlib.sha256(B.canonical(doc)).hexdigest()+".json")
        B._write_once(file,B.canonical(doc))
        self.seen.update(keys)
        self.emit("OCT_TAIL_DOWNLOAD="+json.dumps(doc,sort_keys=True))
        self.calls+=1
        self.reader.download_history_data2(codes,period="1m",
               start_time=start.strftime("%Y%m%d"),end_time=end.strftime("%Y%m%d"),
               callback=None,incrementally=False)
        return True

def recover_keys(root,work,keys,context,reader,attempts,purpose,emit):
    """Check cache first, download only missing keys not previously attempted."""
    from local_layout import normal_symbol
    done=set()
    outcomes={}
    def read(ds,cs):
        for day in ds:
            records=N.cache_one(root,work,day,cs,reader=reader,calibration=context,
                         historical_gap_repair=True,emit=lambda _:None)
            I.require(len(records)==len(cs),"TAIL_RESULT_COUNT")
            for row in records:
                key=(day,normal_symbol(row["stock"]))
                I.require(key in keys and row["day"]==day,"TAIL_RESULT_KEY")
                outcomes[key]=row
                if row["status"]=="PRIVATE_241_RECOVERED_AND_CALIBRATED":
                    done.add(key)
    for ds,cs in jobs(keys,singleton=purpose=="sz"):
        read(ds,cs)
    missing=keys-done
    fresh={(d,s) for d,s in missing
           if (purpose,B.normal_stock(s),d) not in attempts.seen
           and ("bj_anchor",B.normal_stock(s),d) not in attempts.seen
           and (outcomes[(d,s)]["status"]=="INCOMPLETE_QMT_CACHE_NOT_WRITTEN"
                or "Invalid QMT OHLC price" in outcomes[(d,s)].get("reason",""))}
    consecutive_zero=0
    for ds,cs in jobs(fresh,singleton=purpose=="sz"):
        before=len(done)
        try:
            attempts.once(purpose,cs,ds)
            read(ds,cs)
        except (RuntimeError,OSError,ValueError) as e:
            emit("OCT_TAIL_REQUEST_REVIEW="+json.dumps({"days":ds,"stocks":cs,
                     "reason":str(e)[:200]},sort_keys=True))
        if len(done)==before:
            consecutive_zero+=1
        else:
            consecutive_zero=0
        if purpose=="bj" and consecutive_zero>=3:
            emit("OCT_TAIL_BJ_DOWNLOAD_CIRCUIT_BREAKER")
            break
    for k in sorted(keys-done):
        emit("OCT_TAIL_UNRESOLVED="+json.dumps(outcomes[k],sort_keys=True))
    return done

def raw_price_diagnostics(reader, keys, emit):
    """Inspect invalid native rows exactly as cached, without filling prices."""
    from qmt_1m_probe import parse_time
    import math
    for day,sym in sorted(keys):
        code=B.normal_stock(sym)
        try:
            d=date.fromisoformat(day)
            frame=B.read_qmt(reader,[code],"1m",d,d).get(code)
            samples=[]
            invalid=0
            total=0
            if frame is not None:
                for index,row in frame.iterrows():
                    total+=1
                    vals={k:float(row[k]) for k in B.FIELDS}
                    if any(not math.isfinite(vals[k]) or vals[k]<=0
                           for k in B.FIELDS[:4]):
                        invalid+=1
                        if len(samples)<8:
                            samples.append({"time":parse_time(row["time"] if "time" in frame.columns else index).isoformat(),
                              **{k:v if math.isfinite(v) else str(v) for k,v in vals.items()}})
            emit("OCT_TAIL_RAW_PRICE="+json.dumps({"day":day,"stock":code,
                   "cached_rows":total,"nonpositive_or_nonfinite_price_rows":invalid,
                   "samples":samples,"synthetic_correction":False},sort_keys=True))
        except (ValueError,TypeError,KeyError,RuntimeError,OSError) as exc:
            emit("OCT_TAIL_RAW_PRICE_REVIEW="+json.dumps({"day":day,"stock":code,
                "reason":str(exc)[:160]},sort_keys=True))

def run(root,workspace,stage,work,*,download=False,allow_cache_mutation=False,
        reader=None,emit=print):
    import local_layout as L
    import market_month_storage as S
    I.require(download and allow_cache_mutation,"TAIL_EXPLICIT_DOWNLOAD_FLAGS_REQUIRED")
    work=B.check_work(work)
    old,sha=I.old_month(root,workspace,"2026-10")
    bridge,identity=I.pinned_bridge_sources(root,stage)
    overlay,_=I.verified_overlay_sources(root,work)
    I.require(sha==OLD_SHA,"TAIL_ORIGINAL_240_SHA_CHANGED")
    missing=old-(bridge|overlay)
    I.require(all(d in DAYS and s[:2] in ("BJ","SZ") for d,s in missing)
              and len(missing)<=1367,"TAIL_UNEXPECTED_MISSING_SCOPE")
    sz={k for k in missing if k[1].startswith("SZ")}
    bj=missing-sz
    emit("OCT_TAIL_PLAN="+json.dumps({"SZ":[list(k) for k in sorted(sz)],
         "BJ_stockdays":len(bj)},sort_keys=True))
    if reader is None:
        from xtquant import xtdata as reader
    attempts=Attempts(work,sha,identity,reader,emit)
    recovered=set()
    if sz:
        recovered|=recover_keys(root,work,sz,O.load_cal(root,work),reader,attempts,"sz",emit)
        raw_price_diagnostics(reader,sz-recovered,emit)
    bj_error=None
    if bj:
        try:
            codes=sorted({B.normal_stock(s) for _,s in old if s.startswith("BJ")})
            context=BJ.get_or_create(root,work,codes,reader=reader,
                         download_once=attempts.once,emit=emit)
            emit("BJ_CALIBRATION_PASS="+json.dumps({"sha256":context[1],
                 "gate":context[0]["categories"]["BJ"]["gate"]},sort_keys=True))
            recovered|=recover_keys(root,work,bj,context,reader,attempts,"bj",emit)
        except (ValueError,KeyError,TypeError,RuntimeError,OSError) as e:
            bj_error=str(e)[:250]
            emit("BJ_CALIBRATION_OR_STAGE_REVIEW="+json.dumps({"reason":bj_error}))
    I.require(L.hash_file(S.target_path(root,"2026-10"))==sha,
              "TAIL_FORMAL_240_SHA_CHANGED")
    remaining=missing-recovered
    return {"format":FORMAT,"status":"OCT_TAIL_RECOVERY_COMPLETE_OR_PARTIAL",
            "initial_missing":dict(Counter(s[:2] for _,s in missing)),
            "recovered":dict(Counter(s[:2] for _,s in recovered)),
            "remaining":dict(Counter(s[:2] for _,s in remaining)),
            "remaining_SZ":[list(k) for k in sorted(remaining) if k[1].startswith("SZ")],
            "bj_review":bj_error,"download_calls":attempts.calls,
            "formal_parquet_written":False,"market_task_changed":False,
            "final_inventory_required":True}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","stage","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--download",action="store_true")
    p.add_argument("--allow-qmt-cache-mutation",action="store_true")
    a=p.parse_args()
    try:
        result=run(a.root,a.workspace,a.stage,a.bulk_work,
                   download=a.download,allow_cache_mutation=a.allow_qmt_cache_mutation)
        print("OCT_TAIL_REPAIR_RESULT="+json.dumps(result,sort_keys=True),flush=True)
        return 0
    except Exception as e:
        print("OCT_TAIL_REPAIR_STOP="+json.dumps({"reason":str(e),
            "formal_parquet_written":False,"market_task_changed":False}),flush=True)
        return 3

if __name__=="__main__":
    raise SystemExit(main())
