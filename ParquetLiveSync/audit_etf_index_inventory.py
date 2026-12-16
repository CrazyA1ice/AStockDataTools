#!/usr/bin/env python3
"""Read-only ETF/index inventory: directory coverage, progress and bounded footer evidence.

No QMT, no historical row scans, no download, no writes, no scheduler changes.
Sector membership is the observed explicit subset, not a full ETF master.
File presence and last_asset_fetch do not establish historical completeness.
"""
from __future__ import annotations
import argparse,hashlib,json,re,sys
from collections import Counter
from datetime import date,datetime,timedelta,timezone
from pathlib import Path

PERIODS=("1min","5min","15min","30min","60min","day","week","month")
KINDS={"etf":("ETF","ETF基金","沪深ETF"),"index":("沪深指数","板块指数")}
CODE=re.compile(r"[0-9]{6}[.](SH|SZ|BJ)")
SHARD=re.compile(r"([0-9]{4})(?:-(0[1-9]|1[0-2]))?[.]parquet")
SNAP=re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})-[0-9a-f]{16}[.]parquet")
UTC8=timezone(timedelta(hours=8))
MAX_FILES=200000
MAX_SECTOR_ROWS=2000000

def need(ok,reason):
    if not ok:raise ValueError("ASSET_INVENTORY_"+reason)

def safe(path):
    p=Path(path).absolute()
    need(not any(x.is_symlink() for x in (p,*p.parents)) and p.resolve()==p,"PATH")
    return p

def iso(value):
    d=date.fromisoformat(value)
    need(d.isoformat()==value,"DATE")
    return d

def progress(path,extra):
    safe(path)
    if not path.exists():return {},None
    need(path.is_file() and path.stat().st_size<=16*1024*1024,"PROGRESS_FILE")
    raw=path.read_bytes()
    need(len(raw)<=16*1024*1024,"PROGRESS_BUDGET")
    d=json.loads(raw.decode("utf-8"))
    need(d.get("format")=="qmt_supplementary_parquet_v1" and d.get("root")==str(extra)
        and isinstance(d.get("cursor"),dict) and isinstance(d.get("last_asset_fetch",{}),dict),"PROGRESS_SCOPE")
    return d,hashlib.sha256(raw).hexdigest()

def sector_members(extra,target):
    import pyarrow as pa
    import pyarrow.parquet as pq
    folder=safe(extra/"sectors"/"snapshots")
    empty={k:set() for k in KINDS}
    if not folder.is_dir():return empty,dict(status="NO_SECTOR_SNAPSHOT")
    candidates=[]
    for p in folder.glob("*.parquet"):
        safe(p);m=SNAP.fullmatch(p.name)
        if m and iso(m[1])<=target:candidates.append((m[1],p))
    if not candidates:return empty,dict(status="NO_SECTOR_SNAPSHOT_AT_TARGET")
    asof=max(d for d,_ in candidates)
    paths=[p for d,p in candidates if d==asof]
    if len(paths)!=1:return empty,dict(status="AMBIGUOUS_LATEST_SECTOR_SNAPSHOT",asof=asof,versions=len(paths))
    path=paths[0];before=path.stat()
    with pq.ParquetFile(path) as pf:
        need(pf.schema_arrow==pa.schema([("asof",pa.string()),("sector",pa.string()),("symbol",pa.string())])
            and pf.metadata.num_rows<=MAX_SECTOR_ROWS,"SECTOR_SCHEMA_BUDGET")
        table=pf.read(use_threads=False)
    members={k:set() for k in KINDS};found=set()
    for row in table.to_pylist():
        need(row["asof"]==asof,"SECTOR_DATE")
        for kind,names in KINDS.items():
            if row["sector"] in names:
                found.add(row["sector"]);code=row["symbol"]
                if isinstance(code,str) and CODE.fullmatch(code):members[kind].add(code)
    after=path.stat()
    need((before.st_size,before.st_mtime_ns)==(after.st_size,after.st_mtime_ns),"SECTOR_CHANGED")
    return members,dict(status="OBSERVED_EXPLICIT_SECTOR_SUBSET",asof=asof,labels_found=sorted(found),
        expected_universe_complete=False)

