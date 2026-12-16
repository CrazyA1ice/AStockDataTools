#!/usr/bin/env python3
"""First ETF/index day-only admission from the exact retained native-cache pilot.

Only previously empty day folders of the frozen cohort may be populated.
No overwrite, no download, no eight-period progress or completeness claim.
Preview is private; apply requires the exact preview SHA and canonical lock.
"""
from __future__ import annotations
import argparse,hashlib,json,math,os,re,sys
from collections import Counter,defaultdict
from contextlib import ExitStack
from datetime import datetime,timedelta
from pathlib import Path

import audit_etf_index_inventory as A
import asset_cache_private_stage as ST
import plan_asset_backfill as P

PLAN="e42ad0dccde492cfba9a3cceea9372a7a7149796ae64e2f44f79897895491b0d"
FORMAT="asset_native_day_first_admission_v1"
DIR="day-first-pilot"
FIELDS=ST.FIELDS

def need(ok,reason):
    if not ok:raise ValueError("ASSET_DAY_FIRST_"+reason)

def canonical_sha(doc):
    return hashlib.sha256(P.encode(doc)).hexdigest()

def json_read(path):
    raw=ST.read_bytes(path)
    return json.loads(raw.decode("utf-8"))

def allowed():
    from recheck_exact_open_conflicts import daily_priority_window
    now=datetime.now(A.UTC8)
    return not daily_priority_window(now) and not daily_priority_window(now+timedelta(minutes=10))

def partition_days(rows,code):
    """Native labels preserved; only unique daily dates and valid prices admitted."""
    ST.check_rows(rows,code,P.windows("day")[0],P.TARGET)
    by_partition=defaultdict(list);days=set()
    for r in rows:
        d=datetime.fromtimestamp(r["ts"]/1000,A.UTC8).date()
        need(d.weekday()<5 and d not in days,"DUPLICATE_OR_NONWEEKDAY_DATE")
        days.add(d)
        o,h,l,c=(r[x] for x in ("open","high","low","close"))
        def within(a,b):return abs(a-b)<=4*max(math.ulp(a),math.ulp(b))
        need(min(o,h,l,c)>0 and (l<=min(o,c) or within(l,min(o,c)))
            and (h>=max(o,c) or within(h,max(o,c))) and (l<=h or within(l,h)),"PRICE_ENVELOPE")
        key=d.strftime("%Y-%m") if d.year==P.TARGET.year else str(d.year)
        by_partition[key].append(r)
    return dict(sorted(by_partition.items()))

def source_rows(out,probe,kind):
    ref=probe["private_stage"][kind]["day"]
    if ref["filename"] is None:return {}
    raw=ST.read_bytes(ST.stage_folder(out,PLAN)/ST.filename(kind,"day"))
    need(hashlib.sha256(raw).hexdigest()==ref["sha256"],"SOURCE_PIN")
    rows=defaultdict(list)
    for r in ST.decode(raw).to_pylist():
        s=r["symbol"];rows[s[2:]+"."+s[:2]].append(r)
    need({c:len(v) for c,v in rows.items()}==ref["symbol_rows"],"SOURCE_ROWS")
    return rows

def render(rows):
    import pyarrow as pa
    import pyarrow.parquet as pq
    t=pa.Table.from_pylist(rows,schema=ST.schema())
    sink=pa.BufferOutputStream();pq.write_table(t,sink,compression="zstd")
    raw=sink.getvalue().to_pybytes()
    need(ST.decode(raw).equals(t),"PARQUET_ROUNDTRIP")
    return raw

