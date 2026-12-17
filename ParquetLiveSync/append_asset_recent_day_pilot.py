#!/usr/bin/env python3
"""Append the 92 observed recent daily bars, preserving all old logical rows.

No QMT call. Old November shards pinned to first admission; December must
not exist before intent. Private exact backups and postimages allow replay.
"""
from __future__ import annotations
import argparse,hashlib,json,os,sys
from contextlib import ExitStack
from datetime import date,timedelta
from pathlib import Path
import close_asset_day_expansion as C
import admit_asset_native_day_pilot as D
import plan_asset_backfill as P
import asset_cache_private_stage as ST
import audit_etf_index_inventory as A
import expand_asset_day_cache as X

CLOSEOUT="b04e24f7d14befc5ab12285a0761f76b082175dfdfac76f25902e4d4d5c844b7"
DOWNLOAD="b0d1a07b7fd06a95daf2468e08ae259a0e4dced5313fc17a146ca76d0677c301"
PINS={"000300.SH":"c4a112b5f99fd6fbc9c549fb0e5da0b47d401ef4c1df3a777ba5e9da67cece02",
      "159915.SZ":"71102793887c1d7af293d4312dcdeb0f1421c5b486129da61f11e590686248b0",
      "399001.SZ":"f9270554e872d9b4ba830db9f61ca8e1fd480ee9eebafadab07b4d4cc232b5ff",
      "510300.SH":"14e2730b4d34e4bdda86b31e7e2052696b27838bf4dbd1b29f214597b073c6ea"}
FORMAT="asset_recent_day_exact_append_v1"
need=D.need

def digest(raw):return hashlib.sha256(raw).hexdigest()
def day(r):return A.datetime.fromtimestamp(r["ts"]/1000,A.UTC8).date()

def dates():
    return [C.START+timedelta(days=i) for i in range((C.END-C.START).days+1)
        if (C.START+timedelta(days=i)).weekday()<5]

def merge(old,fresh,code):
    ST.check_rows(old,code,date(2026,11,1),C.START)
    ST.check_rows(fresh,code,C.START,C.END)
    need([day(r) for r in fresh]==dates() and len(fresh)==24,"RECENT_EXACT_DATES")
    need(len({day(r) for r in old})==len(old) and all(day(r).weekday()<5 for r in old)
        and old[-1]==fresh[0],"RECENT_EXACT_OVERLAP")
    nov=old+[r for r in fresh[1:] if day(r).month==11]
    dec=[r for r in fresh[1:] if day(r).month==12]
    need(len(nov)+len(dec)-len(old)==23,"RECENT_APPEND_COUNT")
    return nov,dec

def replace(path,old,new):
    path=A.safe(path);part=A.safe(path.with_name(path.name+".recent-append-part"))
    raw=ST.read_bytes(path)
    if raw==new:
        need(not part.exists(),"RECENT_ORPHAN_PART");return
    need(raw==old,"RECENT_PREIMAGE_DRIFT")
    D.write_new(part,new)
    need(ST.read_bytes(path)==old,"RECENT_PREIMAGE_RACE")
    os.replace(part,path)
    need(ST.read_bytes(path)==new,"RECENT_READBACK")

def build(extra,out,folder,work,resume):
    manifest=D.json_read(out/D.DIR/"preview.json")
    need(P.sha(out/D.DIR/"preview.json")==X.PILOT and P.sha(out/"day-expansion-closeout.json")==CLOSEOUT
        and P.sha(folder/"download-intent.json")==DOWNLOAD,"RECENT_SOURCE_PIN")
    receipt=D.json_read(folder/"receipt.json")
    need(receipt["status"]=="PRIVATE_RECENT_DAY_DOWNLOAD_COMPLETE" and receipt["closeout_sha256"]==CLOSEOUT
        and receipt["download_intent_sha256"]==DOWNLOAD and receipt["history_download_calls"]==1
        and receipt["formal_files_written"] is False and set(receipt["records"])==set(PINS),"RECENT_SOURCE_SCOPE")
    source_intent=D.json_read(folder/"download-intent.json")
    need(set(source_intent["dat_preimages"])==set(PINS),"RECENT_DAT_SCOPE")
    for v in source_intent["dat_preimages"].values():
        need(P.sha(Path(v["backup"]))==v["sha256"],"RECENT_DAT_BACKUP_PIN")
    backups=A.safe(work/"backups");backups.mkdir(exist_ok=True)
    files=[];bodies={};original={}
    for kind,codes in C.ANCHORS.items():
        for code in codes:
            rec=receipt["records"][code];name=code+".parquet"
            need(rec["status"]=="NATIVE_RECENT_ROWS_STAGED" and rec["rows"]==23 and rec["target_reached"] is True
                and rec["sha256"]==PINS[code] and rec["file"]==name,"RECENT_STAGE_SCOPE")
            raw=ST.read_bytes(folder/name);need(digest(raw)==PINS[code],"RECENT_STAGE_PIN")
            fresh=ST.decode(raw).to_pylist()
            base=f"{kind}/day/{code}/";nov=base+"2026-11.parquet";dec=base+"2026-12.parquet"
            matches=[f for f in manifest["files"] if f["relative_path"]==nov]
            need(len(matches)==1,"RECENT_NOV_PIN")
            oldsha=matches[0]["sha256"];backup=A.safe(backups/(code+"-2026-11.parquet"))
            target=A.safe(extra/nov)
            if resume:
                old=ST.read_bytes(backup)
            else:
                old=ST.read_bytes(target)
            need(digest(old)==oldsha,"RECENT_NOV_PREIMAGE")
            D.write_new(backup,old)
            a,b=merge(ST.decode(old).to_pylist(),fresh,code)
            for rel,rows,pre in ((nov,a,oldsha),(dec,b,None)):
                body=D.render(rows);p=A.safe(extra/rel)
                if not resume:
                    need((pre is not None and P.sha(p)==pre) or (pre is None and not p.exists()),"RECENT_TARGET_PREVIEW")
                files.append(dict(relative_path=rel,old_sha256=pre,new_sha256=digest(body),rows=len(rows),
                    added=len(rows)-(matches[0]["rows"] if pre else 0)))
                bodies[rel]=body
            original[nov]=old
    need(len(files)==8 and sum(f["added"] for f in files)==92,"RECENT_TOTAL")
    return dict(format=FORMAT,closeout_sha256=CLOSEOUT,download_intent_sha256=DOWNLOAD,
        source_receipt_sha256=P.sha(folder/"receipt.json"),files=files,added=92,symbols=4,
        target=str(C.END),source_units_certified=False,historical_completeness_certified=False),bodies,original

