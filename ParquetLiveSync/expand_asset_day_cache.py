#!/usr/bin/env python3
"""Day-first expansion: bounded batches over the frozen observed universe.

Read existing QMT cache only. Each numbered cohort has one capture attempt,
private per-symbol native rows, a pinned admission preview, and create-only
formal files. No download, existing file overwrite, or eight-cycle credit.
"""
from __future__ import annotations
import argparse,hashlib,json,re,subprocess,sys
from contextlib import ExitStack
from pathlib import Path
import audit_etf_index_inventory as A
import plan_asset_backfill as P
import asset_cache_private_stage as ST
import admit_asset_native_day_pilot as D

FORMAT="asset_day_cache_expansion_v1"
PROBE="49030751c92c9ff0fecb15388a883e66b9fb150a8590b2ffe428f41f197698c7"
PILOT="6333356fa1039b920821508710812b48e39145c6b47dd934e64b8c26bdad785e"
SIZE=20
MAX_ROWS_PER_SYMBOL=6000
need=D.need

def cohorts(plan):
    groups={}
    for k in A.KINDS:
        groups[k]=[x["symbol"] for x in plan["assets"][k]
            if x["classification"]=="NO_LOCAL_FILES" and x["symbol"] not in plan["samples"][k]]
        need(groups[k]==sorted(set(groups[k])) and all(A.CODE.fullmatch(c) for c in groups[k]),"EXPANSION_COHORT")
    return [{k:v[i:i+SIZE] for k,v in groups.items()}
        for i in range(0,max(map(len,groups.values())),SIZE)]

def paths(root,module,batch):
    extra,out=P.paths(root,module)
    plan=P.load_plan(extra,out,D.PLAN)
    groups=cohorts(plan)
    need(type(batch) is int and 1<=batch<=len(groups),"EXPANSION_BATCH")
    # Only expand after the actual first day pilot is sealed.
    need(P.sha(out/"probe-worker-result.json")==PROBE
        and P.sha(out/D.DIR/"preview.json")==PILOT,"EXPANSION_PILOT_PIN")
    r=D.json_read(out/D.DIR/"apply-receipt.json")
    need(r["status"]=="NATIVE_DAY_FILES_COMMITTED" and r["preview_sha256"]==PILOT
        and r["probe_sha256"]==PROBE and r["candidate_symbols"]==10 and r["rows"]==36510
        and r["files"]==254 and r["existing_files_overwritten"] is False,"EXPANSION_PILOT_RECEIPT")
    folder=A.safe(out/"day-cache-expansion"/("batch-%03d"%batch))
    return extra,folder,groups[batch-1],len(groups)

def identity(batch,group):
    return dict(format=FORMAT,plan_sha256=D.PLAN,pilot_preview_sha256=PILOT,
        batch=batch,cohort=group,start="2011-01-01",end=str(P.TARGET),
        history_download_calls=0,source_units_certified=False)

def capture(root,module,batch):
    extra,folder,group,_=paths(root,module,batch)
    base=identity(batch,group)
    need(D.allowed() and D.json_read(folder/"capture-intent.json")==base
        and not (folder/"capture.json").exists(),"CAPTURE_SCOPE")
    rawdir=A.safe(folder/"native");need(not rawdir.exists(),"CAPTURE_ORPHAN");rawdir.mkdir()
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    from xtquant import xtdata
    need(Path(E.__file__).resolve()==module/"qmt_extra_data.py","CAPTURE_NORMALIZER")
    start,end=P.windows("day");records={};calls=0
    for kind,codes in group.items():
        need(D.allowed(),"CAPTURE_PRIORITY")
        records[kind]={}
        selected=[]
        for code in codes:
            target=A.safe(extra/kind/"day"/code)
            if target.exists() and (not target.is_dir() or any(target.iterdir())):
                records[kind][code]={"status":"DAY_FOLDER_NOT_EMPTY"}
            else:selected.append(code)
        if not selected:continue
        calls+=1
        try:
            frames=xtdata.get_market_data_ex(field_list=["time",*ST.FIELDS],stock_list=selected,
                period="1d",start_time=start.strftime("%Y%m%d"),end_time=end.strftime("%Y%m%d"),
                count=-1,dividend_type="none",fill_data=False)
            need(type(frames) is dict and set(frames)<=set(selected),"CAPTURE_RESPONSE")
        except (ValueError,TypeError,RuntimeError,KeyError,OSError) as exc:
            for code in selected:records[kind][code]=dict(status="CACHE_QUERY_FAILED",error_type=type(exc).__name__)
            continue
        for code in selected:
            try:
                frame=frames.get(code)
                need(frame is None or len(frame)<=MAX_ROWS_PER_SYMBOL,"CAPTURE_ROW_LIMIT")
                rows=E._normalize_quote(code,frame,until=end,since=start,period="day")
                if not rows:
                    records[kind][code]={"status":"NO_OBSERVED_CACHE_ROWS"};continue
                need(len(rows)<=MAX_ROWS_PER_SYMBOL,"CAPTURE_ROW_LIMIT")
                D.partition_days(rows,code)
            except (ValueError,TypeError,RuntimeError,KeyError,OverflowError) as exc:
                records[kind][code]=dict(status="NATIVE_VALIDATION_FAILED",error_type=type(exc).__name__);continue
            raw=D.render(rows);name=kind+"-"+code+".parquet"
            D.write_new(rawdir/name,raw)
            records[kind][code]=dict(status="NATIVE_DAY_CANDIDATE",file=name,
                sha256=hashlib.sha256(raw).hexdigest(),rows=len(rows))
    P.write_once(folder/"capture.json",dict(**base,records=records,qmt_cache_calls=calls,
        formal_files_written=False,historical_completeness_certified=False))
    return 0

