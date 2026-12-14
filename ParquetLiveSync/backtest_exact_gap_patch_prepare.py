#!/usr/bin/env python3
"""Consolidate receipt-bound verified minute candidates into five private patches.
No downloads, no formal writes, no replacement of existing derived bars.
Revalidate current DAY and ledger hashes; use existing sealed rollup rules.
"""
from __future__ import annotations
import argparse
from collections import defaultdict, Counter
from datetime import datetime
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P

def receipt_keys(doc):
    summary=doc["summary"]
    P.require(summary["format"]=="exact_gap_source_pilot_v1" and
              summary["formal_market_files_written"] is False,"RECEIPT_IDENTITY")
    keys={}
    for job in doc["minute"]:
        for r in job.get("records",[]):
            if r["classification"]!="VERIFIED_PRIVATE_241":
                continue
            k=(r["day"],job["symbol"])
            P.require(k[0][:7]==job["month"] and k not in keys,"DUPLICATE_OR_WRONG_MONTH_RECEIPT_KEY")
            keys[k]=(job["formal_day_sha256"],job["formal_minute_sha256"])
    P.require(len(keys)==summary["minute_private_stockdays"],"RECEIPT_COUNT_MISMATCH")
    return keys

def reconcile_keys(expected,actual):
    P.require(set(expected)==set(actual),"CANDIDATE_RECEIPT_KEY_MISMATCH")
    P.require(all(len(v)==241 for v in actual.values()),"CANDIDATE_COUNT_NOT_241")

