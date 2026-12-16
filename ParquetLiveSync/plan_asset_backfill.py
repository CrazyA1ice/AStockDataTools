#!/usr/bin/env python3
"""Plan the exact observed ETF/index backfill universe, then probe native cache.

Plan is offline and private. Probe is opt-in, bounded, read-only, and does not
download history. No assumption that the current sector subset is complete.
"""
from __future__ import annotations
import argparse,hashlib,json,re,subprocess,sys
from collections import Counter
from contextlib import ExitStack
from datetime import date,datetime,timedelta
from pathlib import Path

import audit_etf_index_inventory as A
import asset_cache_private_stage as ST

TARGET=date(2026,12,15)
FORMAT="asset_backfill_plan_20261215_v1"
FOLDER="asset-backfill-plan-20261215"
EXPECTED={"etf":1839,"index":610}
BASELINES={"etf":("158000.SZ","510300.SH","510500.SH","159915.SZ","159919.SZ","513100.SH"),
           "index":("000001.SH","000300.SH","000905.SH","000852.SH","399001.SZ","399006.SZ")}
API={"1min":"1m","5min":"5m","15min":"15m","30min":"30m","60min":"1h",
     "day":"1d","week":"1w","month":"1mon"}

def require(ok,reason):
    if not ok:raise ValueError("ASSET_PLAN_"+reason)

