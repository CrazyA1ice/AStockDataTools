#!/usr/bin/env python3
"""Close the frozen cache expansion and prepare the first recent-day download.

The receipt census is metadata-only, not a repeat historical scan. Explicit
download mode is limited to four already-admitted anchors, one native 1d call
with exact DAT preimages, and private normalized rows. No formal overwrite.
"""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,sys
from collections import Counter
from contextlib import ExitStack
from datetime import date
from pathlib import Path
import expand_asset_day_cache as X
import admit_asset_native_day_pilot as D
import plan_asset_backfill as P
import asset_cache_private_stage as ST
import audit_etf_index_inventory as A

FORMAT="asset_day_expansion_closeout_v1"
START=date(2026,11,13)
END=date(2026,12,16)
ANCHORS={"etf":["159915.SZ","510300.SH"],"index":["000300.SH","399001.SZ"]}
DAT_LIMIT=64*1024*1024
need=D.need

def census(extra,out,plan):
    groups=X.cohorts(plan);need(len(groups)==92,"CLOSEOUT_COHORTS")
    status={k:Counter() for k in A.KINDS};residual={k:{} for k in A.KINDS}
    totals=Counter();pins={};seen=set()
    for i,group in enumerate(groups,1):
        folder=A.safe(out/"day-cache-expansion"/("batch-%03d"%i))
        p=folder/"preview.json";c=folder/"capture.json";r=folder/"apply-receipt.json"
        manifest=D.json_read(p);capture=D.json_read(c);receipt=D.json_read(r)
        base=X.identity(i,group)
        need(all(manifest.get(k)==v and capture.get(k)==v for k,v in base.items()),"CLOSEOUT_BATCH_SCOPE")
        ps=P.sha(p);cs=P.sha(c)
        need(manifest["capture_sha256"]==cs and receipt["capture_sha256"]==cs
            and receipt["preview_sha256"]==ps and D.json_read(folder/"apply-intent.json")==dict(preview_sha256=ps,capture_sha256=cs)
            and D.json_read(folder/"capture-intent.json")==base,"CLOSEOUT_LINKS")
        need(receipt["status"]=="NATIVE_DAY_BATCH_COMMITTED" and receipt["batch"]==i
            and receipt["selected"]==sum(map(len,group.values())) and receipt["total_batches"]==92
            and receipt["existing_files_overwritten"] is False and receipt["history_download_calls"]==0
            and receipt["progress_modified"] is False,"CLOSEOUT_RECEIPT")
        actual=Counter();paths=set()
        for f in manifest["files"]:
            rel=f["relative_path"];parts=rel.split("/")
            need(len(parts)==4 and parts[0] in group and parts[1]=="day" and parts[2] in group[parts[0]]
                and A.SHARD.fullmatch(parts[3]) and rel not in paths and type(f["rows"]) is int and f["rows"]>0
                and A.safe(extra/rel).is_file(),"CLOSEOUT_FORMAL_PATH")
            paths.add(rel);actual[(parts[0],parts[2])]+=f["rows"]
        for k,codes in group.items():
            s=manifest["statuses"][k]
            need(set(s)==set(codes) and set(capture["records"][k])==set(codes)
                and dict(Counter(s.values()))==receipt["status_counts"][k],"CLOSEOUT_STATUS_PARTITION")
            for code in codes:
                need((k,code) not in seen and s[code]==capture["records"][k][code]["status"],"CLOSEOUT_KEY")
                seen.add((k,code));status[k][s[code]]+=1
                if s[code]=="NATIVE_DAY_CANDIDATE":
                    need(actual[(k,code)]==capture["records"][k][code]["rows"]>0,"CLOSEOUT_NATIVE_ROWS")
                else:
                    need(not actual[(k,code)] and s[code] in {"DAY_FOLDER_NOT_EMPTY","NO_OBSERVED_CACHE_ROWS","NATIVE_VALIDATION_FAILED","CACHE_QUERY_FAILED"},"CLOSEOUT_RESIDUAL")
                    residual[k][code]=s[code]
        need(receipt["rows"]==manifest["rows"]==sum(actual.values())
            and receipt["symbols"]==manifest["candidate_symbols"]==len(actual.keys() & {(k,c) for k in group for c in group[k] if manifest["statuses"][k][c]=="NATIVE_DAY_CANDIDATE"})
            and receipt["files"]==len(paths) and receipt["qmt_cache_calls"]==capture["qmt_cache_calls"],"CLOSEOUT_COUNTS")
        for k in ("rows","symbols","files","selected","qmt_cache_calls"):totals[k]+=receipt[k]
        pins[str(i)]=dict(preview_sha256=ps,capture_sha256=cs,receipt_sha256=P.sha(r))
    need(len(seen)==totals["selected"]==2437,"CLOSEOUT_ALL_KEYS")
    return dict(format=FORMAT,plan_sha256=D.PLAN,completed_batches=92,
        expansion=dict(totals),status_counts={k:dict(v) for k,v in status.items()},
        residual=residual,batch_pins=pins,
        newly_committed_symbols=totals["symbols"]+10,newly_committed_rows=totals["rows"]+36510,
        newly_committed_files=totals["files"]+254,
        receipt_credited_day_coverage={k:status[k]["NATIVE_DAY_CANDIDATE"]+6 for k in A.KINDS},
        historical_completeness_certified=False,physical_full_sha_rescan=False,
        history_download_calls=0,formal_files_written=False)

