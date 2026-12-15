#!/usr/bin/env python3
"""Bounded single-vs-batch QMT native cache benchmark, no download or writes.

Use an already completed daily private 241-grid candidate as the sample
universe. Compare exact normalized native rows, not just row counts.
No change to daily admission or default SDK path. The result measures
warm/existing-cache reads only, not cold-download or full nightly speed.
"""
from __future__ import annotations
import argparse,hashlib,json,re,sys,time
from collections import Counter
from datetime import date
from pathlib import Path
from recheck_exact_open_conflicts import daily_priority_window

FORMAT="daily_qmt_native_cache_benchmark_v1"
MAX_SYMBOLS=60
BATCH=20
SYMBOL=re.compile(r"(SH|SZ|BJ)[0-9]{6}")

def require(ok,message):
    if not ok:raise ValueError(message)

def digest(rows):
    body=json.dumps(rows,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()

def sample_indexes(total,limit):
    require(type(total) is int and total>0 and type(limit) is int and 1<=limit<=MAX_SYMBOLS,
        "CACHE_BENCHMARK_SAMPLE_SCOPE")
    n=min(total,limit)
    # Deterministic midpoint sampling over sorted physical stock row groups.
    return [(2*i+1)*total//(2*n) for i in range(n)]

def sample_completed_day(L,S,U,module,day,limit):
    import pyarrow.parquet as pq
    base=module/"work"/"market_update"/"daily"
    path=base/(day.isoformat()+".parquet");meta_path=base/(day.isoformat()+".json")
    for p in (path,meta_path):
        require(p.is_file() and not any(x.is_symlink() for x in (p,*p.parents)),
            "CACHE_BENCHMARK_COMPLETED_CANDIDATE_REQUIRED")
    meta=json.loads(meta_path.read_text(encoding="utf-8-sig"))
    require(meta["format"]==U.FORMAT and meta["date"]==day.isoformat()
        and meta["minute_grid_contract"]==S.PAID_241_CONTRACT
        and L.hash_file(path)==meta["sha256"],"CACHE_BENCHMARK_CANDIDATE_PIN")
    accepted=meta["stock_days_accepted"]
    with pq.ParquetFile(path) as pf:
        require(pf.metadata.num_rows==meta["rows"]==accepted*241
            and pf.num_row_groups==accepted,"CACHE_BENCHMARK_ROW_GROUP_LAYOUT")
        result=[]
        for index in sample_indexes(accepted,limit):
            require(pf.metadata.row_group(index).num_rows==241,"CACHE_BENCHMARK_GROUP_ROWS")
            names=set(pf.read_row_group(index,columns=["symbol"])["symbol"].to_pylist())
            require(len(names)==1,"CACHE_BENCHMARK_GROUP_SYMBOL")
            symbol=next(iter(names))
            require(isinstance(symbol,str) and SYMBOL.fullmatch(symbol),"CACHE_BENCHMARK_SYMBOL")
            result.append(symbol[2:]+"."+symbol[:2])
    require(len(set(result))==len(result) and L.hash_file(path)==meta["sha256"],
        "CACHE_BENCHMARK_CANDIDATE_CHANGED")
    return result,meta["sha256"]

def round_read(codes,day,read,normalize,validate,group_size,clock=time.perf_counter):
    require(1<=group_size<=BATCH and len(codes)==len(set(codes))
        and 0<len(codes)<=MAX_SYMBOLS,"CACHE_BENCHMARK_ROUND_SCOPE")
    hashes={};errors={};requests=0;read_seconds=normalize_seconds=0.
    start=clock()
    for i in range(0,len(codes),group_size):
        group=codes[i:i+group_size];requests+=1;before=clock()
        try:
            frames=read(group,day)
            require(type(frames) is dict and set(frames)<=set(group),
                "CACHE_BENCHMARK_RESPONSE_SCOPE")
        except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
            read_seconds+=clock()-before
            errors.update({c:type(exc).__name__ for c in group});continue
        read_seconds+=clock()-before
        before=clock()
        for code in group:
            try:
                require(code in frames,"CACHE_BENCHMARK_FRAME_MISSING")
                rows=normalize(frames[code],code,day,day)
                validate(rows,[day],code)
                require(len(rows)==241,"CACHE_BENCHMARK_NATIVE_241")
                hashes[code]=digest(rows)
            except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
                errors[code]=type(exc).__name__
        normalize_seconds+=clock()-before
    require(set(hashes).isdisjoint(errors) and set(hashes)|set(errors)==set(codes),
        "CACHE_BENCHMARK_KEY_PARTITION")
    return dict(hashes=hashes,errors=errors,requests=requests,read_seconds=read_seconds,
        normalize_seconds=normalize_seconds,wall_seconds=clock()-start)

def compare(codes,day,read,normalize,validate,clock=time.perf_counter):
    # Counterbalance order in two disjoint halves. Both paths use exactly
    # the same reader, normalizer and full-day gate. No fallback/download.
    require(len(codes)>=2 and len(codes)<=MAX_SYMBOLS,"CACHE_BENCHMARK_MIN_SAMPLE")
    cut=len(codes)//2
    results={"single":[],"batch":[]}
    for group,order in ((codes[:cut],("single","batch")),(codes[cut:],("batch","single"))):
        for mode in order:
            results[mode].append(round_read(group,day,read,normalize,validate,
                1 if mode=="single" else BATCH,clock))
    def combined(mode):
        data=results[mode];hashes={};errors={}
        for d in data:hashes.update(d["hashes"]);errors.update(d["errors"])
        return hashes,errors,dict(requests=sum(d["requests"] for d in data),
            complete=len(hashes),failures=len(errors),
            read_seconds=round(sum(d["read_seconds"] for d in data),6),
            normalize_seconds=round(sum(d["normalize_seconds"] for d in data),6),
            wall_seconds=round(sum(d["wall_seconds"] for d in data),6),
            error_types=dict(Counter(errors.values())))
    a,ae,sa=combined("single");b,be,sb=combined("batch")
    matched=sum(a[k]==b[k] for k in set(a)&set(b))
    mismatches=sorted(k for k in set(a)&set(b) if a[k]!=b[k])
    parity=matched==len(codes) and not ae and not be
    speedup=round(sa["read_seconds"]/sb["read_seconds"],3) if parity and sb["read_seconds"]>0 else None
    wall_speedup=round(sa["wall_seconds"]/sb["wall_seconds"],3) if parity and sb["wall_seconds"]>0 else None
    return dict(status="EXACT_CACHE_PARITY" if parity else "CACHE_PARITY_NOT_PROVEN",
        selected=len(codes),matched=matched,mismatches=mismatches,
        single_only=sorted(set(a)-set(b)),batch_only=sorted(set(b)-set(a)),
        neither_complete=sorted(set(codes)-set(a)-set(b)),
        single=sa,batch=sb,cache_read_speedup=speedup,total_sample_speedup=wall_speedup,
        full_nightly_speedup_certified=False,provider_download_speedup_certified=False,
        data_admission_changed=False,qmt_download_calls=0,formal_files_written=False)

def run(module,day,limit):
    if daily_priority_window():
        print("DAILY_CACHE_BENCHMARK_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
    module=module.resolve()
    sys.path.insert(0,str(module))
    import live_sync as LIVE
    import local_layout as L
    import market_month_storage as S
    import update_market as U
    import qmt_backtest_bulk_private as Q
    import qmt_1m_probe as N
    import qmt_1m_pipeline as P
    require(Path(LIVE.__file__).resolve()==module/"live_sync.py"
        and Path(U.__file__).resolve()==module/"update_market.py"
        and LIVE.WORK.resolve()==module/"work","CACHE_BENCHMARK_PRODUCTION_SCOPE")
    from contextlib import ExitStack
    from apply_financial_targeted_revisions import acquire_writer
    with ExitStack() as stack:
        if not acquire_writer(stack,LIVE.exclusive_writer):
            print("DAILY_CACHE_BENCHMARK_DEFERRED=CANONICAL_WRITER_BUSY",flush=True);return 75
        if daily_priority_window():
            print("DAILY_CACHE_BENCHMARK_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
        codes,sha=sample_completed_day(L,S,U,module,day,limit)
        from xtquant import xtdata
        result=compare(codes,day,lambda group,d:Q.read_qmt(xtdata,group,"1m",d,d),
            N.normalize_frame,P.validate_full_days)
    result.update(format=FORMAT,day=day.isoformat(),candidate_sha256=sha,
        sample_market_counts=dict(Counter(c[-2:] for c in codes)),
        measurement_scope="EXISTING_CACHE_ONLY_COUNTERBALANCED",batch_size=BATCH)
    print("DAILY_CACHE_BENCHMARK="+json.dumps(result,sort_keys=True),flush=True)
    return 0 if result["status"]=="EXACT_CACHE_PARITY" else 2

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True);p.add_argument("--day",type=date.fromisoformat,required=True)
    p.add_argument("--limit",type=int,default=60);a=p.parse_args()
    require(2<=a.limit<=MAX_SYMBOLS,"CACHE_BENCHMARK_LIMIT")
    return run(a.module,a.day,a.limit)
if __name__=="__main__":sys.exit(main())
