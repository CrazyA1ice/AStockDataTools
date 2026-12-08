#!/usr/bin/env python3
"""Measure exact October BJ volume units against same-code DAY and traded prices.
Read only the affected month; no QMT calls, no new candidate, no writes.
"""
from collections import Counter,defaultdict
from pathlib import Path
import argparse,json,math
import pyarrow.compute as pc
import pyarrow.parquet as pq
import local_layout as L
import market_month_storage as S

MONTH="2026-10"
PATTERN=r"(?i)^(BJ[0-9]{6}|[0-9]{6}[.:-](BJ|BSE))$"

def bj_rows(path,columns):
    with pq.ParquetFile(path) as pf:
        for batch in pf.iter_batches(columns=columns,batch_size=131072):
            mask=pc.match_substring_regex(batch.column(batch.schema.get_field_index("symbol")),PATTERN)
            for row in batch.filter(mask).to_pylist():
                yield row

def key(row):
    return (str(L.market_ts_day(row["ts"])),L.normal_symbol(row["symbol"]))

def fit(v,ref,abs_tol):
    return math.isclose(v,ref,rel_tol=.03,abs_tol=abs_tol)

def classify(volume,amount,low,high,reference):
    if volume<=0 or amount<=0 or low<=0 or high<low:
        return "INVALID_OR_NO_TURNOVER","NO_PRICE_UNIT_PROOF"
    # A traded price inferred from CNY amount / shares should be within
    # the observed price envelope, allowing modest source rounding.
    plausible=[f for f in (1,100) if low*.97<=amount/(volume*f)<=high*1.03]
    price_fit="PRICE_SUPPORTS_X"+str(plausible[0]) if len(plausible)==1 else "PRICE_UNIT_AMBIGUOUS"
    if reference is None:
        return "EXACT_DAY_REFERENCE_MISSING",price_fit
    if not fit(amount,reference["amount"],1000):
        return "DAY_AMOUNT_MISMATCH",price_fit
    factors=[f for f in (1,100) if fit(volume*f,reference["volume"],200)]
    if len(factors)==1:
        return "DAY_SUPPORTS_X"+str(factors[0]),price_fit
    return "DAY_VOLUME_AMBIGUOUS_OR_MISMATCH",price_fit

def run(root,workspace):
    entry=S.state_for(root,workspace=workspace)["periods"]["1min"][MONTH]
    if not S.accepted_historical_contract(MONTH,entry):
        raise ValueError("OCT_BJ_CHECK_REQUIRES_COMPLETED_MIGRATION")
    minute=S.target_path(root,MONTH)
    daily=L.storage_root(root)/"day"/(MONTH+".parquet")
    if L.hash_file(minute)!=entry["sha256"]:
        raise ValueError("OCT_BJ_CHECK_MINUTE_SHA_CHANGED")
    day_sha=L.hash_file(daily)
    refs={}
    for r in bj_rows(daily,["ts","symbol","volume","amount"]):
        k=key(r)
        if k in refs: raise ValueError("OCT_BJ_CHECK_DUPLICATE_DAY")
        refs[k]=r
    groups={}
    for r in bj_rows(minute,["ts","symbol","volume","amount","low","high"]):
        k=key(r)
        g=groups.setdefault(k,[0,0.,0.,float("inf"),0.])
        g[0]+=1;g[1]+=float(r["volume"]);g[2]+=float(r["amount"])
        g[3]=min(g[3],float(r["low"]));g[4]=max(g[4],float(r["high"]))
    counts=Counter();joint=Counter();by_day=defaultdict(Counter);examples=[]
    for k,(n,v,a,lo,hi) in sorted(groups.items()):
        expected=240 if k in set(S.OCT_LEGACY_EXCEPTIONS) else 241
        if n!=expected: raise ValueError("OCT_BJ_CHECK_UNEXPECTED_GRID:"+str(k))
        day_fit,price_fit=classify(v,a,lo,hi,refs.get(k))
        counts[day_fit]+=1;joint[day_fit+"|"+price_fit]+=1
        by_day[k[0]][day_fit+"|"+price_fit]+=1
        if len(examples)<8:
            ref=refs.get(k)
            examples.append({"day":k[0],"symbol":k[1],"rows":n,"minute_volume":v,
                "minute_amount":a,"day_volume":ref["volume"] if ref else None,
                "day_amount":ref["amount"] if ref else None,"low":lo,"high":hi,
                "day_fit":day_fit,"price_fit":price_fit})
    if len(groups)!=1356 or L.hash_file(daily)!=day_sha:
        raise ValueError("OCT_BJ_CHECK_SCOPE_OR_DAY_CHANGED")
    return {"status":"OCT_BJ_UNIT_COMPARISON_READONLY","stockdays":len(groups),
        "minute_sha256":entry["sha256"],"day_sha256":day_sha,
        "day_factor_counts":dict(counts),"joint_evidence_counts":dict(joint),
        "by_day":{d:dict(c) for d,c in sorted(by_day.items())},"examples":examples,
        "formal_files_written":False,"qmt_calls":0}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--workspace",type=Path,required=True)
    a=p.parse_args()
    print("OCT_BJ_UNIT_RESULT="+json.dumps(run(a.root,a.workspace),sort_keys=True),flush=True)

if __name__=="__main__":
    main()
