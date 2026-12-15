#!/usr/bin/env python3
"""Resume exact PR125/127 and 2026 minute-gap reports without rediscovery.
Default: plan only. Probe is bounded, stages real candidates privately, never
writes formal market files. Existing download intentions are never retried.
"""
from __future__ import annotations
import argparse
from collections import defaultdict, Counter
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def load(path):
    require(path.is_file() and not path.is_symlink(), "MISSING_OR_LINKED_REPORT:"+str(path))
    return json.loads(path.read_text(encoding="utf-8-sig"))

def groups(records, *, day):
    result = defaultdict(set)
    for r in records:
        d = date.fromisoformat(r["day"])
        s = r["symbol"]
        require(len(s)==8 and s[:2] in ("SH","SZ","BJ") and s[2:].isdigit(), "BAD_SYMBOL")
        if day:
            if r["classification"] == "REPAIRED_REAL_TRADED_DAY":
                continue
            bucket = str(d.year)
        else:
            if r["classification"] != "ABSENT" or not r.get("formal_day_positive"):
                continue
            if not (r.get("bj_history_window") or r.get("prior_nine")):
                continue
            bucket = d.strftime("%Y-%m")
        result[(bucket,s)].add(d)
    return result

def rank(jobs, attempted):
    # Recent history first, unattempted first within that period, then
    # largest number of exact keys per provider call.
    return sorted(jobs, key=lambda k:(-int(k[0].replace("-","")),
                 k in attempted, -len(jobs[k]), k[1]))

def plan(work):
    last=load(work/"last-day-repair.json")
    require(last["format"]=="backtest_pr125_pr127_targeted_day_v1","DAY_REPORT_IDENTITY")
    dirs=Path(last["run_dir"]).resolve()
    require(dirs.parent==work.resolve(),"DAY_REPORT_OUTSIDE_WORK")
    day_jobs={}; day_reports={}
    for item in last["years"]:
        year=str(item["year"])
        p=Path(item["exact_gap_report"])
        require(p.resolve().is_relative_to(dirs),"GAP_REPORT_OUTSIDE_RUN")
        doc=load(p)
        require(str(doc["year"])==year and doc["format"]==last["format"],"YEAR_REPORT_IDENTITY")
        require(len(doc["records"])==item["calendar_matrix_missing"],"YEAR_REPORT_COUNT")
        require(all(r["day"][:4]==year for r in doc["records"]),"YEAR_RECORD_SCOPE")
        require(len({(r["symbol"],r["day"]) for r in doc["records"]})==len(doc["records"]),"DUPLICATE_DAY_KEY")
        day_jobs.update(groups(doc["records"],day=True))
        day_reports[year]=doc
    minute=load(work/"minute-exact-review.json")
    require(minute["report"]["format"]=="backtest_targeted_2026_market_status_v1","MINUTE_REPORT_IDENTITY")
    keys=[(r["symbol"],r["day"]) for r in minute["records"]]
    require(len(set(keys))==len(keys),"DUPLICATE_MINUTE_REPORT_KEY")
    return day_jobs,day_reports,groups(minute["records"],day=False),minute["report"]

def attempt_path(work,kind,bucket,s):
    if kind=="day":
        return work/"download_attempts"/(bucket+"-"+s+".json")
    return work/"exact_gap_minute_download_attempts"/(bucket+"-"+s+".json")

def attempted(work,kind,jobs):
    return {k for k in jobs if attempt_path(work,kind,*k).exists()}

def rebase_chain(report):
    """Return a continuous disjoint append chain, including legacy v1 reports."""
    chain=report.get("exact_append_rebases")
    if chain is None:
        legacy=report.get("exact_append_rebase")
        chain=[legacy] if legacy else []
    require(isinstance(chain,list),"REBASE_CHAIN_TYPE")
    tail={};seen=set()
    for proof in chain:
        month=proof["month"]
        require(proof["day_sha256"]==report["day_sha256"][month],"REBASE_CHAIN_DAY")
        old,new=proof["old_minute_sha256"],proof["new_minute_sha256"]
        require(old!=new and (month not in tail or tail[month]==old),"REBASE_CHAIN_DISCONTINUITY")
        keys={tuple(k) for k in proof["committed_keys"]}
        require(len(keys)==len(proof["committed_keys"]) and not keys&seen
                and all(len(k)==2 and k[0][:7]==month for k in keys),"REBASE_CHAIN_KEYS")
        seen.update(keys);tail[month]=new
    require(all(report["minute_sha256"][m]==h for m,h in tail.items()),"REBASE_CHAIN_CURRENT_SOURCE")
    return chain