def sha(path):
    A.safe(path)
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def encode(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def write_once(path,value):
    A.safe(path);body=encode(value)
    if path.exists():
        require(path.is_file() and path.read_bytes()==body,"ARTIFACT_CHANGED")
        return
    with path.open("xb") as f:f.write(body)

def sample(kind,codes):
    codes=sorted(set(codes));require(bool(codes),"EMPTY_UNIVERSE")
    chosen=[c for c in BASELINES[kind] if c in codes]
    for i in (0,len(codes)//2,len(codes)-1):
        if len(chosen)>=6:break
        if codes[i] not in chosen:chosen.append(codes[i])
    for c in codes:
        if len(chosen)>=min(6,len(codes)):break
        if c not in chosen:chosen.append(c)
    return sorted(chosen)

def jobs(extra,kind,codes):
    result=[]
    for code in sorted(codes):
        present=[]
        for p in A.PERIODS:
            folder=A.safe(extra/kind/p/code)
            if folder.is_dir():
                files=[A.safe(f) for f in folder.glob("*.parquet")]
                if any(f.is_file() and A.SHARD.fullmatch(f.name) for f in files):present.append(p)
        missing=[p for p in A.PERIODS if p not in present]
        result.append(dict(symbol=code,periods_with_files=present,missing_periods=missing,
            classification=("NO_LOCAL_FILES" if len(missing)==8 else
                "PARTIAL_PERIOD_PRESENCE" if missing else "ALL_PERIOD_FILES_PRESENT_NOT_COMPLETENESS"),
            priority=("DAY_FIRST" if "day" in missing else "RECENCY_AND_HISTORY_REVIEW")))
    return result

def paths(root,module):
    base=A.safe(root)
    if base.name.lower()!="allcycleastockdata":base=A.safe(base/"AllCycleAStockData")
    require(base.is_dir(),"ROOT")
    extra=A.safe(base/"qmt_extra")
    out=A.safe(module/"work"/"qmt_extra"/FOLDER)
    return extra,out

def plan(root,module):
    extra,out=paths(root,module)
    folder=A.safe(extra/"sectors"/"snapshots")
    candidates=sorted(folder.glob(TARGET.isoformat()+"-*.parquet"))
    require(len(candidates)==1 and A.SNAP.fullmatch(candidates[0].name),"SECTOR_PIN_SCOPE")
    source=A.safe(candidates[0]);digest=sha(source)
    members,meta=A.sector_members(extra,TARGET)
    require(meta.get("asof")==TARGET.isoformat() and meta["status"]=="OBSERVED_EXPLICIT_SECTOR_SUBSET"
        and {k:len(v) for k,v in members.items()}==EXPECTED,"SECTOR_INVENTORY_CHANGED")
    require(sha(source)==digest,"SECTOR_CHANGED")
    # The plan records physical presence, not proof of valid rows or complete history.
    assets={k:jobs(extra,k,v) for k,v in members.items()}
    require(not any(set(x["periods_with_files"])&set(x["missing_periods"])
        for records in assets.values() for x in records),"PARTITION")
    doc=dict(format=FORMAT,target=TARGET.isoformat(),root=str(extra),
        sector_snapshot=str(source),sector_sha256=digest,assets=assets,
        samples={k:sample(k,v) for k,v in members.items()},
        universe_complete=False,history_download_authorized=False,formal_write_authorized=False)
    out.mkdir(exist_ok=True)
    path=out/"plan.json";write_once(path,doc)
    counts={k:dict(Counter(x["classification"] for x in v)) for k,v in assets.items()}
    print("ASSET_BACKFILL_PLAN="+json.dumps(dict(status="PRIVATE_PLAN_READY",plan_path=str(path),
        plan_sha256=sha(path),counts=counts,samples=doc["samples"],target=doc["target"],
        expected_sector_subset=EXPECTED,qmt_calls=0,history_download_authorized=False,
        formal_files_written=False),sort_keys=True),flush=True)
    return 0

def load_plan(extra,out,digest):
    path=out/"plan.json";require(re.fullmatch(r"[0-9a-f]{64}",digest) and sha(path)==digest,"PLAN_PIN")
    require(path.stat().st_size<=4*1024*1024,"PLAN_BUDGET")
    d=json.loads(path.read_text(encoding="utf-8"))
    require(d["format"]==FORMAT and d["target"]==TARGET.isoformat() and d["root"]==str(extra)
        and d["history_download_authorized"] is False and d["formal_write_authorized"] is False,"PLAN_SCOPE")
    require(sha(Path(d["sector_snapshot"]))==d["sector_sha256"],"SECTOR_PIN")
    require(set(d["assets"])==set(EXPECTED) and set(d["samples"])==set(EXPECTED),"ASSET_SCOPE")
    for k,n in EXPECTED.items():
        codes=[x["symbol"] for x in d["assets"][k]]
        require(len(codes)==n and codes==sorted(set(codes)) and all(A.CODE.fullmatch(c) for c in codes)
            and d["samples"][k]==sample(k,codes),"SAMPLE_SCOPE")
    return d

def summarize_frames(frames,codes,period,start,end,normalize,*,retained=None):
    require(type(frames) is dict and set(frames)<=set(codes),"RESPONSE_SCOPE")
    result={}
    for code in codes:
        try:
            rows=normalize(code,frames.get(code),since=start,until=end,period=period)
            if not rows:
                result[code]=dict(status="NO_OBSERVED_CACHE_ROWS",rows=0);continue
            days=Counter(datetime.fromtimestamp(r["ts"]/1000,A.UTC8).date().isoformat() for r in rows)
            result[code]=dict(status="NATIVE_ROWS_OBSERVED",rows=len(rows),
                first_date=min(days),last_date=max(days),observed_days=len(days))
            if period=="1min":
                result[code]["observed_rows_per_day"]=dict(Counter(str(n) for n in days.values()))
        except (ValueError,TypeError,KeyError,RuntimeError,OverflowError) as exc:
            result[code]=dict(status="NATIVE_VALIDATION_FAILED",error_type=type(exc).__name__)
            continue
        if retained is not None:retained[code]=rows
    return result

def windows(period):
    if period in ("day","week","month"):return date(2011,1,1),TARGET
    return TARGET-timedelta(days=9),TARGET

def worker(root,module,digest):
    from recheck_exact_open_conflicts import daily_priority_window
    require(not daily_priority_window(),"WORKER_DAILY_PRIORITY")
    extra,out=paths(root,module);doc=load_plan(extra,out,digest)
    require(json.loads((out/"probe-intent.json").read_text(encoding="utf-8"))==dict(plan_sha256=digest,authorized_action="CACHE_READ_ONLY",history_download_calls=0,formal_files_written=False) and not (out/"probe-worker-result.json").exists(),"WORKER_INTENT")
    sys.path.insert(0,str(module.resolve()))
    import qmt_extra_data as E
    from xtquant import xtdata
    require(Path(E.__file__).resolve()==module.resolve()/"qmt_extra_data.py","NORMALIZER_SCOPE")
    findings={};live={};calls=0;staged={}
    stage=ST.stage_folder(out,digest)
    require(not stage.exists(),"PRIVATE_STAGE_PREEXISTS")
    stage.mkdir()
    # Explicit current classification interfaces only; do not scan every
    # listed fund's instrument type during the initial bounded trial.
    for kind,labels in A.KINDS.items():
        known=set(x["symbol"] for x in doc["assets"][kind])
        found=set();statuses={}
        for label in labels:
            try:
                raw=xtdata.get_stock_list_in_sector(label);calls+=1
                require(isinstance(raw,(list,tuple)),"SECTOR_RESPONSE")
                values={c.upper() for c in raw if isinstance(c,str) and A.CODE.fullmatch(c.upper())}
                found.update(values);statuses[label]=len(values)
            except (ValueError,TypeError,RuntimeError,KeyError) as exc:
                statuses[label]=type(exc).__name__
        if kind=="etf" and hasattr(xtdata,"get_ETF_list"):
            try:
                raw=xtdata.get_ETF_list();calls+=1
                require(isinstance(raw,(list,tuple)),"ETF_LIST_RESPONSE")
                values={c.upper() for c in raw if isinstance(c,str) and A.CODE.fullmatch(c.upper())}
                found.update(values);statuses["get_ETF_list"]=len(values)
            except (ValueError,TypeError,RuntimeError,KeyError) as exc:
                statuses["get_ETF_list"]=type(exc).__name__
        live[kind]=dict(observed_explicit_count=len(found),snapshot_only=len(known-found),
            current_only=len(found-known),interfaces=statuses,universe_complete=False)
        findings[kind]={};staged[kind]={}
        codes=doc["samples"][kind]
        for period,api in API.items():
            require(not daily_priority_window(),"WORKER_DAILY_PRIORITY")
            start,end=windows(period);calls+=1;retained={}
            try:
                frames=xtdata.get_market_data_ex(field_list=["time","open","high","low","close","volume","amount"],
                    stock_list=codes,period=api,start_time=start.strftime("%Y%m%d"),
                    end_time=end.strftime("%Y%m%d"),count=-1,dividend_type="none",fill_data=False)
                review=summarize_frames(frames,codes,period,start,end,E._normalize_quote,retained=retained)
            except (ValueError,RuntimeError,KeyError,TypeError,OSError) as exc:
                review={c:dict(status="CACHE_QUERY_FAILED",error_type=type(exc).__name__) for c in codes};retained={}
            findings[kind][period]=dict(start=str(start),end=str(end),records=review)
            staged[kind][period]=ST.persist(stage,kind,period,codes,start,end,retained,review)
    write_once(out/"probe-worker-result.json",dict(status="BOUNDED_NATIVE_CACHE_PROBE",
        plan_sha256=digest,live_explicit_membership=live,findings=findings,
        qmt_calls_observed_lower_bound=calls,history_download_calls=0,formal_files_written=False,
        source_units_certified=False,historical_completeness_certified=False,
        private_stage_format=ST.FORMAT,private_stage=staged,private_stage_rows=sum(x["rows"] for v in staged.values() for x in v.values()),
        formal_admission_authorized=False))
    return 0

def probe(root,module,digest):
    from recheck_exact_open_conflicts import daily_priority_window
    from apply_financial_targeted_revisions import acquire_writer
    def allowed():
        now=datetime.now(A.UTC8)
        return not daily_priority_window(now) and not daily_priority_window(now+timedelta(minutes=5))
    if not allowed():print("ASSET_CACHE_PROBE_DEFERRED=DAILY_PRIORITY",flush=True);return 75
    extra,out=paths(root,module);load_plan(extra,out,digest)
    sys.path.insert(0,str(module.resolve()))
    import qmt_extra_data as E
    require(Path(E.__file__).resolve()==module.resolve()/"qmt_extra_data.py"
        and E.LIVE.WORK.resolve()==module.resolve()/"work","PRODUCTION_SCOPE")
    intent=out/"probe-intent.json";result=out/"probe-worker-result.json"
    with ExitStack() as stack:
        if not acquire_writer(stack,E.LIVE.exclusive_writer):
            print("ASSET_CACHE_PROBE_DEFERRED=WRITER_BUSY",flush=True);return 75
        if not allowed():print("ASSET_CACHE_PROBE_DEFERRED=DAILY_PRIORITY",flush=True);return 75
        if result.exists():
            d=json.loads(result.read_text(encoding="utf-8"))
            require(intent.is_file() and d["plan_sha256"]==digest and d["history_download_calls"]==0
                and d["formal_files_written"] is False,"RESULT_SCOPE")
            ST.validate_result(out,digest,d,load_plan(extra,out,digest)["samples"],windows)
            print("ASSET_CACHE_PROBE="+json.dumps(dict(d,reused=True,result_sha256=sha(result)),sort_keys=True),flush=True)
            return 0
        require(not intent.exists() and not ST.stage_folder(out,digest).exists(),"PREVIOUS_ATTEMPT_REVIEW_REQUIRED")
        write_once(intent,dict(plan_sha256=digest,authorized_action="CACHE_READ_ONLY",
            history_download_calls=0,formal_files_written=False))
        cmd=[sys.executable,"-u","-B","-c","import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from plan_asset_backfill import worker; sys.exit(worker(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4]))",str(Path(__file__).resolve().parent),str(root),str(module),digest]
        try:p=subprocess.run(cmd,timeout=180,check=False)
        except subprocess.TimeoutExpired:
            print("ASSET_CACHE_PROBE_INTERRUPTED=TIMEOUT_NO_RETRY",flush=True);return 3
        require(p.returncode==0 and result.is_file(),"WORKER_INCOMPLETE_NO_RETRY")
        d=json.loads(result.read_text(encoding="utf-8"))
        require(d.get("private_stage_format")==ST.FORMAT,"PRIVATE_STAGE_RESULT_REQUIRED")
        ST.validate_result(out,digest,d,load_plan(extra,out,digest)["samples"],windows)
        print("ASSET_CACHE_PROBE="+json.dumps(dict(d,reused=False,result_sha256=sha(result)),sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--mode",choices=("plan","probe"),default="plan")
    p.add_argument("--plan-sha256")
    a=p.parse_args()
    if a.mode=="plan":return plan(a.root,a.module)
    return probe(a.root,a.module,a.plan_sha256)
if __name__=="__main__":sys.exit(main())
