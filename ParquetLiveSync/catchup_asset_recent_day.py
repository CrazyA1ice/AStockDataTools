#!/usr/bin/env python3
"""Bounded recent native ETF/index daily catchup, fixed through Dec16.

Cohorts derive from sealed closeout; no new history invention, no overwrite of
old logical rows. Explicit DAT cache mutation only, one download per cohort.
Each cohort seals its own original bytes, capture, preview and apply receipt.
"""
from __future__ import annotations
import argparse,json,os,subprocess,sys
from collections import Counter
from contextlib import ExitStack
from datetime import date,datetime,timedelta
from pathlib import Path
import append_asset_recent_day_pilot as R
import close_asset_day_expansion as C
import admit_asset_native_day_pilot as D
import audit_etf_index_inventory as A
import asset_cache_private_stage as ST
import plan_asset_backfill as P

FORMAT="asset_recent_day_catchup_20261216_v1"
PILOT_APPEND="2c4d1e9d07ea5642bdba1f729b96cf8de240eb3adc840a04e1a8ade65e5664d8"
SIZE=40
LOW=date(2026,11,1)
END=C.END
MONTHS=("2026-11","2026-12")
need=D.need

def cohorts(plan,closeout):
    residual=closeout["residual"]
    need(set(residual)==set(A.KINDS),"CATCHUP_RESIDUAL")
    selected=[]
    for kind in A.KINDS:
        all_codes={x["symbol"] for x in plan["assets"][kind]}
        need(set(residual[kind])<=all_codes and set(C.ANCHORS[kind])<=all_codes-residual[kind].keys(),"CATCHUP_MEMBERS")
        selected.extend((kind,c) for c in sorted(all_codes-set(residual[kind])-set(C.ANCHORS[kind])))
    need(len(selected)==len({c for _,c in selected})==2301,"CATCHUP_UNIQUE_SCOPE")
    return [[list(x) for x in selected[i:i+SIZE]] for i in range(0,len(selected),SIZE)]

DAILY_FORMAT="asset_native_day_increment_v1"
LAST_PREVIEW="0ddb9479bb7922a83452a9ce162f79bccc6f82cb6124c246cd266528fae9b3c9"
LAST_CAPTURE="1ce01042a1f8d6a1a3b67d5451ef198562e50858d90634ee81fe3e625cc4fc98"

def target_months(target):
    previous=target.replace(day=1)-timedelta(days=1)
    return (previous.strftime("%Y-%m"),target.strftime("%Y-%m"))

def check_target(target,now=None):
    now=now or datetime.now(A.UTC8)
    need(type(target) is date and END<target<=now.date() and target.weekday()<5,"DAILY_TARGET_SCOPE")
    need(target<now.date() or (now.hour,now.minute)>=(20,5),"DAILY_TARGET_NOT_CLOSED")

def daily_cohorts(plan,closeout):
    residual=closeout["residual"]
    need(set(residual)==set(A.KINDS),"DAILY_RESIDUAL_SCOPE")
    selected=[]
    for kind in A.KINDS:
        all_codes={x["symbol"] for x in plan["assets"][kind]}
        need(set(residual[kind])<=all_codes,"DAILY_RESIDUAL_MEMBERS")
        selected.extend((kind,c) for c in sorted(all_codes-set(residual[kind])))
    need(len(selected)==len({c for _,c in selected})==2305,"DAILY_UNIQUE_SCOPE")
    return [[list(x) for x in selected[i:i+SIZE]] for i in range(0,len(selected),SIZE)]