def inventory_kind(extra,kind,expected,state,target):
    base=safe(extra/kind);period_files={};local=set();anomalies=Counter();total=0
    for period in PERIODS:
        folder=safe(base/period);mapping={}
        if folder.is_dir():
            for code_dir in sorted(folder.iterdir()):
                safe(code_dir)
                if not code_dir.is_dir() or not CODE.fullmatch(code_dir.name):
                    anomalies["UNRECOGNIZED_SECURITY_ENTRY"]+=1;continue
                paths=[];annual=set();monthly=set()
                for p in sorted(code_dir.glob("*.parquet")):
                    safe(p);total+=1;need(total<=MAX_FILES,"FILE_COUNT_BUDGET")
                    m=SHARD.fullmatch(p.name)
                    if not m or not p.is_file():
                        anomalies["UNRECOGNIZED_SHARD"]+=1;continue
                    if m[2] is None:annual.add(m[1])
                    else:monthly.add(m[1])
                    paths.append(p)
                if annual&monthly:anomalies["ANNUAL_MONTHLY_OVERLAP"]+=len(annual&monthly)
                if paths:mapping[code_dir.name]=paths;local.add(code_dir.name)
        period_files[period]=mapping
    fetched=state.get("last_asset_fetch",{}).get(kind,{})
    need(type(fetched) is dict and all(CODE.fullmatch(c) and isinstance(d,str) for c,d in fetched.items()),"FETCH_LEDGER")
    for d in fetched.values():iso(d)
    all_known=expected|local|set(fetched)
    periods={};samples={}
    for period,mapping in period_files.items():
        paths=[p for files in mapping.values() for p in files]
        # Select temporal extremes by partition label, not arbitrary path order.
        key=lambda p:(p.stem,p.parent.name)
        picks=sorted(set([min(paths,key=key),max(paths,key=key)]),key=key) if paths else []
        samples[period]=picks
        periods[period]=dict(securities_with_files=len(mapping),files=len(paths),
            explicit_sector_members_with_files=len(expected&set(mapping)),
            explicit_sector_members_without_files=len(expected-set(mapping)),
            earliest_partition_label=min((p.stem for p in paths),default=None),
            latest_partition_label=max((p.stem for p in paths),default=None))
    missing={c:tuple(p for p in PERIODS if c not in period_files[p]) for c in sorted(all_known)}
    complete={c for c,v in missing.items() if not v}
    return dict(explicit_sector_members=len(expected),local_security_count=len(local),
        known_union_count=len(all_known),local_eight_period_file_presence=len(complete&local),
        explicit_sector_eight_period_file_presence=len(complete&expected),
        explicit_sector_no_local_files=len(expected-local),
        explicit_sector_missing_any_period=len(expected-complete),
        progress_success_symbols=len(fetched),progress_before_target=sum(iso(d)<target for d in fetched.values()),
        progress_at_or_after_target=sum(iso(d)>=target for d in fetched.values()),
        progress_latest_asof=max(fetched.values(),default=None),
        cursor=state.get("cursor",{}).get(kind),anomalies=dict(anomalies),
        missing_example=[dict(symbol=c,missing_periods=list(missing[c])) for c in sorted(all_known) if missing[c]][:12],
        periods=periods),samples

def footer(path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    path=safe(path);before=path.stat()
    schema=pa.schema([("ts",pa.int64()),("symbol",pa.string()),
        *[(c,pa.float64()) for c in ("open","high","low","close","volume","amount")]])
    with pq.ParquetFile(path) as pf:
        if pf.schema_arrow!=schema:return dict(status="SCHEMA_MISMATCH")
        md=pf.metadata
        stats=[md.row_group(i).column(0).statistics for i in range(md.num_row_groups)]
        if not stats or any(s is None or not s.has_min_max for s in stats):
            result=dict(status="NO_TIMESTAMP_STATISTICS",rows=md.num_rows)
        else:
            lo=min(s.min for s in stats);hi=max(s.max for s in stats)
            need(type(lo) is int and type(hi) is int and 946684800000<=lo<=hi<=4102444800000,"TIMESTAMP")
            result=dict(status="FOOTER_TIMESTAMP_RANGE",rows=md.num_rows,
                first_date=datetime.fromtimestamp(lo/1000,UTC8).date().isoformat(),
                last_date=datetime.fromtimestamp(hi/1000,UTC8).date().isoformat())
    after=path.stat()
    need((before.st_size,before.st_mtime_ns)==(after.st_size,after.st_mtime_ns),"SHARD_CHANGED")
    return result

def run(root,module,target,footer_limit):
    root=safe(root);base=root if root.name.lower()=="allcycleastockdata" else safe(root/"AllCycleAStockData")
    need(base.is_dir(),"ROOT_MISSING")
    extra=safe(base/"qmt_extra")
    path=safe(Path(module)/"work"/"qmt_extra"/"progress.json")
    state,sha=progress(path,extra);members,sector=sector_members(extra,target)
    reports={};used=0
    for kind in KINDS:
        report,samples=inventory_kind(extra,kind,members[kind],state,target)
        for period,picks in samples.items():
            findings=[]
            for p in picks:
                if used>=footer_limit:break
                used+=1
                try:r=footer(p)
                except Exception as exc:r=dict(status="FOOTER_REVIEW_REQUIRED",error_type=type(exc).__name__)
                findings.append(dict(symbol=p.parent.name,partition=p.stem,**r))
            report["periods"][period]["bounded_footer_samples"]=findings
        reports[kind]=report
    _,after=progress(path,extra)
    result=dict(status="READONLY_ASSET_INVENTORY",target_day=target.isoformat(),
        sector_evidence=sector,progress_sha256=sha,progress_unchanged=sha==after,
        footer_files_checked=used,footer_limit=footer_limit,assets=reports,
        full_universe_certified=False,historical_completeness_certified=False,
        quote_units_certified=False,atomic_database_snapshot=False,qmt_calls=0,
        formal_files_written=False)
    print("ETF_INDEX_INVENTORY="+json.dumps(result,sort_keys=True,ensure_ascii=True),flush=True)
    return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--target-day",required=True)
    p.add_argument("--footer-limit",type=int,default=32)
    a=p.parse_args();need(0<=a.footer_limit<=32,"FOOTER_BUDGET")
    return run(a.root,a.module,iso(a.target_day),a.footer_limit)
if __name__=="__main__":sys.exit(main())