def rebase_removed_keys(report,month,old_sha):
    current=report["minute_sha256"].get(month)
    if old_sha==current:return set()
    removed=set();cursor=old_sha
    for proof in rebase_chain(report):
        if proof["month"]==month and proof["old_minute_sha256"]==cursor:
            removed.update(tuple(k) for k in proof["committed_keys"])
            cursor=proof["new_minute_sha256"]
    return removed if cursor==current else None

# Exact accepted November narrow-opening transaction. These constants bind
# historical receipt interpretation, not a general relaxation of OHLC gates.
NARROW_NOV_JOURNAL_SHA="aaf201db5754a9cdd539206cac5f066ba346f2daceab68fc8533af3c933f8722"
NARROW_NOV_PATCH_SHA="bcbf207e831446f6f916e362ff052bc8ad8186981b6ec2832e3b4616e71ff924"
NARROW_NOV_OLD_SHA="d4a044794dd2fb2c19a8429da940b6d34bbe6866caa5c0ad59ae4fcb531c0655"
NARROW_NOV_NEW_SHA="424e1cfbe4a799b1db2ecc9f2050f6084f7d30068cd80be2a43e7d382f6c5183"
NARROW_NOV_DAY_SHA="eb8bbcf7d465831ea363ce91be8385c4c7c1d6d54c7f883d2beea4bfa84a0545"
NARROW_NOV_TX="exact-append-transaction-20261213-223607-329255"
NARROW_NOV_PATCH="exact-five-period-patch-20261213-223551-145513"
NARROW_NOV_COUNT=143
NARROW_KIND="CONFIRMED_ZERO_TURNOVER_OPEN_CLOSE_HISTORY"

def narrow_nov_proof(proof):
    return (proof.get("repair_kind")==NARROW_KIND
        and proof.get("month")=="2026-11"
        and proof.get("journal_sha256")==NARROW_NOV_JOURNAL_SHA
        and proof.get("patch_receipt_sha256")==NARROW_NOV_PATCH_SHA
        and proof.get("old_minute_sha256")==NARROW_NOV_OLD_SHA
        and proof.get("new_minute_sha256")==NARROW_NOV_NEW_SHA
        and proof.get("day_sha256")==NARROW_NOV_DAY_SHA
        and proof.get("transaction_folder")==NARROW_NOV_TX
        and proof.get("patch_folder")==NARROW_NOV_PATCH
        and len(proof.get("committed_keys",[]))==NARROW_NOV_COUNT)

NARROW_OCT_JOURNAL_SHA="e310fd13682c476cf8ff76881c0635e49ae195ae6db2c63f1fdc4ae8f75cbd7a"
NARROW_OCT_PATCH_SHA="38e5183c9bae028a20677195d4db328c22e1d4b33e4b1f51f9cc1570c211fa36"
NARROW_OCT_OLD_SHA="f6c2a900ac9938645dc4669f663f1f0427b2bcb55822023678e689f35b117348"
NARROW_OCT_NEW_SHA="c3dfae43bef18052a496ef121cd5bdc8c4b1917266f86e63f1d81b691b61cb94"
NARROW_OCT_DAY_SHA="a588b0bae2db4c033cbf8c3e91b2dc77e198a47373aa1e72f3acc9189fb9184e"
NARROW_OCT_TX="exact-append-transaction-20261213-233404-892330"
NARROW_OCT_PATCH="exact-five-period-patch-20261213-223510-523288"
NARROW_OCT_COUNT=135
# Exact shared-ledger-only refresh, observed on the owner machine 2026-12-14.
# Keep the original pin for immutable historical evidence and refresh input.
NARROW_OCT_REFRESH_JOURNAL_SHA="a5a1afa39357c291bd19195612f13e12e0251908cb0c961de3d5cb4b50381ecd"
NARROW_OCT_REFRESH_TX="exact-append-transaction-20261214-213941-923175"
NARROW_OCT_REFRESH_LEDGERS={
    "minute_ledger":("2307c4ec072bcb669c8c9a1f58cd313a9fc6db580ba47adf3645aea6c71a572c",
                     "0d6a2159018ee7a4c076ea12223ac43b369c760c3f42650eff64f49e3c154505"),
    "derived_ledger":("0eac9c4b2c163a2ab7fa941b9072ab1f17969f27820f359d834f39db119e6235",
                      "c8bfa9d19e32db0f550f39a019185bfebc980d0b210412998fdf88fc73fb16fc"),
}
NARROW_NOV_REBASED_REPORT_SHA="b2fc886ef23fcaeaba84019ddbf5cfd850d399e59bb4a0c87afa032de86258eb"

