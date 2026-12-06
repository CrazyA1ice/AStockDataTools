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
LEGACY_DAY = date(2026,10,8)
LEGACY_SHA = "ca56f61861136577c18de7ad8ad2caa0c32d8f2bf171c08fe7d049bd980e3b48"
LEGACY_KIND = "EXACT_SYMBOL_LEGACY_240_NON_OPENING_UNIT_REFERENCE"

def path_for(work):
    folder=B.check_work(work)/"calibration"
    B.require(not folder.is_symlink(),"BJ_CAL_DIR_UNSAFE")
    return folder/NAME

def validated(doc):
    from qmt_1m_pipeline import FACTORS
    legacy = doc.get("reference_kind") == LEGACY_KIND
    day = LEGACY_DAY if legacy else CAL_DAY
    pairs = 239 if legacy else 241
    B.require(doc.get("format")==FORMAT
              and doc.get("paid_reference_sha256")==O.PAID_SHA
              and doc.get("anchor_day")==str(day)
              and (not legacy or doc.get("legacy_reference_sha256")==LEGACY_SHA)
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
                  and gate["offset_ms"]==0 and gate["overlap_pairs"]==pairs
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
    if doc.get("reference_kind")==LEGACY_KIND:
        import market_month_storage as S
        physical=S.target_path(root,"2026-10")
        if B.sha_file(physical)!=LEGACY_SHA:
            # After the exact October migration, retain the independent
            # calibration reference in the immutable original backup.
            workspace=B.check_work(work).parent/"market_update"
            entry=S.state_for(root,workspace=workspace)["periods"]["1min"].get("2026-10")
            backup=workspace/"backups"/"paid241-oct-migration"/"1min.parquet"
            B.require(S.accepted_historical_contract("2026-10",entry)
                      and entry.get("minute_grid_contract")==S.PAID_241_OCT_EXCEPTION_CONTRACT
                      and entry.get("backup")==str(backup)
                      and backup.is_file() and not backup.is_symlink()
                      and B.sha_file(backup)==LEGACY_SHA,
                      "BJ_CAL_LEGACY_REFERENCE_CHANGED")
    return cal,B.sha_file(path)

def choose_anchors(original, *, legacy=False):
    """Rank genuine complete paid days with enough nonzero trades and price changes."""
    grouped=defaultdict(list)
    for (sym,ts),r in original.items():
        if sym.startswith("BJ") and len(sym)==8:
            grouped[sym].append((ts,r))
    rank=[]
    for sym,items in grouped.items():
        clocks={(B.datetime.fromtimestamp(ts/1000,B.CN).hour,
                 B.datetime.fromtimestamp(ts/1000,B.CN).minute) for ts,_ in items}
        grid=B.GRID-{(9,30)} if legacy else B.GRID
        if len(items)!=len(grid) or clocks!=grid:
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
    symbols=["BJ"+B.normal_stock(c).split(".")[0] for c in codes]
    B.require(B.plan_purchased(root)["paid_source_sha256"]==O.PAID_SHA,
              "BJ_CAL_PAID_REFERENCE_CHANGED")
    day=CAL_DAY
    legacy=False
    try:
        original,_,source_sha=source_day_rows(root,"1min",CAL_DAY,symbols)
        B.require(source_sha==O.PAID_SHA,"BJ_CAL_PAID_REFERENCE_CHANGED")
    except ValueError as exc:
        if str(exc)!="Cannot find sample equities in purchased minute month":
            raise
        original={}
    chosen=choose_anchors(original)
    if len(chosen)<3:
        # No guessed symbol mapping. Use same-code 240 data solely for units
        # and clock on 239 unaffected labels, excluding the opening bucket.
        day=LEGACY_DAY
        legacy=True
        original,_,source_sha=source_day_rows(root,"1min",day,symbols)
        B.require(source_sha==LEGACY_SHA,"BJ_CAL_LEGACY_REFERENCE_CHANGED")
        chosen=choose_anchors(original,legacy=True)
        original={k:r for k,r in original.items()
                  if (B.datetime.fromtimestamp(k[1]/1000,B.CN).hour,
                      B.datetime.fromtimestamp(k[1]/1000,B.CN).minute)!=(9,31)}
    B.require(len(chosen)>=3,"BJ_CAL_INSUFFICIENT_REFERENCE_STOCKS")
    emit("BJ_REFERENCE_SCOPE="+json.dumps({"day":str(day),"legacy_240_non_opening":legacy,
         "source_sha256":source_sha,"anchors":chosen},sort_keys=True))
    anchors=[]
    pending=[]
    def read_gate(code):
        frame=B.read_qmt(reader,[code],"1m",day,day).get(code)
        rows=normalize_frame(frame,code,day,day)
        ok,gaps=B.eligible_minute_days(rows,[day])
        B.require(len(ok)==1 and not gaps,"BJ_CAL_CACHE_NOT_241")
        gate=overlap_calibrate(code,rows,original,bj_anchor=True)
        B.require(gate["offset_ms"]==0 and gate["overlap_pairs"]==(239 if legacy else 241),
                  "BJ_CAL_NONZERO_OFFSET_OR_WRONG_OVERLAP")
        return {"stock":code,"gate":gate,
                "native_sha256":hashlib.sha256(B.canonical(rows)).hexdigest()}
    def accept(entry):
        anchors.append(entry)
        emit("BJ_ANCHOR_PASS="+json.dumps(entry,sort_keys=True))
        # Seal as soon as the stated independent three-anchor criterion
        # is met. Do not expose a successful calibration to extra QMT calls.
        if len(anchors)<3:
            return None
        doc={"format":FORMAT,"anchor_day":str(day),
             "paid_reference_sha256":O.PAID_SHA,"anchors":anchors,
             "reference_kind":LEGACY_KIND if legacy else "DIRECT_PAID_241",
             "legacy_reference_sha256":source_sha if legacy else None,
             "market_files_written":False}
        cal=validated(doc)
        target.parent.mkdir(parents=True,exist_ok=True)
        B._write_once(target,B.canonical(doc))
        return cal,B.sha_file(target)
    # First recover available reference bars, including the four already
    # successful Windows anchors. Network downloads are a second pass only.
    for code in chosen:
        try:
            entry=read_gate(code)
        except Exception as exc:
            pending.append(code)
            emit("BJ_ANCHOR_CACHE_REVIEW="+json.dumps(
                {"stock":code,"reason":str(exc)[:180]}))
            continue
        sealed=accept(entry)
        if sealed is not None:
            return sealed
    for code in pending:
        try:
            download_once("bj_anchor",code,[str(day)])
            entry=read_gate(code)
        except Exception as exc:
            emit("BJ_ANCHOR_REVIEW="+json.dumps(
                {"stock":code,"reason":str(exc)[:180]}))
            continue
        sealed=accept(entry)
        if sealed is not None:
            return sealed
    raise ValueError("BJ_CAL_THREE_ANCHORS_REQUIRED: "+str(len(anchors)))
