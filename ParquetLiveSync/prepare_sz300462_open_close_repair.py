#!/usr/bin/env python3
"""Prepare one already-proven December stock-day repair. No formal writes.
Preserve the original daily receipt and use the installed production gate.
"""
from __future__ import annotations
import argparse
from datetime import date,datetime
import importlib.util
import json
from pathlib import Path
import sys

DAY=date(2026,12,10)
SYMBOL="SZ300462"
CODE="300462.SZ"
KEY=(str(DAY),SYMBOL)
MONTH="2026-12"
GATE_SHA="d1f57a8b99ba2ae2fecd80c8be0b01bf7bbc50ee4df68ca301e653d1c104efaf"
SOURCE_SHA="1cb0cc60b600f19f78c5fa3eb9087a06ea822414d7052322442cca2070990fc6"
REASON="ValueError: Independent official DAY materialized OHLC discrepancy: open"
CLASS="ZERO_TURNOVER_OPEN_WITH_OFFICIAL_TERMINAL_CLOSE"
COUNTS={"1min":241,"5min":48,"15min":16,"30min":8,"60min":4}

def require(ok,msg):
    if not ok:raise ValueError(msg)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--module",type=Path,required=True)
    a=p.parse_args()
    local=a.module.resolve()
    here=Path(__file__).resolve().parent
    sys.path.insert(0,str(local))
    import pyarrow as pa
    import pyarrow.parquet as pq
    import update_market as U
    import market_month_storage as S
    import market_derived_cycles as D
    import local_layout as L
    import backtest_targeted_market_contract as M
    import migrate_paid241_nov as N
    from xtquant import xtdata as X
    spec=importlib.util.spec_from_file_location("december_transaction_prepare",here/"backtest_exact_gap_transaction_prepare.py")
    T=importlib.util.module_from_spec(spec);spec.loader.exec_module(T)
    require(Path(U.__file__).resolve()==local/"update_market.py" and L.hash_file(Path(U.__file__))==GATE_SHA,"DEPLOYED_GATE_CHANGED")
    work=local/"work"/"backtest_targeted_repair"
    require(work.is_dir() and not any(v.is_symlink() for v in (work,*work.parents)),"WORK_SCOPE")
    workspace=work.parent/"market_update"
    require(U.LIVE.WORK.resolve()==work.parent,"CANONICAL_WORK")
    base=L.storage_root(a.root)
    with U.LIVE.exclusive_writer():
        require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
        receipt=workspace/"daily"/(str(DAY)+".json")
        doc=S._json(receipt);receipt_sha=L.hash_file(receipt)
        staged=receipt.with_suffix(".parquet")
        require(doc.get("date")==str(DAY) and doc.get("sha256")==SOURCE_SHA
                and doc.get("quarantined")=={SYMBOL:REASON}
                and doc.get("stock_days_accepted")==5578 and doc.get("expected_stock_days")==5579
                and L.hash_file(staged)==SOURCE_SHA,"ORIGINAL_DAILY_RECEIPT")
        state=S.state_for(a.root,workspace=workspace)
        e=state["periods"]["1min"][MONTH]
        require("DAILY:"+str(DAY)+":"+SOURCE_SHA in e["sources"],"ORIGINAL_DAY_NOT_COMMITTED")
        derived=D._ledger(a.root,workspace)
        targets={p:M.month_path(base,p,MONTH) for p in COUNTS}
        hashes={p:L.hash_file(v) for p,v in targets.items()}
        require(hashes["1min"]==e["sha256"],"MINUTE_LEDGER_DRIFT")
        for p in D.PERIODS:
            d=derived["months"][p][MONTH]
            require(d["sha256"]==hashes[p] and d["source_month_sha256"]==hashes["1min"],"DERIVED_LEDGER_DRIFT:"+p)
        for p,target in targets.items():
            require(not M.minute_groups(target,{KEY}),"ALREADY_PRESENT_OR_PARTIAL:"+p)
        refs,day_sha=M.day_rows(base,MONTH)
        ref=U._reference_for_day(a.root,DAY)[SYMBOL]
        require(all(float(ref[k])==float(refs[KEY][k]) for k in U.FIELDS),"DAY_REFERENCE_MISMATCH")
        raw=U._native_cache_day(X,CODE,DAY)
        cfg=S._json(U.P.BASE/"calibration"/"latest.json")
        require(U.P.sha_bytes(U.P.canonical(cfg))==state["qmt_calibration_sha256"],"CALIBRATION_DRIFT")
        notes=[]
        t=U.normal_qmt_day(raw,CODE,DAY,ref,cfg,allow_zero_turnover_quote_only=True,day_advisory=notes)
        rows=t.to_pylist()
        require(len(notes)==1 and notes[0]["classification"]==CLASS and M.grid_type(rows)=="NATIVE_241"
                and {M.key(r) for r in rows}=={KEY} and len(rows)==241,"EXACT_REPLAY_CHANGED")
        require(rows[0]["open"]==9.85 and rows[0]["volume"]==0 and rows[-1]["close"]==9.9
                and next(r["open"] for r in rows if r["volume"]>0)==9.74
                and sum(r["volume"] for r in rows)==352000 and abs(sum(r["amount"] for r in rows)-3486557)<.01,"EXACT_REPLAY_VALUES")
        rules=N.read_rules(a.root,workspace,state)["periods"]
        values={"1min":rows}
        for p in D.PERIODS:
            rule=rules[p]
            values[p]=D.aggregate_stock_day(rows,p,one_minute_offset_ms=0,
                period_label_shift_ms=rule["timestamp_shift_from_1min_last_ms"],
                volume_factor=rule["volume_factor"],amount_factor=rule["amount_factor"])
        out=work/("exact-five-period-patch-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
        folder=out/MONTH;folder.mkdir(parents=True,exist_ok=False)
        files={}
        for p,items in values.items():
            require(len(items)==COUNTS[p] and {M.key(r) for r in items}=={KEY},"DERIVED_SCOPE:"+p)
            f=folder/(p+".parquet")
            pq.write_table(pa.Table.from_pylist(items,schema=S.SCHEMA),f,compression="zstd")
            files[p]={"path":str(f),"rows":len(items),"sha256":L.hash_file(f)}
        require(L.hash_file(receipt)==receipt_sha and L.hash_file(M.month_path(base,"day",MONTH))==day_sha
                and all(L.hash_file(targets[p])==h for p,h in hashes.items()),"INPUT_CHANGED")
        m={"month":MONTH,"stockdays":1,"keys":[list(KEY)],"formal_sha256":hashes,"day_sha256":day_sha,
           "patches":files,"existing_derived_conflicts":{},"append_only_ready":True}
        patch={"format":"backtest_exact_five_period_patch_v1","repair_kind":"CONFIRMED_ZERO_TURNOVER_OPEN_CLOSE",
               "stockdays":1,"months":[m],"original_daily_receipt_sha256":receipt_sha,
               "original_daily_candidate_sha256":SOURCE_SHA,"production_gate_sha256":GATE_SHA,"advisory":notes[0],
               "run_dir":str(out),"formal_market_files_written":False,"qmt_download_calls":0,"append_only_ready":True}
        S._save(out/"receipt.json",patch)
        print("DEC10_EXACT_PATCH_READY="+json.dumps({"path":str(out),"receipt_sha256":L.hash_file(out/"receipt.json"),
              "rows":COUNTS,"formal_market_files_written":False,"qmt_download_calls":0},sort_keys=True),flush=True)
        result=T.run(a.root,work,out,month=MONTH)
        require(L.hash_file(receipt)==receipt_sha,"ORIGINAL_RECEIPT_CHANGED")
        print("DEC10_EXACT_TRANSACTION_PREPARED="+json.dumps({"patch_dir":str(out),"transaction_dir":result["run_dir"],
              "journal_sha256":L.hash_file(Path(result["run_dir"])/"journal.json"),"counts":result["counts"],
              "formal_market_files_written":False,"qmt_download_calls":0},sort_keys=True),flush=True)

if __name__=="__main__":main()