def narrow_oct_proof(proof):
    return (proof.get("repair_kind")==NARROW_KIND
        and proof.get("month")=="2026-10"
        and (proof.get("journal_sha256"),proof.get("transaction_folder")) in (
            (NARROW_OCT_JOURNAL_SHA,NARROW_OCT_TX),
            (NARROW_OCT_REFRESH_JOURNAL_SHA,NARROW_OCT_REFRESH_TX))
        and proof.get("patch_receipt_sha256")==NARROW_OCT_PATCH_SHA
        and proof.get("old_minute_sha256")==NARROW_OCT_OLD_SHA
        and proof.get("new_minute_sha256")==NARROW_OCT_NEW_SHA
        and proof.get("day_sha256")==NARROW_OCT_DAY_SHA
        and proof.get("patch_folder")==NARROW_OCT_PATCH
        and len(proof.get("committed_keys",[]))==NARROW_OCT_COUNT)

def narrow_history_proof(proof):
    return narrow_nov_proof(proof) or narrow_oct_proof(proof)

RESIDUAL_OCT_KIND="STRICT_RESIDUAL_NATIVE_241_HISTORY"
RESIDUAL_OCT_JOURNAL_SHA="618184fa6cdb4cb3b34f3589579c9c28a65fe8d2aa6d7b428c844e4846c91a76"
RESIDUAL_OCT_PATCH_SHA="f11171be8c9442ebacf16043b7ccb90f953060ad7dfe2e633bef112c52ce56df"
RESIDUAL_OCT_NEW_SHA="6fe924bac6365c1578d851f0c860ab9a90e5e626b1caaa8438dd1a0a50dfae9d"
RESIDUAL_OCT_TX="exact-append-transaction-20261214-230720-826162"
RESIDUAL_OCT_PATCH="residual-strict-five-period-20261214-230120-210710"
RESIDUAL_OCT_KEYS_SHA="f596a8b4df8607c0592bce8fe403edb3404c0c621d22075c49e9c3604a716a9f"

def residual_oct_proof(proof):
    keys=proof.get("committed_keys",[])
    return (proof.get("repair_kind")==RESIDUAL_OCT_KIND
        and proof.get("month")=="2026-10"
        and proof.get("journal_sha256")==RESIDUAL_OCT_JOURNAL_SHA
        and proof.get("patch_receipt_sha256")==RESIDUAL_OCT_PATCH_SHA
        and proof.get("old_minute_sha256")==NARROW_OCT_NEW_SHA
        and proof.get("new_minute_sha256")==RESIDUAL_OCT_NEW_SHA
        and proof.get("day_sha256")==NARROW_OCT_DAY_SHA
        and proof.get("transaction_folder")==RESIDUAL_OCT_TX
        and proof.get("patch_folder")==RESIDUAL_OCT_PATCH
        and len(keys)==35
        and hashlib.sha256(json.dumps(keys,sort_keys=True,separators=(",",":")).encode()).hexdigest()==RESIDUAL_OCT_KEYS_SHA)

RESIDUAL_NOV_JOURNAL_SHA="484cf55cc0ba3407251c3c9823018ea47e5a757db8f7935d35c9fd52fa6b8b36"
RESIDUAL_NOV_PATCH_SHA="044371634f38c433bae8f0b5941527a93802f6f160e895eeaed4609f06124772"
RESIDUAL_NOV_NEW_SHA="d2ec3c644f7091762ffc56ccb9e5b45c5177f57acaa892f273083848267f1b2e"
RESIDUAL_NOV_TX="exact-append-transaction-20261215-103711-545823"
RESIDUAL_NOV_PATCH="residual-strict-five-period-20261214-230203-424148"
# Exact sorted strict-key digest computed from the owner's 144-key review log.
RESIDUAL_NOV_KEYS_SHA="73a28243ad898d8bb5a5c55c7fb5b1b6021097e441f6f4d6bc9fb8c3b7bfd285"