def anchor_rows(extra,out):
    manifest=D.json_read(out/D.DIR/"preview.json")
    need(P.sha(out/D.DIR/"preview.json")==X.PILOT,"RECENT_PILOT_PIN")
    result={}
    for k,codes in ANCHORS.items():
        for code in codes:
            rel=f"{k}/day/{code}/2026-11.parquet"
            matches=[f for f in manifest["files"] if f["relative_path"]==rel]
            need(len(matches)==1,"RECENT_ANCHOR_SHARD")
            p=A.safe(extra/rel);raw=ST.read_bytes(p)
            need(hashlib.sha256(raw).hexdigest()==matches[0]["sha256"],"RECENT_ANCHOR_SHA")
            rows=ST.decode(raw).to_pylist()
            selected=[r for r in rows if A.datetime.fromtimestamp(r["ts"]/1000,A.UTC8).date()==START]
            need(len(selected)==1,"RECENT_ANCHOR_DATE")
            result[code]=selected[0]
    return result

def dat_preimages(datadir,folder,codes):
    """Use the documented local day DAT directory; preserve every matching byte."""
    datadir=A.safe(datadir);need(datadir.is_dir(),"DAT_ROOT")
    backups=A.safe(folder/"dat-preimages");backups.mkdir(exist_ok=True)
    result={}
    for code in codes:
        number,market=code.split(".");base=A.safe(datadir/market/"86400")
        need(base.is_dir(),"DAT_DAY_DIRECTORY")
        matches=[A.safe(p) for p in base.iterdir() if p.stem.lower() in (number.lower(),code.lower())]
        need(len(matches)==1 and matches[0].suffix.lower()==".dat" and matches[0].is_file(),"DAT_EXACT_MATCH")
        p=matches[0];before=p.stat();need(0<before.st_size<=DAT_LIMIT,"DAT_SIZE")
        raw=p.read_bytes();after=p.stat()
        need(len(raw)==before.st_size and after.st_size==before.st_size and after.st_mtime_ns==before.st_mtime_ns,"DAT_CHANGED")
        digest=hashlib.sha256(raw).hexdigest()
        # Use exclusive immutable backup and recheck source bytes.
        dest=A.safe(backups/(code+".dat"))
        if dest.exists():need(dest.read_bytes()==raw,"DAT_BACKUP_DRIFT")
        else:
            with dest.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        need(P.sha(dest)==digest and P.sha(p)==digest,"DAT_PREIMAGE_PIN")
        result[code]=dict(path=str(p),backup=str(dest),bytes=len(raw),sha256=digest)
    return result

