#!/usr/bin/env python3
"""Rebase the existing exact minute report after the proven first append.

No QMT calls, no historical rediscovery, no formal writes. Only the exact committed keys and their November source binding change. Refuse
unrelated source drift or a missing/inconsistent completion receipt.
"""
from __future__ import annotations
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_transaction_apply as A
import backtest_exact_gap_transaction_prepare as T

def rebase(doc,keys,old_sha,new_sha,day_sha,*,journal_sha=A.JOURNAL_SHA,patch_sha=A.PATCH_SHA,transaction_folder=A.TRANSACTION_FOLDER,patch_folder=A.PATCH_FOLDER,month=T.MONTH,repair_kind=None):
    P.require(month in (T.MONTH,T.OCT),"REBASE_MONTH")
    doc=copy.deepcopy(doc)
    r=doc["report"]
    P.require(r["format"]=="backtest_targeted_2026_market_status_v1","MINUTE_REPORT_IDENTITY")
    P.require(r["day_sha256"][month]==day_sha,"REBASE_DAY_DRIFT")
    source=r["minute_sha256"][month]
    P.require(source in (old_sha,new_sha),"REBASE_SOURCE_DRIFT")
    index={(x["day"],x["symbol"]):x for x in doc["records"]}
    P.require(len(index)==len(doc["records"]) and keys<=set(index),"REBASE_KEY_SCOPE")
    proof={"journal_sha256":journal_sha,"patch_receipt_sha256":patch_sha,
           "month":month,"old_minute_sha256":old_sha,"new_minute_sha256":new_sha,
           "day_sha256":day_sha,"committed_keys":[list(k) for k in sorted(keys)]}
    previous=r.get("exact_append_rebases")
    if previous is None:
        legacy=r.get("exact_append_rebase")
        previous=[{**legacy,"transaction_folder":A.TRANSACTION_FOLDER,"patch_folder":A.PATCH_FOLDER}] if legacy else []
    P.require(isinstance(previous,list),"REBASE_CHAIN_TYPE")
    proof.update(transaction_folder=transaction_folder,patch_folder=patch_folder)
    if repair_kind is not None:
        proof['repair_kind']=repair_kind
        P.require(P.residual_history_proof(proof) if repair_kind==P.RESIDUAL_OCT_KIND
                  else P.narrow_history_proof(proof),"REBASE_NARROW_EXACT_PIN")
    month_chain=[p for p in previous if p["month"]==month]
    if source==new_sha:
        P.require(month_chain and month_chain[-1]==proof and all(
            index[k]["classification"]=="FULL_241_DAY_MATCH" and index[k]["rows"]==241
            for k in keys),"REBASE_INCONSISTENT_ALREADY_REBASED")
        return doc
    if previous:
        P.require(not month_chain or month_chain[-1]["new_minute_sha256"]==old_sha,"REBASE_CHAIN_TAIL")
        P.require(not (keys & {tuple(k) for p in previous for k in p["committed_keys"]}),"REBASE_DUPLICATE_COMMIT")
    for k in keys:
        x=index[k]
        P.require(x["classification"]=="ABSENT" and x["rows"]==0 and x["formal_day_positive"] is True
                  and (x.get("bj_history_window") or x.get("prior_nine")),"REBASE_NOT_ABSENT:"+str(k))
        x.update(classification="FULL_241_DAY_MATCH",rows=241,
                 exact_append_journal_sha256=journal_sha)
        if repair_kind is not None:
            x.update(exact_append_repair_kind=repair_kind,
                     day_open_comparison=("STRICT_PHYSICAL_241" if repair_kind==P.RESIDUAL_OCT_KIND
                                           else "FIRST_TRADED_MINUTE_WITHIN_OFFICIAL_DAY_ENVELOPE"))
    r["minute_sha256"][month]=new_sha
    r["exact_append_rebases"]=previous+[proof]
    # Preserve the original first-batch field for old readers.
    if not previous:
        r["exact_append_rebase"]={k:v for k,v in proof.items() if k not in ("transaction_folder","patch_folder")}
    r["prior_nine"]=[x for x in doc["records"] if x.get("prior_nine")]
    r["bj_history_current_counts"]=dict(Counter(x["classification"] for x in doc["records"] if x.get("bj_history_window")))
    P.rebase_chain(r)
    return doc