def residual_nov_proof(proof):
    keys=proof.get("committed_keys",[])
    return (proof.get("repair_kind")==RESIDUAL_OCT_KIND
        and proof.get("month")=="2026-11"
        and proof.get("journal_sha256")==RESIDUAL_NOV_JOURNAL_SHA
        and proof.get("patch_receipt_sha256")==RESIDUAL_NOV_PATCH_SHA
        and proof.get("old_minute_sha256")==NARROW_NOV_NEW_SHA
        and proof.get("new_minute_sha256")==RESIDUAL_NOV_NEW_SHA
        and proof.get("day_sha256")==NARROW_NOV_DAY_SHA
        and proof.get("transaction_folder")==RESIDUAL_NOV_TX
        and proof.get("patch_folder")==RESIDUAL_NOV_PATCH
        and len(keys)==13
        and hashlib.sha256(json.dumps(keys,sort_keys=True,separators=(",",":")).encode()).hexdigest()==RESIDUAL_NOV_KEYS_SHA)

def residual_history_proof(proof):
    return residual_oct_proof(proof) or residual_nov_proof(proof)

def committed_probe_evidence(report,month,key,classification):
    if classification=="VERIFIED_PRIVATE_241":
        return True
    if isinstance(classification,str) and classification.startswith("UNRESOLVED:") and "QMT_NOT_EXACT_241_GRID" in classification:
        return any(residual_history_proof(p) and p["month"]==month
                   and list(key) in p["committed_keys"] for p in rebase_chain(report))
    if not (isinstance(classification,str) and classification.startswith("UNRESOLVED:")
            and classification.endswith("Independent official DAY materialized OHLC discrepancy: open")):
        return False
    return any(narrow_history_proof(proof) and proof["month"]==month
               and list(key) in proof["committed_keys"] for proof in rebase_chain(report))

def reviewed_minute_jobs(work,jobs,report):
    """Skip complete prior probes even when no download was necessary.
    Only credit receipts bound to the current source hashes and exact keys.
    Partial probes and missing/tampered candidate files remain reviewable.
    Download intent still independently prevents a repeated provider call.
    """
    reviewed=set()
    for p in sorted(work.glob("exact-source-pilot-*/receipt.json")):
        doc=load(p)
        summary=doc.get("summary",{})
        if summary.get("format")!="exact_gap_source_pilot_v1":
            continue
        if summary.get("formal_market_files_written") is not False:
            continue
        expected_sha=summary.get("1min_private_candidate_sha256")
        candidate=p.parent/"1min-candidates.parquet"
        verified_candidate=False
        if expected_sha and candidate.is_file() and not candidate.is_symlink():
            with candidate.open("rb") as f:
                digest=hashlib.sha256()
                for chunk in iter(lambda:f.read(1024*1024),b""):
                    digest.update(chunk)
                verified_candidate=digest.hexdigest()==expected_sha
        for r in doc.get("minute",[]):
            key=(r.get("month"),r.get("symbol"))
            if key not in jobs or r.get("error"):
                continue
            month=key[0]
            if r.get("formal_day_sha256")!=report["day_sha256"].get(month):
                continue
            records=r.get("records",[])
            if r.get("target_days")!=len(records):
                continue
            if r.get("formal_minute_sha256")!=report["minute_sha256"].get(month):
                # An explicit append-only rebase retains prior unresolved
                # review evidence, but only removes verified committed keys.
                committed=rebase_removed_keys(report,month,r.get("formal_minute_sha256"))
                if committed is None:
                    continue
                removed=[x for x in records if (x.get("day"),key[1]) in committed]
                if any(not committed_probe_evidence(report,month,(x.get("day"),key[1]),x.get("classification")) for x in removed):
                    continue
                records=[x for x in records if (x.get("day"),key[1]) not in committed]
            if len(records)!=len(jobs[key]):
                continue
            if {x.get("day") for x in records}!={str(d) for d in jobs[key]}:
                continue
            if not all(isinstance(x.get("classification"),str) and
                       (x["classification"]=="VERIFIED_PRIVATE_241" or x["classification"].startswith("UNRESOLVED:"))
                       for x in records):
                continue
            if any(x["classification"]=="VERIFIED_PRIVATE_241" for x in records) and not verified_candidate:
                continue
            reviewed.add(key)
    return reviewed