def write_new(path,raw):
    """Create without overwriting existing destination; retain exact resumable scratch."""
    path=A.safe(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    A.safe(path)
    part=A.safe(path.with_name(path.name+".day-first-part"))
    if path.exists():
        need(ST.read_bytes(path)==raw and not part.exists(),"TARGET_DRIFT")
        return
    if part.exists():need(ST.read_bytes(part)==raw,"PART_DRIFT")
    else:
        with part.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    # Atomic same-filesystem creation which fails if the target already exists.
    # On Windows os.rename does not replace; on POSIX link is exclusive.
    if os.name=="nt":part.rename(path)
    else:
        os.link(part,path);part.unlink()
    need(ST.read_bytes(path)==raw,"TARGET_READBACK")

def build(extra,out,plan,probe,*,resume=None):
    """Compute all postimages before any formal write."""
    descriptors=[];bodies={};statuses={}
    allowed_existing={x["relative_path"] for x in resume["files"]} if resume else set()
    for kind in A.KINDS:
        statuses[kind]={};raw=source_rows(out,probe,kind)
        jobs={x["symbol"]:x for x in plan["assets"][kind]}
        for code in plan["samples"][kind]:
            folder=A.safe(extra/kind/"day"/code)
            if jobs[code]["classification"]!="NO_LOCAL_FILES":
                statuses[kind][code]="EXISTING_BASELINE_NOT_TARGETED";continue
            if code not in raw:
                statuses[kind][code]=probe["findings"][kind]["day"]["records"][code]["status"];continue
            try:parts=partition_days(raw[code],code)
            except ValueError:
                statuses[kind][code]="DAY_SEMANTICS_REVIEW_REQUIRED";continue
            existing={p.relative_to(extra).as_posix() for p in folder.iterdir()} if folder.exists() else set()
            permitted={x for x in allowed_existing if x.startswith(kind+"/day/"+code+"/")}
            expected_paths={f"{kind}/day/{code}/{k}.parquet" for k in parts}
            permitted_parts={x+".day-first-part" for x in permitted}
            if existing-(permitted|permitted_parts):
                statuses[kind][code]="DAY_FOLDER_NOT_EMPTY";continue
            if resume:need(expected_paths==permitted,"RESUME_SCOPE")
            statuses[kind][code]="NATIVE_DAY_CANDIDATE"
            for key,rows in parts.items():
                rel=f"{kind}/day/{code}/{key}.parquet"
                body=render(rows)
                descriptors.append(dict(kind=kind,symbol=code,relative_path=rel,
                    rows=len(rows),sha256=hashlib.sha256(body).hexdigest(),
                    first_date=datetime.fromtimestamp(rows[0]["ts"]/1000,A.UTC8).date().isoformat(),
                    last_date=datetime.fromtimestamp(rows[-1]["ts"]/1000,A.UTC8).date().isoformat()))
                bodies[rel]=body
    return descriptors,bodies,statuses

def run(root,module,probe_sha,apply_sha=None):
    if not allowed():print("ASSET_DAY_FIRST_DEFERRED=DAILY_PRIORITY",flush=True);return 75
    module=A.safe(module)
    extra,out=P.paths(root,module)
    sys.path.insert(0,str(module))
    import live_sync as LIVE
    from apply_financial_targeted_revisions import acquire_writer
    need(Path(LIVE.__file__).resolve()==module/"live_sync.py" and LIVE.WORK.resolve()==module/"work","CANONICAL_SCOPE")
    with ExitStack() as stack:
        if not acquire_writer(stack,LIVE.exclusive_writer):
            print("ASSET_DAY_FIRST_DEFERRED=WRITER_BUSY",flush=True);return 75
        if not allowed():print("ASSET_DAY_FIRST_DEFERRED=DAILY_PRIORITY",flush=True);return 75
        plan=P.load_plan(extra,out,PLAN)
        path=A.safe(out/"probe-worker-result.json")
        if not path.is_file():
            print("ASSET_DAY_FIRST_DEFERRED=PROBE_NOT_COMPLETE",flush=True);return 75
        need(isinstance(probe_sha,str) and re.fullmatch(r"[0-9a-f]{64}",probe_sha)
            and P.sha(path)==probe_sha,"PROBE_PIN")
        probe=json_read(path)
        need(ST.validate_result(out,PLAN,probe,plan["samples"],P.windows),"PRIVATE_STAGE_REQUIRED")
        target=A.safe(out/DIR);target.mkdir(exist_ok=True)
        manifest_path=A.safe(target/"preview.json")
        intent=A.safe(target/"apply-intent.json");receipt=A.safe(target/"apply-receipt.json")
        resume=None
        if apply_sha is not None:
            need(re.fullmatch(r"[0-9a-f]{64}",apply_sha) and P.sha(manifest_path)==apply_sha,"PREVIEW_PIN")
            resume=json_read(manifest_path)
            need(resume["format"]==FORMAT and resume["probe_sha256"]==probe_sha
                and resume["plan_sha256"]==PLAN and resume["root"]==str(extra),"PREVIEW_SCOPE")
            # Existing output is only a resumable postimage after an explicit apply intent.
            if not intent.exists():resume_for_build=None
            else:
                need(json_read(intent)==dict(preview_sha256=apply_sha,probe_sha256=probe_sha),"INTENT_PIN")
                resume_for_build=resume
        else:
            need(not intent.exists() and not receipt.exists(),"USE_PINNED_APPLY_REPLAY")
            resume_for_build=None
        files,bodies,statuses=build(extra,out,plan,probe,resume=resume_for_build)
        manifest=dict(format=FORMAT,root=str(extra),plan_sha256=PLAN,probe_sha256=probe_sha,
            target_day=str(P.TARGET),files=files,statuses=statuses,rows=sum(x["rows"] for x in files),
            candidate_symbols=sum(v=="NATIVE_DAY_CANDIDATE" for group in statuses.values() for v in group.values()),
            native_unadjusted_source=True,source_units_certified=False,historical_completeness_certified=False,
            eight_period_completion_claim=False,progress_will_be_modified=False,qmt_calls=0)
        need(P.sha(path)==probe_sha,"PROBE_CHANGED")
        if apply_sha is None:
            P.write_once(manifest_path,manifest)
            print("ASSET_DAY_FIRST_PREVIEW="+json.dumps(dict(status="PRIVATE_DAY_PREVIEW_READY",
                preview_sha256=P.sha(manifest_path),files=len(files),rows=manifest["rows"],
                candidate_symbols=manifest["candidate_symbols"],statuses=statuses,
                formal_files_written=False,qmt_calls=0),sort_keys=True),flush=True)
            return 0
        need(manifest==resume and canonical_sha(manifest)==apply_sha,"POSTIMAGE_CHANGED")
        # Validate EVERY target (including resumable exact outputs) first.
        for f in files:
            rel=f["relative_path"];p=A.safe(extra/rel);part=A.safe(p.with_name(p.name+".day-first-part"))
            if p.exists():need(ST.read_bytes(p)==bodies[rel] and not part.exists(),"FORMAL_TARGET_DRIFT")
            elif part.exists():need(ST.read_bytes(part)==bodies[rel],"FORMAL_PART_DRIFT")
        need(allowed(),"PRIORITY_BEFORE_APPLY")
        if not files:
            print("ASSET_DAY_FIRST_APPLY=NO_CANDIDATES",flush=True);return 0
        P.write_once(intent,dict(preview_sha256=apply_sha,probe_sha256=probe_sha))
        for f in files:
            if not allowed():
                print("ASSET_DAY_FIRST_DEFERRED=PRIORITY_RESUME_EXACT_INTENT",flush=True);return 75
            rel=f["relative_path"];write_new(extra/rel,bodies[rel])
        need(all(P.sha(extra/f["relative_path"])==f["sha256"] for f in files),"FORMAL_READBACK")
        result=dict(format=FORMAT,status="NATIVE_DAY_FILES_COMMITTED",preview_sha256=apply_sha,
            probe_sha256=probe_sha,files=len(files),rows=manifest["rows"],
            candidate_symbols=manifest["candidate_symbols"],formal_day_files_present=True,
            existing_files_overwritten=False,progress_modified=False,eight_period_completion_claim=False,
            source_units_certified=False,historical_completeness_certified=False,qmt_calls=0)
        P.write_once(receipt,result)
        print("ASSET_DAY_FIRST_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--probe-sha256",required=True);p.add_argument("--apply-preview-sha256")
    a=p.parse_args();return run(a.root,a.module,a.probe_sha256,a.apply_preview_sha256)
if __name__=="__main__":sys.exit(main())
