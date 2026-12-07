#!/usr/bin/env python3
"""Rebase the existing exact minute report after the proven first append.

No QMT calls, no historical rediscovery, no formal writes. Only the 541
committed exact keys and their November source binding change. Refuse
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

def rebase(doc,keys,old_sha,new_sha,day_sha):
    doc=copy.deepcopy(doc)
    r=doc["report"]
    P.require(r["format"]=="backtest_targeted_2026_market_status_v1","MINUTE_REPORT_IDENTITY")
    P.require(r["day_sha256"][T.MONTH]==day_sha,"REBASE_DAY_DRIFT")
    source=r["minute_sha256"][T.MONTH]
    P.require(source in (old_sha,new_sha),"REBASE_SOURCE_DRIFT")
    index={(x["day"],x["symbol"]):x for x in doc["records"]}
    P.require(len(index)==len(doc["records"]) and keys<=set(index),"REBASE_KEY_SCOPE")
    proof={"journal_sha256":A.JOURNAL_SHA,"patch_receipt_sha256":A.PATCH_SHA,
           "month":T.MONTH,"old_minute_sha256":old_sha,"new_minute_sha256":new_sha,
           "day_sha256":day_sha,"committed_keys":[list(k) for k in sorted(keys)]}
    if source==new_sha:
        P.require(r.get("exact_append_rebase")==proof and all(
            index[k]["classification"]=="FULL_241_DAY_MATCH" and index[k]["rows"]==241
            for k in keys),"REBASE_INCONSISTENT_ALREADY_REBASED")
        return doc
    P.require("exact_append_rebase" not in r,"REBASE_ALREADY_BOUND")
    for k in keys:
        x=index[k]
        P.require(x["classification"]=="ABSENT" and x["rows"]==0 and x["formal_day_positive"] is True
                  and (x.get("bj_history_window") or x.get("prior_nine")),"REBASE_NOT_ABSENT:"+str(k))
        x.update(classification="FULL_241_DAY_MATCH",rows=241,
                 exact_append_journal_sha256=A.JOURNAL_SHA)
    r["minute_sha256"][T.MONTH]=new_sha
    r["exact_append_rebase"]=proof
    r["prior_nine"]=[x for x in doc["records"] if x.get("prior_nine")]
    r["bj_history_current_counts"]=dict(Counter(x["classification"] for x in doc["records"] if x.get("bj_history_window")))
    return doc

def run(root,work):
    import pyarrow.parquet as pq
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import backtest_targeted_market_contract as M
    from datetime import datetime
    folder=work/A.TRANSACTION_FOLDER
    patch_dir=work/A.PATCH_FOLDER
    journal=folder/"journal.json"
    patch_receipt=patch_dir/"receipt.json"
    P.require(A.sha(journal)==A.JOURNAL_SHA and A.sha(patch_receipt)==A.PATCH_SHA,"OWNER_PROOF_CHANGED")
    j=P.load(journal);done=P.load(folder/"complete.json")
    P.require(done.get("status")=="EXACT_FIVE_PERIOD_APPEND_COMMITTED"
              and done.get("journal_sha256")==A.JOURNAL_SHA and done.get("stockdays")==A.STOCKDAYS
              and done.get("formal_market_files_written") is True,"COMMIT_NOT_PROVEN")
    base=L.storage_root(root)
    P.require(j["root"]==str(base.resolve()) and j["month"]==T.MONTH,"ROOT_OR_MONTH")
    m,keys=T.validate_scope(P.load(patch_receipt))
    P.require(len(keys)==A.STOCKDAYS,"OWNER_KEY_COUNT")
    workspace=work.parent/"market_update"
    state=S.state_for(root,workspace=workspace)
    derived=D._ledger(root,workspace)
    P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    old=j["entries"]["1min"]["old"];new=j["entries"]["1min"]["new"]
    P.require(state["periods"]["1min"][T.MONTH]["sha256"]==new and
              "EXACT_GAP_APPEND:"+A.PATCH_SHA in state["periods"]["1min"][T.MONTH]["sources"],"APPEND_LEDGER_MISSING")
    day=M.month_path(base,"day",T.MONTH)
    P.require(A.sha(day)==A.DAY_SHA,"DAY_DRIFT")
    fields=("open","high","low","close","volume","amount")
    def values(rows):
        result={(M.key(r),r["ts"]):tuple(r[f] for f in fields) for r in rows}
        P.require(len(result)==len(rows),"DUPLICATE_VALUES_KEY")
        return result
    for p,n in T.PERIOD_COUNTS.items():
        formal=M.month_path(base,p,T.MONTH);patch=patch_dir/T.MONTH/(p+".parquet")
        digest=j["entries"][p]["new"]
        P.require(A.sha(formal)==digest and A.sha(patch)==m["patches"][p]["sha256"],"PHYSICAL_DRIFT:"+p)
        if p!="1min":
            e=derived["months"][p][T.MONTH]
            P.require(e["sha256"]==digest and e["source_month_sha256"]==new,"DERIVED_LEDGER_DRIFT:"+p)
        expected=pq.read_table(patch).to_pylist()
        observed=M.minute_groups(formal,keys)
        P.require(set(observed)==keys and all(len(v)==n for v in observed.values()),"FORMAL_KEY_COUNT:"+p)
        P.require(values(expected)==values([r for rows in observed.values() for r in rows]),"FORMAL_VALUES:"+p)
        P.require(A.sha(formal)==digest,"FORMAL_CHANGED:"+p)
    report=work/"minute-exact-review.json"
    original=P.load(report)
    # October stays untouched and must still match its original source.
    P.require(A.sha(M.month_path(base,"1min","2026-10"))==original["report"]["minute_sha256"]["2026-10"]
              and A.sha(M.month_path(base,"day","2026-10"))==original["report"]["day_sha256"]["2026-10"],"OCTOBER_DRIFT")
    updated=rebase(original,keys,old,new,A.DAY_SHA)
    if updated!=original:
        backup=work/("minute-exact-review-pre-541-"+A.sha(report)+".json")
        if not backup.exists():
            with backup.open("xb") as f:f.write(report.read_bytes())
        P.require(A.sha(backup)==A.sha(report),"REPORT_BACKUP_CHANGED")
        S._save(report,updated)
    P.require(A.sha(day)==A.DAY_SHA,"DAY_CHANGED")
    result={"status":"EXACT_GAP_REBASE_PASS","committed_stockdays":len(keys),
            "remaining_minute_keys":sum(map(len,P.groups(updated["records"],day=False).values())),
            "remaining_minute_jobs":len(P.groups(updated["records"],day=False)),
            "minute_report_sha256":A.sha(report),"november_minute_sha256":new,
            "bj_counts":updated["report"]["bj_history_current_counts"],
            "formal_market_files_written":False,"qmt_download_calls":0}
    print("EXACT_GAP_REBASE_RESULT="+json.dumps(result,sort_keys=True),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","work"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)

if __name__=="__main__":main()