def run(root,work,*,folder=None,patch_dir=None,journal_sha=None):
    import pyarrow.parquet as pq
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import backtest_targeted_market_contract as M
    from datetime import datetime
    folder=folder or work/A.TRANSACTION_FOLDER
    patch_dir=patch_dir or work/A.PATCH_FOLDER
    j,m,keys,journal_sha,patch_sha,day_sha,stockdays=A.binding(work,folder,patch_dir,journal_sha or A.JOURNAL_SHA)
    done=P.load(folder/"complete.json")
    P.require(done.get("status")=="EXACT_FIVE_PERIOD_APPEND_COMMITTED"
              and done.get("journal_sha256")==journal_sha and done.get("stockdays")==stockdays
              and done.get("formal_market_files_written") is True,"COMMIT_NOT_PROVEN")
    base=L.storage_root(root)
    month=j["month"]
    P.require(j["root"]==str(base.resolve()) and month in (T.MONTH,T.OCT),"ROOT_OR_MONTH")
    workspace=work.parent/"market_update"
    state=S.state_for(root,workspace=workspace)
    derived=D._ledger(root,workspace)
    P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    old=j["entries"]["1min"]["old"];new=j["entries"]["1min"]["new"]
    P.require(state["periods"]["1min"][month]["sha256"]==new and
              "EXACT_GAP_APPEND:"+patch_sha in state["periods"]["1min"][month]["sources"],"APPEND_LEDGER_MISSING")
    day=M.month_path(base,"day",month)
    P.require(A.sha(day)==day_sha,"DAY_DRIFT")
    fields=("open","high","low","close","volume","amount")
    def values(rows):
        result={(M.key(r),r["ts"]):tuple(r[f] for f in fields) for r in rows}
        P.require(len(result)==len(rows),"DUPLICATE_VALUES_KEY")
        return result
    for p,n in T.PERIOD_COUNTS.items():
        formal=M.month_path(base,p,month);patch=patch_dir/month/(p+".parquet")
        digest=j["entries"][p]["new"]
        P.require(A.sha(formal)==digest and A.sha(patch)==m["patches"][p]["sha256"],"PHYSICAL_DRIFT:"+p)
        if p!="1min":
            e=derived["months"][p][month]
            P.require(e["sha256"]==digest and e["source_month_sha256"]==new,"DERIVED_LEDGER_DRIFT:"+p)
        expected=pq.read_table(patch).to_pylist()
        observed=M.minute_groups(formal,keys)
        P.require(set(observed)==keys and all(len(v)==n for v in observed.values()),"FORMAL_KEY_COUNT:"+p)
        P.require(values(expected)==values([r for rows in observed.values() for r in rows]),"FORMAL_VALUES:"+p)
        P.require(A.sha(formal)==digest,"FORMAL_CHANGED:"+p)
    report=work/"minute-exact-review.json"
    original=P.load(report)
    # The other month is not part of this transaction.
    other=T.OCT if month==T.MONTH else T.MONTH
    P.require(A.sha(M.month_path(base,"1min",other))==original["report"]["minute_sha256"][other]
              and A.sha(M.month_path(base,"day",other))==original["report"]["day_sha256"][other],"OTHER_MONTH_DRIFT")
    patch_doc=P.load(patch_dir/"receipt.json")
    repair_kind=(P.RESIDUAL_OCT_KIND if patch_dir.name in (P.RESIDUAL_OCT_PATCH,P.RESIDUAL_NOV_PATCH)
                 else P.NARROW_KIND if patch_doc.get("repair_kind")==P.NARROW_KIND else None)
    if repair_kind:
        P.require(done.get("repair_kind")==repair_kind and done.get("repaired_keys")==[list(k) for k in sorted(keys)],
                  "REBASE_NARROW_COMPLETION_SCOPE")
    updated=rebase(original,keys,old,new,day_sha,journal_sha=journal_sha,patch_sha=patch_sha,transaction_folder=folder.name,patch_folder=patch_dir.name,month=month,repair_kind=repair_kind)
    if updated!=original:
        backup=work/("minute-exact-review-pre-append-"+A.sha(report)+".json")
        if not backup.exists():
            with backup.open("xb") as f:f.write(report.read_bytes())
        P.require(A.sha(backup)==A.sha(report),"REPORT_BACKUP_CHANGED")
        S._save(report,updated)
    P.require(A.sha(day)==day_sha,"DAY_CHANGED")
    result={"status":"EXACT_GAP_REBASE_PASS","committed_stockdays":len(keys),
            "remaining_minute_keys":sum(map(len,P.groups(updated["records"],day=False).values())),
            "remaining_minute_jobs":len(P.groups(updated["records"],day=False)),
            "minute_report_sha256":A.sha(report),"month":month,"month_minute_sha256":new,
            "november_minute_sha256":updated["report"]["minute_sha256"][T.MONTH],
            "bj_counts":updated["report"]["bj_history_current_counts"],
            "formal_market_files_written":False,"qmt_download_calls":0}
    print("EXACT_GAP_REBASE_RESULT="+json.dumps(result,sort_keys=True),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","work"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--transaction-dir",type=Path)
    p.add_argument("--patch-dir",type=Path)
    p.add_argument("--journal-sha256")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,folder=a.transaction_dir,patch_dir=a.patch_dir,journal_sha=a.journal_sha256)

if __name__=="__main__":main()
