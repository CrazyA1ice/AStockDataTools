#!/usr/bin/env python3
"""Independent Beijing-exchange paid-241 calibration; never extend SH/SZ receipt."""
from datetime import date
from pathlib import Path
from collections import defaultdict
import hashlib
import json

import qmt_backtest_bulk_private as B
import qmt_backtest_calibrated_overlay as O

FORMAT = "paid241_bj_independent_anchor_v1"
CAL_DAY = date(2026,9,30)
NAME = "paid-20260930-bj-independent-241.json"

def path_for(work):
    folder=B.check_work(work)/"calibration"
    B.require(not folder.is_symlink(),"BJ_CAL_DIR_UNSAFE")
    return folder/NAME

def validated(doc):
    from qmt_1m_pipeline import FACTORS
    B.require(doc.get("format")==FORMAT
              and doc.get("paid_reference_sha256")==O.PAID_SHA
              and doc.get("anchor_day")==str(CAL_DAY)
              and doc.get("market_files_written") is False,
              "BJ_CAL_IDENTITY_INVALID")
    anchors=doc.get("anchors",[])
    B.require(isinstance(anchors,list) and len(anchors)>=3,
              "BJ_CAL_THREE_ANCHORS_REQUIRED")
    seen=set()
    factors=set()
    for a in anchors:
        code=B.normal_stock(a["stock"])
        gate=a["gate"]
        B.require(code.endswith(".BJ") and code not in seen
                  and gate["category"]=="BJ" and gate["symbol"]==code
                  and gate["offset_ms"]==0 and gate["overlap_pairs"]==241
                  and gate["price_fit"]>=.91
                  and len(a["native_sha256"])==64,
                  "BJ_CAL_ANCHOR_INVALID")
        seen.add(code)
        v=gate["volume"]["factor"]
        m=gate["amount"]["factor"]
        B.require(v in FACTORS and m in FACTORS
                  and all(gate[f]["positive_pairs"]>=70 and
                          gate[f]["inlier_fraction"]>=.88 for f in ("volume","amount")),
                  "BJ_CAL_UNIT_GATE_INVALID")
        factors.add((v,m))
    B.require(len(factors)==1,"BJ_CAL_UNIT_FACTORS_DISAGREE")
    v,m=next(iter(factors))
    return {"categories":{"BJ":{"gate":{"volume":{"factor":v},
                   "amount":{"factor":m},"offset_ms":0}}}}

def load(root,work):
    path=path_for(work)
    doc=O._load(path)
    cal=validated(doc)
    B.require(B.plan_purchased(root)["paid_source_sha256"]==O.PAID_SHA,
              "BJ_CAL_PAID_REFERENCE_CHANGED")
    return cal,B.sha_file(path)

def choose_anchors(original):
    """Rank genuine complete paid days with enough nonzero trades and price changes."""
    grouped=defaultdict(list)
    for (sym,ts),r in original.items():
        if sym.startswith("BJ") and len(sym)==8:
            grouped[sym].append((ts,r))
    rank=[]
    for sym,items in grouped.items():
        clocks={(B.datetime.fromtimestamp(ts/1000,B.CN).hour,
                 B.datetime.fromtimestamp(ts/1000,B.CN).minute) for ts,_ in items}
        if len(items)!=241 or clocks!=B.GRID:
            continue
        active=sum(r["volume"]>0 and r["amount"]>0 for _,r in items)
        distinct=len({r["close"] for _,r in items})
        if active>=100 and distinct>=10:
            rank.append((-active,-distinct,sym))
    return [sym[2:]+".BJ" for _,_,sym in sorted(rank)[:8]]

def get_or_create(root,work,codes,*,reader,download_once,emit=print):
    from minute_paid_calibration import source_day_rows
    from qmt_1m_probe import normalize_frame
    from qmt_1m_pipeline import overlap_calibrate
    target=path_for(work)
    if target.exists():
        cal,sha=load(root,work)
        return cal,sha
    original,_,source_sha=source_day_rows(root,"1min",CAL_DAY,
                                         [B.normal_stock(c).split(".")[1]+c.split(".")[0] for c in codes])
    B.require(source_sha==O.PAID_SHA,"BJ_CAL_PAID_REFERENCE_CHANGED")
    chosen=choose_anchors(original)
    B.require(len(chosen)>=3,"BJ_CAL_INSUFFICIENT_PAID_REFERENCE_STOCKS")
    anchors=[]
    for code in chosen:
        try:
            def read():
                frame=B.read_qmt(reader,[code],"1m",CAL_DAY,CAL_DAY).get(code)
                rows=normalize_frame(frame,code,CAL_DAY,CAL_DAY)
                ok,gaps=B.eligible_minute_days(rows,[CAL_DAY])
                B.require(len(ok)==1 and not gaps,"BJ_CAL_CACHE_NOT_241")
                return rows
            try:
                rows=read()
            except (ValueError,KeyError,TypeError):
                download_once("bj_anchor",code,[str(CAL_DAY)])
                rows=read()
            gate=overlap_calibrate(code,rows,original,bj_anchor=True)
            B.require(gate["offset_ms"]==0 and gate["overlap_pairs"]==241,
                      "BJ_CAL_NONZERO_OFFSET_OR_NOT_241")
            anchors.append({"stock":code,"gate":gate,
                        "native_sha256":hashlib.sha256(B.canonical(rows)).hexdigest()})
            emit("BJ_ANCHOR_PASS="+json.dumps(anchors[-1],sort_keys=True))
        except (ValueError,KeyError,TypeError,RuntimeError,OSError) as e:
            emit("BJ_ANCHOR_REVIEW="+json.dumps({"stock":code,"reason":str(e)[:180]}))
    doc={"format":FORMAT,"anchor_day":str(CAL_DAY),
         "paid_reference_sha256":source_sha,"anchors":anchors,
         "market_files_written":False}
    cal=validated(doc)
    target.parent.mkdir(parents=True,exist_ok=True)
    B._write_once(target,B.canonical(doc))
    return cal,B.sha_file(target)