def make_preview(extra,folder,base,doc,resume=False):
    need(all(doc.get(k)==v for k,v in base.items()) and doc["formal_files_written"] is False
        and doc["historical_completeness_certified"] is False,"CAPTURE_PIN")
    records=doc["records"];need(set(records)==set(base["cohort"]),"CAPTURE_KINDS")
    files=[];bodies={};expected_native=set();statuses={}
    for kind,codes in base["cohort"].items():
        need(set(records[kind])==set(codes),"CAPTURE_KEYS")
        statuses[kind]={}
        for code in codes:
            rec=records[kind][code];status=rec["status"];statuses[kind][code]=status
            if status!="NATIVE_DAY_CANDIDATE":
                need(status in {"DAY_FOLDER_NOT_EMPTY","NO_OBSERVED_CACHE_ROWS","NATIVE_VALIDATION_FAILED","CACHE_QUERY_FAILED"},"CAPTURE_STATUS")
                continue
            name=kind+"-"+code+".parquet";need(rec["file"]==name,"NATIVE_NAME")
            expected_native.add(name)
            raw=ST.read_bytes(folder/"native"/name)
            need(hashlib.sha256(raw).hexdigest()==rec["sha256"],"NATIVE_PIN")
            rows=ST.decode(raw).to_pylist()
            need(0<len(rows)==rec["rows"]<=MAX_ROWS_PER_SYMBOL,"NATIVE_ROWS")
            parts=D.partition_days(rows,code)
            target=A.safe(extra/kind/"day"/code)
            names={k+".parquet" for k in parts}
            existing={p.name for p in target.iterdir()} if target.exists() else set()
            # On resume only exact postimages or their scratch names are permitted.
            permitted=names|{n+".day-first-part" for n in names} if resume else set()
            need(not existing-permitted,"DAY_TARGET_NOT_EMPTY")
            for k,rs in parts.items():
                rel=f"{kind}/day/{code}/{k}.parquet";body=D.render(rs)
                files.append(dict(relative_path=rel,rows=len(rs),sha256=hashlib.sha256(body).hexdigest()))
                bodies[rel]=body
    need({p.name for p in A.safe(folder/"native").iterdir()}==expected_native,"NATIVE_ARTIFACT_SET")
    manifest=dict(**base,files=files,statuses=statuses,rows=sum(f["rows"] for f in files),
        candidate_symbols=sum(s=="NATIVE_DAY_CANDIDATE" for group in statuses.values() for s in group.values()),
        capture_sha256=P.sha(folder/"capture.json"),native_unadjusted_source=True,
        historical_completeness_certified=False,progress_modified=False)
    return manifest,bodies

