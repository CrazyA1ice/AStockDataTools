"""Opt-in, incremental research factor overlay; never rewrite purchased factors.

Called only after an existing QMT adjustment snapshot is saved. The caller
holds the existing writer lock. No QMT downloads, no second scheduled task.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import date, datetime
from functools import lru_cache
import argparse
import json
import math
from pathlib import Path
import pyarrow.parquet as pq
import local_layout as L
import market_month_storage as S

NAME="adjustment-factor-overlay.json"
FORMAT="qmt_adjustment_factor_overlay_v1"
CUTOFF=date(2026,9,30)
START=date(2024,1,1)
READY="POST_CUTOFF_CANDIDATE_OVERLAP_MATCHED"

def require(ok,msg):
    if not ok:raise ValueError(msg)

def positive(v):
    return type(v) in (int,float) and math.isfinite(v) and v>0

def safe(p):
    p=Path(p)
    require(not any(x.is_symlink() for x in (p,*p.parents)),"OVERLAY_LINK")
    return p

def load(p):
    p=safe(p)
    require(p.is_file() and p.stat().st_size<=64*1024*1024,"OVERLAY_FILE")
    return json.loads(p.read_text(encoding="utf-8-sig"))

@lru_cache(maxsize=2)
def factor_history(path,digest):
    p=safe(path)
    require(L.hash_file(p)==digest,"OVERLAY_FACTOR_PIN")
    with pq.ParquetFile(p) as pf:
        require(set(pf.schema_arrow.names)=={"symbol","d","hfq_factor"}
                and 0<pf.metadata.num_rows<=200000,"OVERLAY_FACTOR_SCHEMA")
        rows=pf.read().to_pylist()
    factors=defaultdict(dict)
    for r in rows:
        s=L.normal_symbol(r["symbol"]);d=r["d"];v=r["hfq_factor"]
        if not s.startswith(("SH","SZ")):continue
        require(type(d) is date and d<=CUTOFF and positive(v) and d not in factors[s],"OVERLAY_FACTOR_ROW")
        factors[s][d]=v
    require(L.hash_file(p)==digest,"OVERLAY_FACTOR_CHANGED")
    return dict(factors)

def parse_events(rows,s,asof):
    out={}
    for r in rows:
        require(L.normal_symbol(r["symbol"])==s and r["item"]=="divid_factors"
                and str(r["asof"])==str(asof),"OVERLAY_EVENT_IDENTITY")
        x=json.loads(r["payload_json"]);t=x["_index"]
        require(type(t) is str and len(t)==8 and t.isascii() and t.isdigit(),"OVERLAY_EVENT_DATE")
        d=date.fromisoformat(t[:4]+"-"+t[4:6]+"-"+t[6:])
        stamp=x["time"]
        require(positive(stamp) and int(stamp)==stamp and datetime.fromtimestamp(stamp/1000,L.UTC8).date()==d
                and d<=asof and positive(x["dr"]) and d not in out,"OVERLAY_EVENT_VALUE")
        out[d]=x["dr"]
    return out

def candidate_chain(factors,events,asof):
    """Same overlap gate as the accepted increment pilot; retain only ratios."""
    require(asof>=CUTOFF,"OVERLAY_ASOF")
    future=sorted(d for d in events if d>CUTOFF)
    if not factors:return {"status":"NO_PURCHASED_BASE","candidates":[]}
    if not future:return {"status":"NO_POST_CUTOFF_EVENT_IN_SNAPSHOT","candidates":[]}
    ordered=sorted(factors);prev=None;controls=0;conflicts=[]
    for d in ordered:
        v=factors[d]
        if prev is None:
            ok=v==1 and d not in events
        else:
            ratio=v/factors[prev];interval=[k for k in events if prev<k<=d]
            if d in events:
                ok=len(interval)==1 and abs(ratio/events[d]-1)<=.001
                if ok and d>=START:controls+=1
            else:ok=ratio==1 and not interval
        if d>=START and not ok:conflicts.append(str(d))
        prev=d
    missing=[str(d) for d in sorted(events) if START<=d<=CUTOFF and d not in factors]
    r={"candidates":[],"recent_matched_events":controls,"recent_factor_conflicts":conflicts,"recent_qmt_only_dates":missing}
    if conflicts or missing:return {**r,"status":"RECENT_OVERLAP_CONFLICT"}
    if not controls:return {**r,"status":"NO_RECENT_MATCHED_EVENT_CONTROL"}
    v=factors[ordered[-1]]
    for d in future:
        dr=events[d];before=v;v*=dr
        require(positive(v),"OVERLAY_FACTOR_OVERFLOW")
        r["candidates"].append({"day":str(d),"previous_factor":before,"dr":dr,
                                  "hfq_factor":v,"formal_admission":False})
    return {**r,"status":READY}

def compact(r):
    return {"status":r["status"],"snapshot_asof":r.get("snapshot_asof"),
            "snapshot_sha256":r.get("sha256"),"candidates":[
              {"day":c["day"],"previous_factor":c["previous_factor"],"dr":c["dr"],
               "hfq_factor":c["candidate_hfq_factor"],"formal_admission":False}
              for c in r.get("candidates",[])]}

def seed(base,workspace,package,manifest_pin,report):
    dest=safe(Path(workspace)/NAME);require(not dest.exists(),"OVERLAY_ALREADY_INITIALIZED")
    package=safe(package);mp=safe(package/"manifest.json")
    require(L.hash_file(mp)==manifest_pin,"OVERLAY_MANIFEST_PIN")
    m=load(mp);require(m["format"]=="backtest_adjustment_increment_package_v1"
            and m["formal_admission"] is False and m["cutoff"]==str(CUTOFF),"OVERLAY_MANIFEST")
    for name in ("increment-candidates.parquet","quarantined-events.json"):
        require(L.hash_file(safe(package/name))==m["files"][name],"OVERLAY_PACKAGE_PIN")
    require(L.hash_file(safe(report))==m["input_report_sha256"],"OVERLAY_REPORT_PIN")
    doc=load(report);digest=m["purchased_factor_sha256"]
    require(doc["format"]=="backtest_adjustment_increment_candidate_v1"
            and doc["factor_sha256"]==digest,"OVERLAY_REPORT")
    path=safe(Path(base)/"复权因子"/"all.parquet")
    factors=factor_history(str(path),digest)
    require(set(doc["results"])==set(factors),"OVERLAY_SEED_SCOPE")
    entries={s:compact(r) for s,r in doc["results"].items()}
    expected=[(s,c["day"],c["hfq_factor"],c["previous_factor"],c["dr"],r["snapshot_asof"],r["snapshot_sha256"])
              for s,r in sorted(entries.items()) for c in r["candidates"]]
    with pq.ParquetFile(package/"increment-candidates.parquet") as pf:
        require(pf.metadata.num_rows==m["candidate_rows"]<=200000,"OVERLAY_PACKAGE_ROWS")
        rows=pf.read().to_pylist()
    require(all(r["formal_admission"] is False for r in rows),"OVERLAY_PACKAGE_ADMISSION")
    actual=[(r["symbol"],str(r["d"]),r["hfq_factor"],r["previous_factor"],r["dr"],
             str(r["snapshot_asof"]),r["snapshot_sha256"]) for r in rows]
    require(expected==actual,"OVERLAY_PACKAGE_RECONCILE")
    state={"format":FORMAT,"root":str(Path(base).resolve()),"cutoff":str(CUTOFF),
           "purchased_factor_sha256":digest,"seed_manifest_sha256":manifest_pin,
           "seed_package":str(package.resolve()),"entries":entries,
           "formal_admission":False,"event_coverage_certified":False,"historical_pit_certified":False}
    S._save(dest,state)
    return {"status":"SEEDED","symbols":len(entries),"candidate_rows":len(rows),
            "state":str(dest),"state_sha256":L.hash_file(dest),"formal_admission":False}

def transition(old,new):
    """Do not silently drop/revise previously emitted candidates or accept older data."""
    if old.get("snapshot_asof") and new["snapshot_asof"]<old["snapshot_asof"]:
        return old,"OLDER_SNAPSHOT_IGNORED"
    if old.get("snapshot_asof")==new["snapshot_asof"] and old.get("snapshot_sha256")!=new["snapshot_sha256"]:
        return {**old,"status":"SAME_DAY_SNAPSHOT_CONFLICT","previous_candidates":old.get("previous_candidates",old.get("candidates",[])),"candidates":[]},"SAME_DAY_SNAPSHOT_CONFLICT"
    if old.get("snapshot_asof")==new["snapshot_asof"] and old.get("snapshot_sha256")==new["snapshot_sha256"]:
        return old,"UNCHANGED"
    previous=old.get("previous_candidates",old.get("candidates",[]))
    latest={r["day"]:r for r in new["candidates"]}
    if any(latest.get(r["day"])!=r for r in previous):
        return {**new,"status":"PRIOR_CANDIDATE_CHANGED_OR_MISSING","previous_candidates":previous,"candidates":[]},"PRIOR_CANDIDATE_CHANGED_OR_MISSING"
    return new,new["status"]

def refresh(extra,workspace,code,today,snapshot):
    """Only called from the existing adjustment writer, with its lock held."""
    dest=safe(Path(workspace)/NAME)
    if not dest.exists():return {"status":"NOT_ENABLED"}
    state=load(dest);base=Path(extra).parent
    require(state["format"]==FORMAT and state["root"]==str(base.resolve())
            and state["cutoff"]==str(CUTOFF) and state["formal_admission"] is False,"OVERLAY_STATE")
    s=L.normal_symbol(code)
    if not s.startswith(("SH","SZ")):return {"status":"HISTORICAL_IDENTITY_NOT_CERTIFIED"}
    path=safe(base/"复权因子"/"all.parquet");digest=state["purchased_factor_sha256"]
    require(L.hash_file(path)==digest,"OVERLAY_FACTOR_PIN")
    history=factor_history(str(path),digest)
    if snapshot is None:
        result={"status":"EMPTY_SNAPSHOT_UNKNOWN","candidates":[]};h=None
    else:
        p=safe(snapshot)
        require(p.resolve().is_relative_to((Path(extra)/"adjustments"/code/"snapshots").resolve())
                and p.name.startswith(str(today)+"-"),"OVERLAY_SNAPSHOT_SCOPE")
        h=L.hash_file(p)
        with pq.ParquetFile(p) as pf:
            require(pf.metadata.num_rows<=20000,"OVERLAY_SNAPSHOT_BUDGET")
            events=parse_events(pf.read(columns=["asof","symbol","item","payload_json"]).to_pylist(),s,today)
        require(L.hash_file(p)==h,"OVERLAY_SNAPSHOT_CHANGED")
        result=candidate_chain(history.get(s,{}),events,today)
    new={**result,"snapshot_asof":str(today),"snapshot_sha256":h}
    entry,status=transition(state["entries"].get(s,{}),new)
    state["entries"][s]=entry
    require(L.hash_file(path)==digest,"OVERLAY_FINAL_FACTOR_PIN")
    S._save(dest,state)
    return {"status":status,"symbol":s,"candidate_rows":len(entry["candidates"]),"formal_admission":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--workspace",type=Path,required=True)
    p.add_argument("--package",type=Path,required=True);p.add_argument("--manifest-sha256",required=True)
    p.add_argument("--report",type=Path,required=True)
    a=p.parse_args()
    require(a.workspace.name=="qmt_extra" and a.workspace.parent.name=="work","OVERLAY_WORKSPACE")
    import live_sync as LIVE
    LIVE.WORK=a.workspace.resolve().parent
    with LIVE.exclusive_writer():
        result=seed(L.storage_root(a.root),a.workspace,a.package,a.manifest_sha256,a.report)
    print("ADJUSTMENT_OVERLAY_SEED="+json.dumps(result,sort_keys=True),flush=True)
if __name__=="__main__":main()