def code(s):
    return s[2:]+"."+s[:2]

def download(xtdata,work,kind,bucket,s,start,end):
    path=attempt_path(work,kind,bucket,s)
    path.parent.mkdir(exist_ok=True)
    with path.open("x",encoding="utf-8") as f:
        json.dump({"period":"1d" if kind=="day" else "1m","symbol":s,
                   "start":str(start),"end":str(end),"source":"exact_gap_source_pilot_v1"},f)
        f.flush()
        os.fsync(f.fileno())
    xtdata.download_history_data2([code(s)],period="1d" if kind=="day" else "1m",
        start_time=start.strftime("%Y%m%d"),end_time=end.strftime("%Y%m%d"),
        callback=None,incrementally=False)

def select_minute_jobs(jobs,attempts,reviews,*,download_budget,month=None):
    require(month in (None,"2026-10","2026-11"),"MINUTE_MONTH_SCOPE")
    keys=sorted(rank(jobs,attempts),key=lambda k:(k[1].startswith("BJ"), k in attempts,
                     -int(k[0].replace("-","")), -len(jobs[k]),k[1]))
    return [k for k in keys if (month is None or k[0]==month)
            and (not download_budget or (k not in attempts and k not in reviews))]

def interrupted_minute_jobs(jobs,attempts,reviews,month):
    """Intent exists but no complete receipt: cache-only, never redownload."""
    return [k for k in rank(jobs,attempts) if k[0]==month and k in attempts and k not in reviews]