def run(root,module,batch,apply):
    if not D.allowed():print("ASSET_DAY_BATCH_DEFERRED=DAILY_PRIORITY");return 75
    module=A.safe(module);extra,folder,group,total=paths(root,module,batch)
    sys.path.insert(0,str(module))
    import live_sync as LIVE
    from apply_financial_targeted_revisions import acquire_writer
    need(Path(LIVE.__file__).resolve()==module/"live_sync.py" and LIVE.WORK.resolve()==module/"work","EXPANSION_CANONICAL")
    with ExitStack() as stack:
        if not acquire_writer(stack,LIVE.exclusive_writer):
            print("ASSET_DAY_BATCH_DEFERRED=WRITER_BUSY");return 75
        if not D.allowed():print("ASSET_DAY_BATCH_DEFERRED=DAILY_PRIORITY");return 75
        folder.mkdir(parents=True,exist_ok=True)
        base=identity(batch,group)
        capture_path=A.safe(folder/"capture.json");cap_intent=A.safe(folder/"capture-intent.json")
        preview=A.safe(folder/"preview.json");intent=A.safe(folder/"apply-intent.json");receipt=A.safe(folder/"apply-receipt.json")
        if not capture_path.exists():
            need(not any(folder.iterdir()),"CAPTURE_INTERRUPTED_NO_RETRY")
            P.write_once(cap_intent,base)
            cmd=[sys.executable,"-u","-B","-c","import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import expand_asset_day_cache as X; sys.exit(X.capture(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4])))",str(Path(__file__).resolve().parent),str(root),str(module),str(batch)]
            try:r=subprocess.run(cmd,timeout=180,check=False)
            except subprocess.TimeoutExpired:
                print("ASSET_DAY_BATCH_INTERRUPTED=TIMEOUT_NO_RETRY");return 3
            need(r.returncode==0 and capture_path.is_file(),"CAPTURE_FAILED_NO_RETRY")
        need(D.json_read(cap_intent)==base,"CAPTURE_INTENT")
        doc=D.json_read(capture_path);cap_sha=P.sha(capture_path)
        if intent.exists():need(apply and preview.is_file(),"APPLY_REPLAY_REQUIRED")
        manifest,bodies=make_preview(extra,folder,base,doc,resume=intent.exists())
        need(manifest["capture_sha256"]==cap_sha,"CAPTURE_CHANGED")
        P.write_once(preview,manifest);digest=P.sha(preview)
        stats=dict(batch=batch,total_batches=total,selected=sum(map(len,group.values())),
            symbols=manifest["candidate_symbols"],rows=manifest["rows"],files=len(manifest["files"]),
            status_counts={k:dict(__import__("collections").Counter(v.values())) for k,v in manifest["statuses"].items()},
            preview_sha256=digest,capture_sha256=cap_sha,qmt_cache_calls=doc["qmt_cache_calls"],
            history_download_calls=0,historical_completeness_certified=False,source_units_certified=False)
        print("ASSET_DAY_BATCH_PREVIEW="+json.dumps(stats,sort_keys=True),flush=True)
        if not apply:return 0
        if not D.allowed():print("ASSET_DAY_BATCH_DEFERRED=DAILY_PRIORITY");return 75
        # Entire bounded batch preflight before first create; no old file replacement.
        for f in manifest["files"]:
            rel=f["relative_path"];p=A.safe(extra/rel);part=A.safe(p.with_name(p.name+".day-first-part"))
            if p.exists():need(intent.exists() and ST.read_bytes(p)==bodies[rel] and not part.exists(),"TARGET_DRIFT")
            elif part.exists():need(intent.exists() and ST.read_bytes(part)==bodies[rel],"PART_DRIFT")
        P.write_once(intent,dict(preview_sha256=digest,capture_sha256=cap_sha))
        for f in manifest["files"]:
            if not D.allowed():print("ASSET_DAY_BATCH_DEFERRED=EXACT_APPLY_REPLAY");return 75
            rel=f["relative_path"];D.write_new(extra/rel,bodies[rel])
        need(all(P.sha(extra/f["relative_path"])==f["sha256"] for f in manifest["files"]),"FORMAL_READBACK")
        result=dict(**stats,status="NATIVE_DAY_BATCH_COMMITTED",formal_files_written=bool(manifest["files"]),
            existing_files_overwritten=False,progress_modified=False,eight_period_completion_claim=False)
        P.write_once(receipt,result)
        print("ASSET_DAY_BATCH_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--batch",type=int,required=True);p.add_argument("--apply",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.batch,a.apply)
if __name__=="__main__":sys.exit(main())