def run(root,work):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    import market_derived_cycles as D
    import market_month_storage as S
    import update_market as U
    import migrate_paid241_nov as N
    import local_layout as L
    base=L.storage_root(root)
    workspace=work.parent/"market_update"
    minute_state=S.state_for(root,workspace=workspace)
    derived_state=D._ledger(root,workspace)
    rules=N.read_rules(root,workspace,minute_state)["periods"]
    # Exclude only exact keys in a verified continuous committed chain.
    import backtest_exact_gap_transaction_apply as A
    report=P.load(work/"minute-exact-review.json")["report"]
    chain=P.rebase_chain(report)
    committed={};skipped=set();tail=None
    for proof in chain:
        folder=work/proof.get("transaction_folder",A.TRANSACTION_FOLDER)
        patch_dir=work/proof.get("patch_folder",A.PATCH_FOLDER)
        j,m,keys,jsha,psha,dsha,count=A.binding(work,folder,patch_dir,proof["journal_sha256"])
        done=P.load(folder/"complete.json")
        P.require(done.get("status")=="EXACT_FIVE_PERIOD_APPEND_COMMITTED"
                  and done.get("journal_sha256")==jsha and done.get("stockdays")==count
                  and done.get("formal_market_files_written") is True,"REBASE_COMMIT_MISSING")
        P.require(j["root"]==str(base.resolve()) and proof["month"]==j["month"]
                  and proof["patch_receipt_sha256"]==psha and proof["day_sha256"]==dsha
                  and proof["old_minute_sha256"]==j["entries"]["1min"]["old"]
                  and proof["new_minute_sha256"]==j["entries"]["1min"]["new"]
                  and keys=={tuple(k) for k in proof["committed_keys"]},"REBASE_SCOPE")
        P.require(not keys&set(committed),"REBASE_DUPLICATE_KEYS")
        for k in keys:committed[k]=(dsha,proof["old_minute_sha256"])
        if P.narrow_history_proof(proof):
            # Narrow-open keys originate in a separate pinned patch, not in
            # the old strict pilot VERIFIED_PRIVATE_241 receipt population.
            skipped.update(keys)
        tail=j
    if tail:
        month=tail["month"]
        P.require(A.sha(M.month_path(base,"day",month))==tail["day_sha256"],"REBASE_DAY_CHANGED")
        for p in ("1min",)+D.PERIODS:
            P.require(A.sha(M.month_path(base,p,month))==tail["entries"][p]["new"],"REBASE_FORMAL_DRIFT:"+p)
    all_rows={};proofs={};receipts=[]
    for path in sorted(work.glob("exact-source-pilot-*/receipt.json")):
        doc=P.load(path)
        expected=receipt_keys(doc)
        if not expected:
            continue
        candidate=path.parent/"1min-candidates.parquet"
        sha=N.sha(candidate)
        P.require(sha and sha==doc["summary"].get("1min_private_candidate_sha256"),"CANDIDATE_SHA_MISMATCH")
        groups=defaultdict(list)
        with pq.ParquetFile(candidate) as pf:
            P.require(pf.schema_arrow==S.SCHEMA,"CANDIDATE_SCHEMA")
            for batch in pf.iter_batches(batch_size=65536):
                for r in batch.to_pylist():
                    groups[M.key(r)].append(r)
        reconcile_keys(expected,groups)
        P.require(N.sha(candidate)==sha,"CANDIDATE_CHANGED_DURING_READ")
        for k,rows in groups.items():
            rows=sorted(rows,key=lambda r:r["ts"])
            P.require(M.grid_type(rows)=="NATIVE_241","CANDIDATE_BAD_GRID")
            if k in committed:
                P.require(expected[k]==committed[k],"COMMITTED_CANDIDATE_SOURCE_MISMATCH")
                skipped.add(k)
                continue
            if k in all_rows:
                P.require(rows==all_rows[k] and expected[k]==proofs[k],"CONFLICTING_DUPLICATE_CANDIDATE")
            else:
                all_rows[k]=rows
                proofs[k]=expected[k]
        receipts.append({"path":str(path),"receipt_sha256":N.sha(path),"candidate_sha256":sha,"stockdays":len(groups)})
    P.require(skipped==set(committed),"COMMITTED_RECEIPT_KEYS_MISSING")
    P.require(all_rows,"NO_NEW_VERIFIED_CANDIDATES")
    out=work/("exact-five-period-patch-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir()
    result=[]
    for month in sorted({d[:7] for d,s in all_rows}):
        keys={k for k in all_rows if k[0][:7]==month}
        refs,day_sha=M.day_rows(base,month)
        formal={p:M.month_path(base,p,month) for p in ("1min",)+D.PERIODS}
        hashes={p:N.sha(path) for p,path in formal.items()}
        P.require(hashes["1min"]==minute_state["periods"]["1min"][month]["sha256"],"FORMAL_MINUTE_LEDGER_CHANGED")
        for p in D.PERIODS:
            entry=derived_state["months"][p][month]
            P.require(hashes[p]==entry["sha256"] and entry["source_month_sha256"]==hashes["1min"],"FORMAL_DERIVED_LEDGER_CHANGED:"+p)
        for k in keys:
            P.require(proofs[k]==(day_sha,hashes["1min"]),"STALE_CANDIDATE_SOURCE:"+str(k))
            P.require(H.valid(refs.get(k,{}) or {}),"NO_POSITIVE_DAY_REFERENCE")
            U.verify_materialized_ohlc(all_rows[k],refs[k])
        existing=M.minute_groups(formal["1min"],keys)
        P.require(not any(existing.values()),"FORMAL_MINUTE_KEY_ALREADY_PRESENT")
        patches={"1min":[]}
        for p in D.PERIODS: patches[p]=[]
        counts=Counter()
        for k in sorted(keys):
            rows=all_rows[k]
            patches["1min"].extend(rows)
            for p in D.PERIODS:
                rule=rules[p]
                bars=D.aggregate_stock_day(rows,p,one_minute_offset_ms=0,
                    period_label_shift_ms=rule["timestamp_shift_from_1min_last_ms"],
                    volume_factor=rule["volume_factor"],amount_factor=rule["amount_factor"])
                P.require(len(bars)==240//D.BARS[p] and all(M.key(r)==k for r in bars),"DERIVED_KEY_OR_COUNT")
                patches[p].extend(bars)
        conflicts={}
        for p in D.PERIODS:
            observed=M.minute_groups(formal[p],keys)
            # Never replace an existing higher-period key in this append-only pilot.
            collisions=sorted(k for k,v in observed.items() if v)
            if collisions: conflicts[p]=[list(k) for k in collisions]
        for p,path in formal.items():
            P.require(N.sha(path)==hashes[p],"FORMAL_SOURCE_CHANGED:"+p)
        P.require(N.sha(M.month_path(base,"day",month))==day_sha,"FORMAL_DAY_CHANGED")
        folder=out/month
        folder.mkdir()
        files={}
        for p,rows in patches.items():
            path=folder/(p+".parquet")
            pq.write_table(pa.Table.from_pylist(rows,schema=S.SCHEMA),path,compression="zstd")
            files[p]={"path":str(path),"rows":len(rows),"sha256":N.sha(path)}
        rec={"month":month,"stockdays":len(keys),"keys":[list(k) for k in sorted(keys)],
             "formal_sha256":hashes,"day_sha256":day_sha,"patches":files,
             "existing_derived_conflicts":conflicts,"append_only_ready":not conflicts}
        result.append(rec)
        print("EXACT_FIVE_PERIOD_PATCH_MONTH="+json.dumps({k:v for k,v in rec.items() if k!="keys"},sort_keys=True),flush=True)
    summary={"format":"backtest_exact_five_period_patch_v1","stockdays":len(all_rows),
             "months":result,"source_receipts":receipts,"run_dir":str(out),
             "already_committed_stockdays_excluded":len(skipped),
             "formal_market_files_written":False,"qmt_download_calls":0,
             "append_only_ready":all(r["append_only_ready"] for r in result)}
    S._save(out/"receipt.json",summary)
    print("EXACT_FIVE_PERIOD_PATCH_RESULT="+json.dumps({k:v for k,v in summary.items() if k not in ("months","source_receipts")},sort_keys=True),flush=True)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():
        run(a.root,a.work)

if __name__=="__main__":
    main()