def verify_prior_catchup(out):
    # Verify completed receipt scope, not a new QMT capture or history scan.
    folder=out/"recent-day-catchup-20261216"
    totals=Counter()
    for i in range(1,59):
        batch=A.safe(folder/("batch-%03d"%i))
        r=D.json_read(batch/"apply-receipt.json")
        need(r["status"]=="NATIVE_RECENT_BATCH_COMMITTED" and r["batch"]==i
            and r["target"]==str(END) and r["total_batches"]==58
            and r["old_rows_preserved"] is True and r["progress_modified"] is False
            and r["preview_sha256"]==P.sha(batch/"preview.json")
            and r["capture_sha256"]==P.sha(batch/"capture.json"),"DAILY_PRIOR_RECEIPT")
        for k in ("selected","symbols","added","files","target_reached","candidate_with_missing_weekdays"):
            totals[k]+=r[k]
        if i==58:need(r["preview_sha256"]==LAST_PREVIEW and r["capture_sha256"]==LAST_CAPTURE,"DAILY_LAST_PIN")
    need(dict(totals)==dict(selected=2301,symbols=2300,added=52869,files=4599,
        target_reached=2297,candidate_with_missing_weekdays=3),"DAILY_PRIOR_TOTALS")

def scope(root,module,batch,target=None):
    extra,out=P.paths(root,module);plan=P.load_plan(extra,out,D.PLAN)
    path=out/"day-expansion-closeout.json";need(P.sha(path)==R.CLOSEOUT,"CATCHUP_CLOSEOUT_PIN")
    close=D.json_read(path)
    pilot=out/"recent-day-pilot-20261216"/"formal-append"
    need(P.sha(pilot/"preview.json")==PILOT_APPEND,"CATCHUP_PILOT_PREVIEW")
    r=D.json_read(pilot/"apply-receipt.json")
    need(r["status"]=="NATIVE_RECENT_DAY_APPENDED" and r["preview_sha256"]==PILOT_APPEND
        and r["added"]==92 and r["old_rows_preserved"] is True,"CATCHUP_PILOT_RECEIPT")
    if target is None:
        groups=cohorts(plan,close);end=END;fmt=FORMAT;name="recent-day-catchup-20261216"
    else:
        check_target(target);verify_prior_catchup(out)
        groups=daily_cohorts(plan,close);end=target;fmt=DAILY_FORMAT;name="day-increment-"+target.strftime("%Y%m%d")
    need(1<=batch<=len(groups),"CATCHUP_BATCH")
    folder=A.safe(out/name/("batch-%03d"%batch))
    base=dict(format=fmt,closeout_sha256=R.CLOSEOUT,pilot_append_sha256=PILOT_APPEND,
        batch=batch,total_batches=len(groups),cohort=groups[batch-1],target=str(end))
    return extra,folder,base

def validate_month(rows,code,month):
    y,m=map(int,month.split("-"))
    start=date(y,m,1);end=(date(y+1,1,1) if m==12 else date(y,m+1,1))-timedelta(days=1)
    ST.check_rows(rows,code,start,end)
    days=[R.day(r) for r in rows]
    need(len(days)==len(set(days)) and all(d.weekday()<5 for d in days),"CATCHUP_OLD_DATES")

def prepare_old(extra,folder,kind,code,*,end=END,window=MONTHS):
    target=A.safe(extra/kind/"day"/code)
    if not target.is_dir():return None,"NO_LOCAL_DAY_FOLDER"
    names=[p.name for p in target.iterdir()]
    if any(not A.SHARD.fullmatch(n) for n in names) or any(m[:4]+".parquet" in names for m in window):
        return None,"DAY_LAYOUT_REVIEW"
    months={};old=[]
    for month in window:
        p=A.safe(target/(month+".parquet"))
        if not p.exists():continue
        raw=ST.read_bytes(p);rows=ST.decode(raw).to_pylist()
        validate_month(rows,code,month)
        name=code+"-"+month+".parquet"
        D.write_new(folder/"old"/name,raw)
        months[month]=dict(file=name,sha256=R.digest(raw),rows=len(rows))
        old.extend(rows)
    if not old:return None,"OLDER_THAN_RECENT_WINDOW"
    last=R.day(old[-1])
    if last>=end:
        return None,"AT_OR_AFTER_TARGET" if any(R.day(r)==end for r in old) else "TARGET_INTERNAL_GAP_REVIEW"
    return dict(months=months,last_date=str(last)),None

def dat_index(datadir,codes):
    result={c:[] for c in codes}
    for market in sorted({c.split(".")[1] for c in codes}):
        base=A.safe(datadir/market/"86400")
        if not base.is_dir():continue
        stems={}
        for code in codes:
            if code.endswith("."+market):
                stems[code[:6].lower()]=code;stems[code.lower()]=code
        for p in base.iterdir():
            code=stems.get(p.stem.lower())
            if code:result[code].append(p)
    return result

