#!/usr/bin/env python3
"""Current-run read-only proof for an already accepted trading day.

No QMT calls or historical rebuild. Validate the current target's physical
minute/day files against committed ledgers and its daily receipt. Verify
closed week/month physical transaction and expected last-traded label.
"""
from __future__ import annotations
import argparse
from datetime import date, timedelta
import json
from pathlib import Path

FORMAT="market_existing_day_verification_v1"
MINUTES={"1min":241,"5min":48,"15min":16,"30min":8,"60min":4}

def require(ok,msg):
    if not ok:raise ValueError(msg)

def closed_labels(days,target):
    dates=sorted({date.fromisoformat(d) for d in days})
    require(dates and dates[-1]==target,"TARGET_NOT_LATEST_ACCEPTED")
    week=[d for d in dates if d-timedelta(days=d.weekday())+timedelta(days=4)<=target]
    month=[d for d in dates if (d.year,d.month)<(target.year,target.month)
           or (d.year,d.month)==(target.year,target.month) and (target+timedelta(days=1)).month!=target.month]
    require(week and month,"CLOSED_PERIOD_NOT_PROVEN")
    return {"week":str(max(week)),"month":str(max(month))}

def daily_partition(rec,target,entry,derived,gate,contract,fmt):
    day=str(target);month=day[:7]
    require(rec.get("format")==fmt and rec.get("date")==day and rec.get("minute_grid_contract")==contract,"DAILY_RECEIPT_IDENTITY")
    accepted=rec.get("stock_days_accepted");expected=rec.get("expected_stock_days")
    bad=rec.get("quarantined")
    require(type(accepted) is int and type(expected) is int and 0<accepted<=expected
            and isinstance(bad,dict) and accepted+len(bad)==expected and rec.get("rows")==241*accepted,"DAILY_RECEIPT_PARTITION")
    require(day in entry["days"] and "DAILY:"+day+":"+rec["sha256"] in entry["sources"],"DAILY_NOT_COMMITTED")
    require(all(day in derived["months"][p][month]["processed_days"] for p in MINUTES if p!="1min"),"DERIVED_DATE_NOT_CREDITED")
    bj=rec.get("expected_stockdays_by_market",{}).get("BJ",0)
    require(type(bj) is int and bj>=0 and (not bj or rec.get("bj_daily_gate")==gate),"BJ_UNIT_GATE")
    return accepted,expected,len(bad)

def run(root,work,target):
    import pyarrow.parquet as pq
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import update_market as U
    base=L.storage_root(root);workspace=work/"market_update"
    require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    state=S.state_for(root,workspace=workspace);derived=D._ledger(root,workspace)
    entries=state["periods"]["1min"];month=str(target)[:7]
    labels=closed_labels([d for m in entries.values() for d in m["days"]],target)
    entry=entries[month]
    require(entry.get("minute_grid_contract")==S.PAID_241_CONTRACT,"MINUTE_CONTRACT")
    rec_path=workspace/"daily"/(str(target)+".json")
    rec=S._json(rec_path);receipt_sha=L.hash_file(rec_path)
    accepted,expected,quarantined=daily_partition(rec,target,entry,derived,U.BJ_DAILY_GATE,S.PAID_241_CONTRACT,U.FORMAT)
    files={};cutoffs={}
    def check(p,path,digest,expected_rows=None,read_labels=False):
        require(path.is_file() and not path.is_symlink() and L.hash_file(path)==digest,"PHYSICAL_SHA:"+p)
        with pq.ParquetFile(path) as pf:
            L.validate_schema(pf.schema_arrow)
            rows=pf.metadata.num_rows
            require(rows>0 and (expected_rows is None or rows==expected_rows),"PHYSICAL_ROWS:"+p)
            latest=None
            if read_labels:
                latest=max(str(L.market_ts_day(t)) for batch in pf.iter_batches(columns=["ts"])
                           for t in set(batch.column(0).to_pylist()))
        files[p]={"sha256":digest,"rows":rows}
        return latest
    for p in MINUTES:
        e=entry if p=="1min" else derived["months"][p][month]
        days=e["days" if p=="1min" else "processed_days"]
        require(max(days)==str(target),"PERIOD_CUTOFF:"+p)
        if p!="1min":require(e["source_month_sha256"]==entry["sha256"],"DERIVED_SOURCE_DRIFT:"+p)
        path=base/p/(month+".parquet")
        check(p,path,e["sha256"],e.get("rows"))
        cutoffs[p]=str(target)
    day_state=S._json(work/"state.json")
    day_key="day/"+month+".parquet";e=day_state["local_month_materializations"][day_key]
    path=base/day_key
    require(path.resolve()==Path(e["target"]).resolve(),"DAY_LEDGER_TARGET")
    cutoffs["day"]=check("day",path,e["sha256"],read_labels=True)
    require(cutoffs["day"]==str(target),"DAY_CUTOFF")
    for p,label in labels.items():
        m=label[:7];path=base/p/(m+".parquet")
        journal=S._json(work/"transactions"/p/(m+".json"))
        require(journal.get("format")=="market_parquet_derived_month_physical_swap_v1"
                and journal.get("period")==p and journal.get("year")==int(m[:4])
                and journal.get("month")==int(m[5:]),"ROLLUP_TRANSACTION:"+p)
        cutoffs[p]=check(p,path,journal["new_sha256"],journal["expected_rows"],True)
        require(cutoffs[p]==label,"CLOSED_ROLLUP_LABEL:"+p)
    require(L.hash_file(rec_path)==receipt_sha,"DAILY_RECEIPT_CHANGED")
    return {"format":FORMAT,"status":"PASS" if quarantined==0 else "PARTIAL",
            "target":str(target),"cutoffs":cutoffs,"closed_labels":labels,
            "physical_sha_verified":True,"derived_source_sha_aligned":True,
            "daily_receipt_sha256":receipt_sha,"accepted":accepted,"expected":expected,
            "quarantined":quarantined,"files":files,"formal_market_files_written":False,
            "cross_validation":"UNVERIFIED"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--target",type=date.fromisoformat,required=True)
    a=p.parse_args()
    print("MARKET_CATCHUP_EXISTING_VERIFICATION="+json.dumps(run(a.root,a.work,a.target),sort_keys=True),flush=True)

if __name__=="__main__":main()
