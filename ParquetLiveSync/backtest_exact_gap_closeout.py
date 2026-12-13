#!/usr/bin/env python3
"""Summarize exact remaining gaps by month and source evidence, without downloads.

Use the existing exact reports, append chain, and hash-bound probe receipts.
Missing or conflicting probe evidence remains unresolved. No formal writes.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P

def reason_class(s):
    if s=="VERIFIED_PRIVATE_241":return "VERIFIED_PRIVATE_PENDING"
    if "QMT_STOCK_DAY_MISMATCH" in s:return "QMT_DATE_UNAVAILABLE"
    if "QMT_NOT_EXACT_241_GRID" in s:return "QMT_INCOMPLETE_GRID"
    if "materialized OHLC discrepancy: open" in s:return "OPEN_PRICE_CONFLICT"
    if "extrema exceed official DAY envelope" in s:return "EXTREMA_CONFLICT"
    return "OTHER_UNRESOLVED"

def digest(path):
    if not path.is_file() or path.is_symlink():return None
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()

def classify_keys(work,jobs,report):
    """Exact currently bound stock-day classifications; no provider calls."""
    P.rebase_chain(report)
    evidence=defaultdict(set)
    for path in sorted(work.glob("exact-source-pilot-*/receipt.json")):
        doc=P.load(path);summary=doc.get("summary",{})
        if summary.get("format")!="exact_gap_source_pilot_v1" or summary.get("formal_market_files_written") is not False:continue
        candidate_sha=summary.get("1min_private_candidate_sha256")
        candidate_ok=bool(candidate_sha and digest(path.parent/"1min-candidates.parquet")==candidate_sha)
        for job in doc.get("minute",[]):
            m,s=job.get("month"),job.get("symbol")
            key=(m,s)
            if key not in jobs or job.get("error") or job.get("formal_day_sha256")!=report["day_sha256"].get(m):continue
            removed=P.rebase_removed_keys(report,m,job.get("formal_minute_sha256"))
            if removed is None:continue
            records=job.get("records",[])
            if job.get("target_days")!=len(records) or len({x.get("day") for x in records})!=len(records):continue
            if any((x.get("day"),s) in removed and not P.committed_probe_evidence(report,m,(x.get("day"),s),x.get("classification")) for x in records):continue
            remaining=[x for x in records if (x.get("day"),s) not in removed]
            if {x.get("day") for x in remaining}!={str(d) for d in jobs[key]}:continue
            if any(not isinstance(x.get("classification"),str) or not (x["classification"]=="VERIFIED_PRIVATE_241" or x["classification"].startswith("UNRESOLVED:")) for x in remaining):continue
            if any(x["classification"]=="VERIFIED_PRIVATE_241" for x in remaining) and not candidate_ok:continue
            for x in remaining:evidence[(x["day"],s)].add(reason_class(x["classification"]))
    keys={}
    for (m,s),days in jobs.items():
        for d in days:
            e=evidence[(str(d),s)]
            keys[(str(d),s)]=next(iter(e)) if len(e)==1 else "CONFLICTING_PROBE_EVIDENCE" if e else "NO_COMPLETE_PROBE_EVIDENCE"
    return keys

def classify(work,jobs,report):
    counts=defaultdict(Counter)
    for (day,symbol),reason in classify_keys(work,jobs,report).items():
        counts[day[:7]][reason]+=1
    return {m:dict(sorted(c.items())) for m,c in sorted(counts.items())}

def run(root,work):
    import local_layout as L
    import market_month_storage as S
    import backtest_targeted_market_contract as M
    base=L.storage_root(root)
    _,_,jobs,report=P.plan(work)
    for month in ("2026-10","2026-11"):
        for p,field in (("day","day_sha256"),("1min","minute_sha256")):
            P.require(digest(M.month_path(base,p,month))==report[field][month],"STALE_CLOSEOUT_SOURCE:"+p+":"+month)
    attempted=P.attempted(work,"minute",jobs)
    reviewed=P.reviewed_minute_jobs(work,jobs,report)
    counts=classify(work,jobs,report)
    result={"format":"backtest_exact_gap_closeout_v1","counts_by_month":counts,
            "remaining_stockdays":sum(sum(c.values()) for c in counts.values()),
            "eligible_jobs_by_month":{m:len(P.select_minute_jobs(jobs,attempted,reviewed,download_budget=30,month=m)) for m in ("2026-10","2026-11")},
            "formal_market_files_written":False,"qmt_download_calls":0}
    for month in ("2026-10","2026-11"):
        for p,field in (("day","day_sha256"),("1min","minute_sha256")):
            P.require(digest(M.month_path(base,p,month))==report[field][month],"CLOSEOUT_SOURCE_CHANGED")
    S._save(work/"exact-gap-closeout.json",result)
    print("EXACT_GAP_CLOSEOUT="+json.dumps(result,sort_keys=True),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)
if __name__=="__main__":main()