def preserve_dat(folder,code,matches):
    need(len(matches)==1,"CATCHUP_DAT_MATCH")
    p=A.safe(matches[0]);need(p.is_file() and p.suffix.lower()==".dat","CATCHUP_DAT_FILE")
    before=p.stat();need(0<before.st_size<=C.DAT_LIMIT,"CATCHUP_DAT_SIZE")
    raw=p.read_bytes();after=p.stat()
    need(len(raw)==before.st_size==after.st_size and before.st_mtime_ns==after.st_mtime_ns,"CATCHUP_DAT_CHANGED")
    sha=R.digest(raw);dest=A.safe(folder/"dat-preimages"/(code+".dat"))
    if dest.exists():need(dest.read_bytes()==raw,"CATCHUP_DAT_BACKUP_DRIFT")
    else:
        with dest.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    need(P.sha(dest)==sha and P.sha(p)==sha,"CATCHUP_DAT_PIN")
    return dict(path=str(p),backup=str(dest),sha256=sha,bytes=len(raw))

def read_old(folder,code,control,*,window=MONTHS):
    old={}
    for month,v in control["months"].items():
        need(month in window and v["file"]==code+"-"+month+".parquet","CATCHUP_OLD_NAME")
        raw=ST.read_bytes(folder/"old"/v["file"]);need(R.digest(raw)==v["sha256"],"CATCHUP_OLD_PIN")
        rows=ST.decode(raw).to_pylist();validate_month(rows,code,month)
        need(len(rows)==v["rows"],"CATCHUP_OLD_COUNT");old[month]=(raw,rows)
    joined=[r for m in window if m in old for r in old[m][1]]
    need(joined and str(R.day(joined[-1]))==control["last_date"],"CATCHUP_LAST_PIN")
    return old,joined[-1]

def merge(old,anchor,fresh,code,*,end=END,window=MONTHS):
    last=R.day(anchor)
    ST.check_rows(fresh,code,last,end)
    observed=[R.day(r) for r in fresh]
    need(len(set(observed))==len(observed) and all(d.weekday()<5 for d in observed),"CATCHUP_FRESH_DATES")
    need(fresh[0]==anchor,"CATCHUP_OVERLAP")
    new=fresh[1:];parts={}
    for m in window:
        rows=[r for r in new if str(R.day(r))[:7]==m]
        if rows:
            combined=(old[m][1] if m in old else [])+rows
            validate_month(combined,code,m);parts[m]=(combined,len(rows))
    missing=[str(last+timedelta(days=i)) for i in range(1,(end-last).days+1)
        if (last+timedelta(days=i)).weekday()<5 and last+timedelta(days=i) not in observed]
    return parts,missing