def verify_sdk_datadir(xtdata,datadir):
    # Some QMT builds return bin.x64/../datadir. Resolve that spelling
    # before comparing to the strictly checked owner-supplied physical root.
    need(callable(getattr(xtdata,"get_data_dir",None)),"SDK_DAT_ROOT_MISMATCH")
    expected=A.safe(datadir)
    raw=Path(xtdata.get_data_dir())
    need(raw.is_absolute() and expected.is_dir() and raw.resolve(strict=True)==expected,
        "SDK_DAT_ROOT_MISMATCH")

def worker(root,module,datadir,closeout_sha):
    extra,out=P.paths(root,module);folder=A.safe(out/"recent-day-pilot-20261216")
    need(D.allowed() and P.sha(out/"day-expansion-closeout.json")==closeout_sha,"RECENT_CLOSEOUT_PIN")
    controls=anchor_rows(extra,out);codes=sorted(controls)
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    from xtquant import xtdata
    need(Path(E.__file__).resolve()==module/"qmt_extra_data.py","RECENT_NORMALIZER")
    verify_sdk_datadir(xtdata,datadir)
    need(callable(getattr(xtdata,"download_history_data2",None)),"DOWNLOAD_API")
    need(not (folder/"download-intent.json").exists(),"DOWNLOAD_NO_RETRY")
    pre=dat_preimages(datadir,folder,codes)
    need(D.allowed() and all(P.sha(Path(v["path"]))==v["sha256"] for v in pre.values()),"DOWNLOAD_PREIMAGE_CHANGED")
    intent=dict(closeout_sha256=closeout_sha,codes=codes,start=str(START),end=str(END),
        period="1d",dat_preimages=pre,explicit_cache_mutation=True,formal_files_written=False)
    P.write_once(folder/"download-intent.json",intent)
    # fsync the exclusive intent before calling the external cache mutator.
    with (folder/"download-intent.json").open("r+b") as f:os.fsync(f.fileno())
    xtdata.download_history_data2(codes,period="1d",start_time=START.strftime("%Y%m%d"),
        end_time=END.strftime("%Y%m%d"),callback=None,incrementally=False)
    frames=xtdata.get_market_data_ex(field_list=["time",*ST.FIELDS],stock_list=codes,period="1d",
        start_time=START.strftime("%Y%m%d"),end_time=END.strftime("%Y%m%d"),count=-1,dividend_type="none",fill_data=False)
    need(type(frames) is dict and set(frames)<=set(codes),"RECENT_RESPONSE")
    results={}
    for code in codes:
        try:
            rows=E._normalize_quote(code,frames.get(code),since=START,until=END,period="day")
            if not rows:
                results[code]={"status":"NO_ROWS_AFTER_DOWNLOAD"};continue
            ST.check_rows(rows,code,START,END)
            dates=[A.datetime.fromtimestamp(r["ts"]/1000,A.UTC8).date() for r in rows]
            need(len(set(dates))==len(rows) and all(d.weekday()<5 for d in dates),"RECENT_DATE_GRID")
            if dates[0]!=START or rows[0]!=controls[code]:
                results[code]={"status":"OVERLAP_NOT_EXACT","rows":len(rows)};continue
            new=rows[1:]
            if not new:
                results[code]={"status":"NO_NEW_ROWS"};continue
            raw=D.render(rows);p=A.safe(folder/(code+".parquet"));D.write_new(p,raw)
            results[code]=dict(status="NATIVE_RECENT_ROWS_STAGED",rows=len(new),first_date=str(dates[1]),
                last_date=str(dates[-1]),target_reached=dates[-1]==END,sha256=P.sha(p),file=p.name)
        except (ValueError,TypeError,KeyError,OverflowError,RuntimeError):
            results[code]={"status":"NATIVE_VALIDATION_FAILED"}
    post={c:P.sha(Path(v["path"])) for c,v in pre.items()}
    need(all(P.sha(Path(v["backup"]))==v["sha256"] for v in pre.values()),"DAT_BACKUP_CHANGED")
    report=dict(status="PRIVATE_RECENT_DAY_DOWNLOAD_COMPLETE",closeout_sha256=closeout_sha,
        download_intent_sha256=P.sha(folder/"download-intent.json"),history_download_calls=1,
        qmt_cache_read_calls=1,records=results,dat_post_sha256=post,
        source_units_certified=False,historical_completeness_certified=False,formal_files_written=False)
    P.write_once(folder/"receipt.json",report)
    print("ASSET_RECENT_DAY_PILOT="+json.dumps(report,sort_keys=True),flush=True)
    return 0