def run(root,work,*,day_limit=3,minute_limit=3,download_budget=0,probe=False,minute_month=None,
        interrupted_only=False,checkpoint_minutes=False,priority_day_queue=False):
    dj,dr,mj,mr=plan(work)
    da,ma=attempted(work,"day",dj),attempted(work,"minute",mj)
    reviewed_m=reviewed_minute_jobs(work,mj,mr)
    dkeys=rank(dj,da)
    # Prioritize the nine SH/SZ gaps before the larger BJ backlog.
    mkeys=select_minute_jobs(mj,ma,reviewed_m,download_budget=download_budget,month=minute_month)
    if interrupted_only:
        require(day_limit==0 and download_budget==0 and minute_month is not None,"INTERRUPTED_CACHE_ONLY")
        mkeys=interrupted_minute_jobs(mj,ma,reviewed_m,minute_month)
    if checkpoint_minutes:
        require(day_limit==0,"CHECKPOINT_MINUTE_ONLY")
    if download_budget:
        dkeys=[k for k in dkeys if k not in da]
    # A wholly missing stock-year has no same-year calibration controls.
    # Prefer at least five observed dates for the first traded-source pilot;
    # retain wholly missing jobs in the plan, not as certified nontrading.
    eligible=[k for k in dkeys if len(dr[k[0]]["calendar"])-len(dj[k])>=5]
    chosen_d=(eligible+[k for k in dkeys if k not in eligible])[:day_limit]
    day_targets={}
    if priority_day_queue:
        require(day_limit>0 and minute_limit==0 and not interrupted_only and not checkpoint_minutes,"PRIORITY_DAY_ONLY")
        import backtest_day_gap_queue as Q
        queue=Q.build(dr,da)
        selected=queue["priority_jobs"][:day_limit]
        chosen_d=[(j["year"],j["symbol"]) for j in selected]
        day_targets={(j["year"],j["symbol"]):{date.fromisoformat(d) for d in j["target_dates"]} for j in selected}
        require(all(v and v<=dj[k] for k,v in day_targets.items()),"PRIORITY_DAY_SCOPE")
    # The initial mixed-market pilot passed. Exhaust remaining SH/SZ
    # exceptions first, then use the available slots for BJ history.
    chosen_m=mkeys[:minute_limit]
    # A minute job is a symbol-month; a daily job a symbol-year.
    summary={"format":"exact_gap_source_pilot_v1",
             "day_keys":sum(map(len,dj.values())),"minute_keys":sum(map(len,mj.values())),
             "day_jobs_total":len(dj),"minute_jobs_total":len(mj),
             "minute_month_scope":minute_month,
             "interrupted_cache_only":interrupted_only,
             "checkpoint_minutes":checkpoint_minutes,
             "minute_jobs_eligible_in_scope":len(mkeys),
             "day_jobs_previously_attempted":len(da),"minute_jobs_previously_attempted":len(ma),
             "minute_jobs_previously_reviewed":len(reviewed_m),
             "priority_day_queue":priority_day_queue,
             "chosen_day_jobs":[[y,s,len(day_targets.get((y,s),dj[(y,s)]))] for y,s in chosen_d],
             "chosen_minute_jobs":[[m,s,len(mj[(m,s)])] for m,s in chosen_m],
             "formal_market_files_written":False,"download_calls":0}
    print("EXACT_GAP_PLAN="+json.dumps(summary,sort_keys=True),flush=True)
    if not probe:
        return summary
    import pyarrow as pa
    import pyarrow.parquet as pq
    import backtest_targeted_day_repair as H
    import backtest_targeted_market_contract as M
    import update_market as U
    from xtquant import xtdata
    base=H.L.storage_root(root)
    out=work/("exact-source-pilot-"+datetime.now(H.L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir()
    remaining=download_budget
    day_results=[]; minute_results=[]; candidates=[]; minute_candidates=[]
    checkpoint_stockdays=0
    checkpoint_count=0
    def progress(stage,**kw):
        print("EXACT_GAP_PROGRESS="+json.dumps({"stage":stage,**kw},sort_keys=True),flush=True)
    def checkpoint(rec,rows):
        # A completed job receipt becomes independently recoverable even if
        # a later native call blocks. Publish receipt only after candidate.
        folder=work/(out.name+"-job-"+str(checkpoint_count+1).zfill(3))
        folder.mkdir()
        small={"format":"exact_gap_source_pilot_v1","formal_market_files_written":False,
               "minute_private_stockdays":len(rows)//241,"day_private_candidates":0,
               "download_calls":int(rec["download_attempted"]),"run_dir":str(folder)}
        require(len(rows)%241==0,"CHECKPOINT_ROW_COUNT")
        if rows:
            candidate=folder/"1min-candidates.parquet"
            pq.write_table(pa.Table.from_pylist(rows,schema=H.S.SCHEMA),candidate,compression="zstd")
            small["1min_private_candidate_sha256"]=H.L.hash_file(candidate)
        H.S._save(folder/"receipt.json",{"summary":small,"day":[],"minute":[rec]})
        return small["minute_private_stockdays"]
    progress("QMT_IMPORTED")
    # Read only selected annual files, not all 15 years. Bind to existing
    # exact reports; if source changed do not trust stale gap keys.
    for year in sorted({y for y,s in chosen_d},reverse=True):
        y=int(year)
        p=H.annual(base,"day",y)
        digest=dr[year].get("source_day_sha256_after") or dr[year]["source_day_sha256"]
        require(H.L.hash_file(p)==digest,"STALE_DAY_REPORT:"+year)
        syms={s for yy,s in chosen_d if yy==year}
        original={s:{} for s in syms}
        for r in H.selected_rows(p,syms):
            s=H.L.normal_symbol(r["symbol"]); d=H.L.market_ts_day(r["ts"])
            require(d not in original[s] and H.valid(r,False),"BAD_CONTROL_DAY")
            original[s][d]=r
        require(H.L.hash_file(p)==digest,"DAY_SOURCE_CHANGED")
        start,end=date(y,1,1),date(y,12,31)
        calendar=set(H.Q.read_calendar_before_download(xtdata,start,end))
        for s in sorted(syms):
            gaps=day_targets.get((year,s),dj[(year,s)])
            progress("DAY_JOB_START",year=year,symbol=s,days=len(gaps))
            require(gaps<=calendar and not gaps.intersection(original[s]),"STALE_OR_OFF_CALENDAR_GAP")
            rec={"year":y,"symbol":s,"target_days":len(gaps),"formal_control_days":len(original[s]),
                 "download_attempted":False,"formal_day_sha256":digest}
            def read():
                return H.qmt_rows(H.Q.read_qmt(xtdata,[code(s)],"1d",start,end).get(code(s)),start,end)
            try:
                raw=read()
                rec["before_raw_rows"]=len(raw)
                rec["before_positive_controls"]=sum(H.valid(raw[d]) and H.valid(original[s][d])
                                                  for d in set(raw)&set(original[s]))
                if remaining and any(d not in raw for d in gaps) and not attempt_path(work,"day",year,s).exists():
                    remaining-=1;summary["download_calls"]+=1;rec["download_attempted"]=True
                    progress("DAY_QMT_DOWNLOAD_BEGIN",year=year,symbol=s)
                    download(xtdata,work,"day",year,s,start,end)
                    progress("DAY_QMT_DOWNLOAD_END",year=year,symbol=s)
                    raw=read()
                gate=H.calibrate(original[s],raw)
                rec.update(raw_rows=len(raw),positive_controls=sum(H.valid(raw[d]) and H.valid(original[s][d])
                           for d in set(raw)&set(original[s])),calibration=gate)
                try:
                    meta=xtdata.get_instrument_detail(code(s)) or {}
                except Exception as exc:
                    meta={};rec["metadata_error"]=str(exc)[:200]
                if not isinstance(meta,dict):meta={}
                rec["metadata"]={k:str(meta.get(k,"")) for k in ("OpenDate","ExpireDate","InstrumentStatus")}
                found={}; classifications=[]
                for d in sorted(gaps):
                    status=H.classify(d,raw.get(d),gate,original[s],meta)
                    if status=="TRADED_DAY_CANDIDATE":
                        if gate["first_anchor"]<=str(d)<=gate["last_anchor"]:
                            found[(s,d)]=H.candidate(s,d,raw[d],gate)
                        else:status="TRADED_DAY_OUTSIDE_CALIBRATION_ANCHORS"
                    classifications.append({"day":str(d),"classification":status})
                approved,reasons,rollup_hashes=H.rollup_gate(base,y,original,found)
                rec["rollup_source_sha256"]=rollup_hashes
                for row in classifications:
                    key=(s,date.fromisoformat(row["day"]))
                    if key in found:
                        row["classification"]="CONFIRMED_MISSING_DAY_ROLLUP_MATCH" if key in approved else "TRADED_DAY_ROLLUP_UNRESOLVED"
                        row["rollup_reasons"]=reasons.get(key,[])
                rec["records"]=classifications
                rec["classes"]=dict(Counter(r["classification"] for r in classifications))
                candidates.extend(found[k] for k in sorted(approved))
                rec["confirmed_private_candidates"]=len(approved)
            except Exception as exc:
                rec["error"]=type(exc).__name__+":"+str(exc)[:300]
            day_results.append(rec)
            print("EXACT_GAP_DAY_PROBE="+json.dumps({k:v for k,v in rec.items() if k!="records"},sort_keys=True),flush=True)
        require(H.L.hash_file(p)==digest,"DAY_SOURCE_CHANGED")
    # Existing independent DAY is the only admission reference; no daily
    # bar manufactured from the recovered minute candidate.
    for month in sorted({m for m,s in chosen_m}):
        progress("READ_FORMAL_REFERENCES",month=month)
        refs,day_hash=M.day_rows(base,month)
        require(day_hash==mr["day_sha256"][month],"STALE_MINUTE_DAY_REFERENCE")
        p=M.month_path(base,"1min",month)
        digest=mr["minute_sha256"][month]
        require(H.L.hash_file(p)==digest,"STALE_MINUTE_REPORT")
        keys={(str(d),s) for m,s in chosen_m if m==month for d in mj[(m,s)]}
        existing=M.minute_groups(p,keys)
        require(not any(existing.values()),"TARGET_MINUTE_KEY_ALREADY_PRESENT")
        for m,s in (k for k in chosen_m if k[0]==month):
            gaps=sorted(mj[(m,s)])
            progress("JOB_START",month=m,symbol=s,days=len(gaps))
            job_candidates=[]
            rec={"month":m,"symbol":s,"target_days":len(gaps),"download_attempted":False,
                 "formal_day_sha256":day_hash,"formal_minute_sha256":digest}
            before={};errors={}
            def get(d):
                try:
                    return U._native_cache_day(xtdata,code(s),d)
                except Exception as exc:
                    errors[d]=type(exc).__name__+":"+str(exc)[:200]
                    return None
            progress("CACHE_READ_BEFORE",month=m,symbol=s)
            for d in gaps:before[d]=get(d)
            rec["before_full_native_days"]=sum(r is not None for r in before.values())
            if remaining and any(r is None for r in before.values()) and not attempt_path(work,"minute",m,s).exists():
                remaining-=1;summary["download_calls"]+=1;rec["download_attempted"]=True
                try:
                    progress("QMT_DOWNLOAD_BEGIN",month=m,symbol=s)
                    download(xtdata,work,"minute",m,s,gaps[0],gaps[-1])
                    progress("QMT_DOWNLOAD_END",month=m,symbol=s)
                except Exception as exc:
                    rec["download_error"]=str(exc)[:300]
                progress("CACHE_READ_AFTER",month=m,symbol=s)
                for d in gaps:
                    if before[d] is None:before[d]=get(d)
            records=[]
            try:
                calib=None if s.startswith("BJ") else M.D._sealed_calibration(root)
                for d in gaps:
                    try:
                        ref=refs.get((str(d),s))
                        require(H.valid(ref or {}),"NO_POSITIVE_FORMAL_DAY")
                        require(before[d] is not None,errors.get(d,"NO_NATIVE_DAY"))
                        table=U.normal_qmt_day(before[d],code(s),d,ref,calib,
                              bj_gate=U.BJ_DAILY_GATE if s.startswith("BJ") else None,
                              allow_zero_turnover_quote_only=False)
                        require(table.num_rows==241,"NOT_241")
                        job_candidates.extend(table.to_pylist())
                        status="VERIFIED_PRIVATE_241"
                    except Exception as exc:
                        status="UNRESOLVED:"+str(exc)[:220]
                    records.append({"day":str(d),"classification":status})
            except Exception as exc:
                rec["error"]=str(exc)[:300]
            rec["records"]=records
            rec["classes"]=dict(Counter(r["classification"] for r in records))
            if checkpoint_minutes:
                checkpoint_stockdays+=checkpoint(rec,job_candidates)
                checkpoint_count+=1
            else:
                minute_candidates.extend(job_candidates)
                minute_results.append(rec)
            print("EXACT_GAP_MINUTE_PROBE="+json.dumps({k:v for k,v in rec.items() if k!="records"},sort_keys=True),flush=True)
        require(H.L.hash_file(p)==digest and H.L.hash_file(M.month_path(base,"day",month))==day_hash,"MINUTE_OR_DAY_CHANGED")
    for name,rows in (("day",candidates),("1min",minute_candidates)):
        if rows:
            p=out/(name+"-candidates.parquet")
            pq.write_table(pa.Table.from_pylist(rows,schema=H.S.SCHEMA),p,compression="zstd")
            summary[name+"_private_candidate_sha256"]=H.L.hash_file(p)
    summary.update(day_private_candidates=len(candidates),minute_private_stockdays=len(minute_candidates)//241+checkpoint_stockdays,
                   checkpointed_minute_jobs=checkpoint_count,
                   run_dir=str(out),formal_market_files_written=False)
    if checkpoint_minutes:
        H.S._save(out/"batch-summary.json",summary)
    else:
        H.S._save(out/"receipt.json",{"summary":summary,"day":day_results,"minute":minute_results})
    print("EXACT_GAP_SOURCE_RESULT="+json.dumps(summary,sort_keys=True),flush=True)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--probe",action="store_true")
    p.add_argument("--day-jobs",type=int,default=3)
    p.add_argument("--minute-jobs",type=int,default=3)
    p.add_argument("--minute-month",choices=("2026-10","2026-11"))
    p.add_argument("--interrupted-only",action="store_true")
    p.add_argument("--checkpoint-minutes",action="store_true")
    p.add_argument("--priority-day-queue",action="store_true")
    p.add_argument("--download-budget",type=int,default=0)
    a=p.parse_args()
    require(0<=a.day_jobs<=10 and 0<=a.minute_jobs<=30 and 0<=a.download_budget<=30,"BOUNDED_PILOT")
    require(not a.download_budget or a.probe,"DOWNLOAD_REQUIRES_PROBE")
    kwargs=dict(day_limit=a.day_jobs,minute_limit=a.minute_jobs,download_budget=a.download_budget,probe=a.probe,minute_month=a.minute_month,
                interrupted_only=a.interrupted_only,checkpoint_minutes=a.checkpoint_minutes,priority_day_queue=a.priority_day_queue)
    require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    if a.probe:
        import live_sync as LIVE
        # Detached code worktrees must share the real production writer lock.
        LIVE.WORK=a.work.resolve().parent
        with LIVE.exclusive_writer():
            run(a.root,a.work,**kwargs)
    else:
        run(a.root,a.work,**kwargs)

if __name__=="__main__":
    main()