def capture(root,module,datadir,batch,target=None):
    extra,folder,base=scope(root,module,batch,target)
    end=date.fromisoformat(base["target"]);window=target_months(end)
    need(D.allowed() and D.json_read(folder/"capture-intent.json")==base
        and not (folder/"capture.json").exists(),"CATCHUP_CAPTURE_INTENT")
    for n in ("old","native","dat-preimages"):
        A.safe(folder/n).mkdir()
    controls={};records={}
    for kind,code in base["cohort"]:
        try:control,reason=prepare_old(extra,folder,kind,code,end=end,window=window)
        except (ValueError,TypeError,KeyError,RuntimeError,OverflowError):control,reason=None,"OLD_VALIDATION_FAILED"
        if control:controls[code]=control
        else:records[code]={"status":reason}
    calls=0;pre={};post={}
    if controls:
        sys.path.insert(0,str(module))
        import qmt_extra_data as E
        from xtquant import xtdata
        need(Path(E.__file__).resolve()==module/"qmt_extra_data.py","CATCHUP_NORMALIZER")
        C.verify_sdk_datadir(xtdata,datadir)
        idx=dat_index(A.safe(datadir),controls)
        for code in sorted(controls):
            try:pre[code]=preserve_dat(folder,code,idx[code])
            except (ValueError,OSError):records[code]={"status":"DAT_PREIMAGE_UNAVAILABLE"}
        codes=sorted(pre)
        if codes:
            start=min(date.fromisoformat(controls[c]["last_date"]) for c in codes)
            need(D.allowed() and all(P.sha(Path(v["path"]))==v["sha256"] for v in pre.values()),"CATCHUP_DOWNLOAD_PREIMAGE")
            intent=dict(**base,codes=codes,start=str(start),period="1d",dat_preimages=pre,
                explicit_cache_mutation=True,formal_files_written=False)
            P.write_once(folder/"download-intent.json",intent)
            with (folder/"download-intent.json").open("r+b") as f:os.fsync(f.fileno())
            xtdata.download_history_data2(codes,period="1d",start_time=start.strftime("%Y%m%d"),
                end_time=end.strftime("%Y%m%d"),callback=None,incrementally=False)
            calls=1
            frames=xtdata.get_market_data_ex(field_list=["time",*ST.FIELDS],stock_list=codes,
                period="1d",start_time=start.strftime("%Y%m%d"),end_time=end.strftime("%Y%m%d"),
                count=-1,dividend_type="none",fill_data=False)
            need(type(frames) is dict and set(frames)<=set(codes),"CATCHUP_RESPONSE")
            for code in codes:
                try:
                    old,anchor=read_old(folder,code,controls[code],window=window)
                    rows=E._normalize_quote(code,frames.get(code),since=R.day(anchor),until=end,period="day")
                    if not rows:
                        records[code]={"status":"NO_ROWS_AFTER_DOWNLOAD"};continue
                    if rows[0]!=anchor:
                        records[code]={"status":"OVERLAP_NOT_EXACT"};continue
                    parts,missing=merge(old,anchor,rows,code,end=end,window=window)
                    if not parts:
                        records[code]={"status":"NO_NEW_ROWS","missing_weekdays":missing};continue
                    raw=D.render(rows);name=code+".parquet";D.write_new(folder/"native"/name,raw)
                    records[code]=dict(status="NATIVE_RECENT_CANDIDATE",file=name,sha256=R.digest(raw),
                        added=len(rows)-1,last_date=str(R.day(rows[-1])),missing_weekdays=missing)
                except (ValueError,TypeError,KeyError,RuntimeError,OverflowError):
                    records[code]={"status":"NATIVE_VALIDATION_FAILED"}
            post={c:P.sha(Path(v["path"])) if Path(v["path"]).is_file() else None for c,v in pre.items()}
            need(all(P.sha(Path(v["backup"]))==v["sha256"] for v in pre.values()),"CATCHUP_DAT_BACKUP")
    need(set(records)=={c for _,c in base["cohort"]},"CATCHUP_RECORD_PARTITION")
    P.write_once(folder/"capture.json",dict(**base,controls=controls,records=records,
        download_calls=calls,cache_read_calls=calls,dat_post_sha256=post,
        download_intent_sha256=P.sha(folder/"download-intent.json") if calls else None,
        formal_files_written=False))
    return 0