def closeout_paths(root,module):
    # X.paths returns a numbered BATCH directory, never the plan directory.
    extra,out=P.paths(root,module)
    checked_extra,batch_folder,_,total=X.paths(root,module,1)
    need(checked_extra==extra and batch_folder==A.safe(out/"day-cache-expansion"/"batch-001")
        and total==92,"CLOSEOUT_PATH_SCOPE")
    return extra,out,P.load_plan(extra,out,D.PLAN)

def run(root,module,datadir,download,allow_mutation):
    need(download==allow_mutation,"EXPLICIT_BOTH_FLAGS")
    if not D.allowed():print("ASSET_CLOSEOUT_DEFERRED=DAILY_PRIORITY");return 75
    module=A.safe(module);extra,out,plan=closeout_paths(root,module)
    sys.path.insert(0,str(module))
    import live_sync as LIVE
    from apply_financial_targeted_revisions import acquire_writer
    need(Path(LIVE.__file__).resolve()==module/"live_sync.py" and LIVE.WORK.resolve()==module/"work","CLOSEOUT_CANONICAL")
    with ExitStack() as stack:
        if not acquire_writer(stack,LIVE.exclusive_writer):
            print("ASSET_CLOSEOUT_DEFERRED=WRITER_BUSY");return 75
        if not D.allowed():print("ASSET_CLOSEOUT_DEFERRED=DAILY_PRIORITY");return 75
        path=A.safe(out/"day-expansion-closeout.json")
        if path.exists():
            report=D.json_read(path);need(report["format"]==FORMAT and report["plan_sha256"]==D.PLAN,"CLOSEOUT_EXISTING")
        else:
            report=census(extra,out,plan);P.write_once(path,report)
        digest=P.sha(path)
        print("ASSET_DAY_EXPANSION_CLOSEOUT="+json.dumps({**{k:v for k,v in report.items() if k not in ("residual","batch_pins")},"closeout_sha256":digest,"residual_counts":{k:len(v) for k,v in report["residual"].items()}},sort_keys=True),flush=True)
        if not download:return 0
        folder=A.safe(out/"recent-day-pilot-20261216");folder.mkdir(exist_ok=True)
        if (folder/"receipt.json").exists():
            r=D.json_read(folder/"receipt.json")
            need(r["closeout_sha256"]==digest and r["download_intent_sha256"]==P.sha(folder/"download-intent.json"),"RECENT_REPLAY")
            print("ASSET_RECENT_DAY_PILOT="+json.dumps(r,sort_keys=True),flush=True);return 0
        need(not (folder/"download-intent.json").exists(),"DOWNLOAD_NO_RETRY")
        if not D.allowed():return 75
        cmd=[sys.executable,"-u","-B","-c","import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); import close_asset_day_expansion as C; sys.exit(C.worker(Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]),sys.argv[5]))",str(Path(__file__).resolve().parent),str(root),str(module),str(datadir),digest]
        try:r=subprocess.run(cmd,timeout=240,check=False)
        except subprocess.TimeoutExpired:
            print("ASSET_RECENT_DAY_INTERRUPTED=TIMEOUT_NO_RETRY",flush=True);return 3
        return r.returncode

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--datadir",type=Path,default=Path(r"D:\software\JHQMT\datadir"))
    p.add_argument("--download",action="store_true");p.add_argument("--allow-qmt-cache-mutation",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.datadir,a.download,a.allow_qmt_cache_mutation)
if __name__=="__main__":sys.exit(main())