def run(root,module,apply):
    if not D.allowed():print("ASSET_RECENT_APPEND_DEFERRED=DAILY_PRIORITY");return 75
    module=A.safe(module);extra,out=P.paths(root,module)
    folder=A.safe(out/"recent-day-pilot-20261216");work=A.safe(folder/"formal-append")
    sys.path.insert(0,str(module))
    import live_sync as LIVE
    from apply_financial_targeted_revisions import acquire_writer
    need(Path(LIVE.__file__).resolve()==module/"live_sync.py" and LIVE.WORK.resolve()==module/"work","RECENT_CANONICAL")
    with ExitStack() as stack:
        if not acquire_writer(stack,LIVE.exclusive_writer):
            print("ASSET_RECENT_APPEND_DEFERRED=WRITER_BUSY");return 75
        if not D.allowed():return 75
        work.mkdir(exist_ok=True)
        preview=work/"preview.json";intent=work/"apply-intent.json";receipt=work/"apply-receipt.json"
        resume=intent.exists();need(not resume or apply,"RECENT_APPLY_REPLAY")
        m,bodies,old=build(extra,out,folder,work,resume)
        P.write_once(preview,m);pin=P.sha(preview)
        stats=dict(preview_sha256=pin,added=m["added"],symbols=4,files=8,target=m["target"],qmt_calls=0)
        print("ASSET_RECENT_APPEND_PREVIEW="+json.dumps(stats,sort_keys=True),flush=True)
        if not apply:return 0
        if resume:need(D.json_read(intent)==dict(preview_sha256=pin),"RECENT_INTENT_PIN")
        # Preflight all 8 targets and scratch postimages before first write.
        for f in m["files"]:
            rel=f["relative_path"];p=A.safe(extra/rel);body=bodies[rel]
            part=A.safe(p.with_name(p.name+(".recent-append-part" if rel in old else ".day-first-part")))
            if p.exists():
                current=ST.read_bytes(p)
                need((rel in old and current==old[rel]) or (resume and current==body),"RECENT_FORMAL_DRIFT")
                if current==body:need(not part.exists(),"RECENT_ORPHAN")
            else:need(rel not in old,"RECENT_ORIGINAL_MISSING")
            if part.exists():need(resume and ST.read_bytes(part)==body,"RECENT_PART_DRIFT")
        if not D.allowed():return 75
        P.write_once(intent,dict(preview_sha256=pin))
        for f in m["files"]:
            if not D.allowed():
                print("ASSET_RECENT_APPEND_DEFERRED=EXACT_REPLAY");return 75
            rel=f["relative_path"];p=A.safe(extra/rel)
            if rel in old:replace(p,old[rel],bodies[rel])
            else:D.write_new(p,bodies[rel])
        need(all(P.sha(extra/f["relative_path"])==f["new_sha256"] for f in m["files"]),"RECENT_FINAL_SHA")
        result=dict(**stats,status="NATIVE_RECENT_DAY_APPENDED",old_rows_preserved=True,
            formal_files_written=True,source_units_certified=False,historical_completeness_certified=False,
            progress_modified=False,eight_period_completion_claim=False)
        P.write_once(receipt,result)
        print("ASSET_RECENT_APPEND_APPLY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.apply)
if __name__=="__main__":sys.exit(main())