def build(extra,folder,base):
    end=date.fromisoformat(base["target"]);window=target_months(end)
    doc=D.json_read(folder/"capture.json")
    need(all(doc.get(k)==v for k,v in base.items()) and doc["formal_files_written"] is False,"CATCHUP_CAPTURE_SCOPE")
    need(set(doc["records"])=={c for _,c in base["cohort"]},"CATCHUP_RECORDS")
    need(doc["download_calls"] in (0,1) and doc["cache_read_calls"]==doc["download_calls"],"CATCHUP_CALLS")
    pre={}
    if doc["download_calls"]:
        p=folder/"download-intent.json";need(P.sha(p)==doc["download_intent_sha256"],"CATCHUP_DOWNLOAD_PIN")
        intent=D.json_read(p);need(all(intent.get(k)==v for k,v in base.items()) and intent["explicit_cache_mutation"] is True,"CATCHUP_DOWNLOAD_SCOPE")
        pre=intent["dat_preimages"];need(set(pre)==set(intent["codes"])==set(doc["dat_post_sha256"]),"CATCHUP_DAT_SCOPE")
        for v in pre.values():need(P.sha(Path(v["backup"]))==v["sha256"],"CATCHUP_DAT_BACKUP_PIN")
    else:need(not (folder/"download-intent.json").exists() and doc["download_intent_sha256"] is None,"CATCHUP_NO_DOWNLOAD")
    files=[];bodies={};olds={};names=set()
    for kind,code in base["cohort"]:
        r=doc["records"][code]
        if r["status"]!="NATIVE_RECENT_CANDIDATE":continue
        need(code in pre and r["file"]==code+".parquet","CATCHUP_SOURCE_NAME")
        names.add(r["file"]);raw=ST.read_bytes(folder/"native"/r["file"])
        need(R.digest(raw)==r["sha256"],"CATCHUP_NATIVE_PIN")
        old,anchor=read_old(folder,code,doc["controls"][code],window=window)
        fresh=ST.decode(raw).to_pylist();parts,missing=merge(old,anchor,fresh,code,end=end,window=window)
        need(parts and len(fresh)-1==r["added"] and missing==r["missing_weekdays"]
            and str(R.day(fresh[-1]))==r["last_date"],"CATCHUP_SOURCE_PARITY")
        for month,(rows,added) in parts.items():
            rel=f"{kind}/day/{code}/{month}.parquet";body=D.render(rows)
            before=old[month][0] if month in old else None
            files.append(dict(relative_path=rel,old_sha256=R.digest(before) if before is not None else None,
                new_sha256=R.digest(body),added=added))
            bodies[rel]=body;olds[rel]=before
        # Even a nonmodified overlap shard must remain pinned until admission.
        for month,(raw,_) in old.items():
            rel=f"{kind}/day/{code}/{month}.parquet"
            if rel not in olds:olds[rel]=raw
    need({p.name for p in (folder/"native").iterdir()}==names,"CATCHUP_NATIVE_SET")
    m=dict(**base,capture_sha256=P.sha(folder/"capture.json"),files=files,
        added=sum(f["added"] for f in files),symbols=len(names),records=doc["records"],
        download_calls=doc["download_calls"],cache_read_calls=doc["cache_read_calls"],
        source_units_certified=False,historical_completeness_certified=False)
    return m,bodies,olds

def apply_batch(root,module,datadir,batch,target=None):
    if not D.allowed():print("ASSET_CATCHUP_DEFERRED=DAILY_PRIORITY");return 75
    module=A.safe(module);extra,folder,base=scope(root,module,batch,target)
    end=date.fromisoformat(base["target"])
    sys.path.insert(0,str(module))
    import live_sync as LIVE
    from apply_financial_targeted_revisions import acquire_writer
    need(Path(LIVE.__file__).resolve()==module/"live_sync.py" and LIVE.WORK.resolve()==module/"work","CATCHUP_CANONICAL")
    with ExitStack() as stack:
        if not acquire_writer(stack,LIVE.exclusive_writer):
            print("ASSET_CATCHUP_DEFERRED=WRITER_BUSY");return 75
        if not D.allowed():return 75
        folder.mkdir(parents=True,exist_ok=True)
        receipt=folder/"apply-receipt.json";preview=folder/"preview.json";intent=folder/"apply-intent.json"
        if receipt.exists():
            r=D.json_read(receipt)
            need(r["status"]=="NATIVE_RECENT_BATCH_COMMITTED" and r["batch"]==batch
                and r["target"]==str(end) and r["preview_sha256"]==P.sha(preview) and r["capture_sha256"]==P.sha(folder/"capture.json"),"CATCHUP_REPLAY")
            print("ASSET_CATCHUP_BATCH="+json.dumps(dict(r,reused=True),sort_keys=True),flush=True);return 0
        if not (folder/"capture.json").exists():
            need(not any(folder.iterdir()),"CATCHUP_INTERRUPTED_NO_AUTOMATIC_DOWNLOAD")
            P.write_once(folder/"capture-intent.json",base)
            cmd=[sys.executable,"-u","-B","-c","import sys; from pathlib import Path; from datetime import date; sys.path.insert(0,sys.argv[1]); import catchup_asset_recent_day as T; sys.exit(T.capture(Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]),int(sys.argv[5]),date.fromisoformat(sys.argv[6]) if sys.argv[6] else None))",str(Path(__file__).resolve().parent),str(root),str(module),str(datadir),str(batch),str(target) if target else ""]
            try:p=subprocess.run(cmd,timeout=300,check=False)
            except subprocess.TimeoutExpired:
                print("ASSET_CATCHUP_INTERRUPTED=TIMEOUT_NO_RETRY",flush=True);return 3
            need(p.returncode==0 and (folder/"capture.json").is_file(),"CATCHUP_CAPTURE_FAILED_NO_RETRY")
        need(D.json_read(folder/"capture-intent.json")==base,"CATCHUP_CAPTURE_INTENT")
        m,bodies,olds=build(extra,folder,base)
        P.write_once(preview,m);pin=P.sha(preview)
        resume=intent.exists()
        if resume:need(D.json_read(intent)==dict(preview_sha256=pin),"CATCHUP_APPLY_INTENT")
        for rel,old in olds.items():
            p=A.safe(extra/rel);new=bodies.get(rel)
            if old is None:
                need(not p.exists() or (resume and ST.read_bytes(p)==new),"CATCHUP_NEW_TARGET_DRIFT")
            else:
                need(p.is_file(),"CATCHUP_OLD_MISSING")
                raw=ST.read_bytes(p);need(raw==old or (resume and new is not None and raw==new),"CATCHUP_OLD_TARGET_DRIFT")
            if new is not None:
                part=A.safe(p.with_name(p.name+(".recent-append-part" if old is not None else ".day-first-part")))
                if part.exists():need(resume and ST.read_bytes(part)==new and (not p.exists() or ST.read_bytes(p)!=new),"CATCHUP_PART_DRIFT")
        if not D.allowed():return 75
        P.write_once(intent,dict(preview_sha256=pin))
        for f in m["files"]:
            if not D.allowed():
                print("ASSET_CATCHUP_DEFERRED=EXACT_REPLAY");return 75
            rel=f["relative_path"];p=A.safe(extra/rel)
            if olds[rel] is None:D.write_new(p,bodies[rel])
            else:R.replace(p,olds[rel],bodies[rel])
        need(all(P.sha(extra/f["relative_path"])==f["new_sha256"] for f in m["files"]),"CATCHUP_READBACK")
        records=m["records"]
        result=dict(status="NATIVE_RECENT_BATCH_COMMITTED",batch=batch,total_batches=base["total_batches"],
            selected=len(base["cohort"]),symbols=m["symbols"],added=m["added"],files=len(m["files"]),
            target=str(end),target_reached=sum(r["status"]=="AT_OR_AFTER_TARGET" or
                (r["status"]=="NATIVE_RECENT_CANDIDATE" and r["last_date"]==str(end)) for r in records.values()),
            candidate_with_missing_weekdays=sum(r["status"]=="NATIVE_RECENT_CANDIDATE" and bool(r["missing_weekdays"]) for r in records.values()),
            status_counts=dict(Counter(r["status"] for r in records.values())),preview_sha256=pin,
            capture_sha256=m["capture_sha256"],download_calls=m["download_calls"],cache_read_calls=m["cache_read_calls"],
            old_rows_preserved=True,progress_modified=False,formal_files_written=bool(m["files"]),
            historical_completeness_certified=False,source_units_certified=False)
        P.write_once(receipt,result)
        print("ASSET_CATCHUP_BATCH="+json.dumps(result,sort_keys=True),flush=True);return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--datadir",type=Path,required=True);p.add_argument("--batch",type=int,required=True)
    p.add_argument("--target",type=date.fromisoformat,help="Explicit completed trading-date candidate; omit to replay Dec16 historical catchup")
    p.add_argument("--download",action="store_true");p.add_argument("--allow-qmt-cache-mutation",action="store_true")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args();need(a.download and a.allow_qmt_cache_mutation and a.apply,"CATCHUP_EXPLICIT_FLAGS")
    return apply_batch(a.root,a.module,a.datadir,a.batch,a.target)
if __name__=="__main__":sys.exit(main())
