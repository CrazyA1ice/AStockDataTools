#!/usr/bin/env python3
"""Prepare an exact five-period append transaction, without swapping.

Only the already accepted exact patch receipt is consumed. Old files are
streamed once into private staging; original row values are not recalculated.
No writes to the formal market tree or active ledgers. Apply is a separate
step after the owner verifies this journal and scheduled update status.
"""
from __future__ import annotations
import argparse
import copy
from datetime import datetime
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P

MONTH="2026-11"
OCT="2026-10"
DEC="2026-12"
DEC_KEY=("2026-12-10","SZ300462")
DEC_REASON="ValueError: Independent official DAY materialized OHLC discrepancy: open"
OCT_PATCH_FOLDER="exact-five-period-patch-20261208-114816-132839"
OCT_STOCKDAYS=4163
OCT_DAY_SHA="a588b0bae2db4c033cbf8c3e91b2dc77e198a47373aa1e72f3acc9189fb9184e"
OCT_FORMAL_SHA={
    "1min":"f277514b55f307963d4fb4c4d45d73f9447f3cfcb9d31274a7558ed5459b5c5d",
    "5min":"68b62f6cd3221f1ae901fd42858abc77ed208783e208a4d3d02343a4703d329e",
    "15min":"18e215bc8048e465d365cce4ef069875123f563c748a401ff4e2e35535013012",
    "30min":"40dfb12e3b7041c900d53fd70eff99b095c650bef1de352c8dc87ef8f48428a1",
    "60min":"58e625315c99713ccae8624263e663b4c96c5f00933326771a3a18b707db72dc"}
OCT_PATCH_SHA={
    "1min":"cda5a52e5b082907297d1c917d465ed2b3264ec6a953152831070bfeb454d8fd",
    "5min":"4fdfa751095e3c85d753b94abf3a9777ef4f523c50cfe4e60813093141c0272b",
    "15min":"3af551376f5151923e9903ee3a4d815bdcaad93c0d29f775d08d383c3019b50e",
    "30min":"1921619f35ae854a9153ae9f359ab90750a701825f549d39682182970ecb83e9",
    "60min":"0f7f2cee1fdc2ed85d468ddeecfbdf8f89759158dc50441f7e68791e43abacdd"}
OCT_BASE_NATIVE=89975
OCT_BASE_ROWS=21685175
PERIOD_COUNTS={"1min":241,"5min":48,"15min":16,"30min":8,"60min":4}
FORMAT="backtest_exact_append_transaction_v1"
NARROW_HISTORY_KIND="CONFIRMED_ZERO_TURNOVER_OPEN_CLOSE_HISTORY"
NARROW_GATE_SHA="d1f57a8b99ba2ae2fecd80c8be0b01bf7bbc50ee4df68ca301e653d1c104efaf"
NARROW_OCT_PATCH_FOLDER="exact-five-period-patch-20261213-223510-523288"
NARROW_OCT_PATCH_SHA="38e5183c9bae028a20677195d4db328c22e1d4b33e4b1f51f9cc1570c211fa36"
NARROW_OCT_STOCKDAYS=135
# Stage only: the old apply path must NOT recognize this private patch.
RESIDUAL_OCT_PATCH_FOLDER="residual-strict-five-period-20261214-230120-210710"
RESIDUAL_OCT_PATCH_SHA="f11171be8c9442ebacf16043b7ccb90f953060ad7dfe2e633bef112c52ce56df"
RESIDUAL_OCT_REPORT_SHA="af667c5f4fffff0203462054a8549389e44920a3f3ef8b7c622973a18ab38649"
RESIDUAL_OCT_COUNT=35
RESIDUAL_OCT_KIND="STRICT_RESIDUAL_NATIVE_241_HISTORY"
RESIDUAL_OCT_PROOF_FIELD="october_strict_residual_append"
RESIDUAL_NOV_PATCH_FOLDER="residual-strict-five-period-20261214-230203-424148"
RESIDUAL_NOV_PATCH_SHA="044371634f38c433bae8f0b5941527a93802f6f160e895eeaed4609f06124772"
RESIDUAL_NOV_REPORT_SHA="c6c312e91eca452d224abf8a0dc21863c1ac68647c0fb6fe830b781d81ce61ed"
RESIDUAL_NOV_COUNT=13
RESIDUAL_NOV_KIND="STRICT_RESIDUAL_NATIVE_241_HISTORY"

def validate_residual_november_scope(doc,month,folder,digest):
    from prepare_residual_strict_five_period_patch import PINS,FORMAT as PRIVATE_FORMAT
    P.require(month==MONTH and folder==RESIDUAL_NOV_PATCH_FOLDER and digest==RESIDUAL_NOV_PATCH_SHA,
              "RESIDUAL_NOV_STAGE_OWNER_PATCH_PIN")
    P.require(doc.get("format")==PRIVATE_FORMAT and doc.get("month")==MONTH
        and doc.get("stockdays")==RESIDUAL_NOV_COUNT and doc.get("quote_review_stockdays")==35
        and doc.get("append_authorized") is False
        and doc.get("formal_market_files_written") is False and doc.get("qmt_download_calls")==0
        and doc.get("minute_report_sha256")==RESIDUAL_OCT_REPORT_SHA
        and doc.get("production_gate_sha256")==NARROW_GATE_SHA
        and doc.get("source_receipt_sha256")==PINS[MONTH][1]
        and doc.get("source_candidate_sha256")==PINS[MONTH][2]
        and doc.get("day_sha256")==P.NARROW_NOV_DAY_SHA
        and doc.get("formal_sha256",{}).get("1min")==P.NARROW_NOV_NEW_SHA,
        "RESIDUAL_NOV_STAGE_RECEIPT_BINDING")
    # This adaptation is in memory only; the old apply path cannot use this receipt.
    m={**doc,"append_only_ready":True,"existing_derived_conflicts":{}}
    m,keys=validate_scope(dict(format="backtest_exact_five_period_patch_v1",
        append_only_ready=True,formal_market_files_written=False,
        stockdays=RESIDUAL_NOV_COUNT,months=[m]),MONTH)
    P.require(all("2026-11-01"<=d<="2026-11-26" and len(s)==8
        and s[:2] in ("BJ","SH","SZ") and s[2:].isdigit() for d,s in keys),
        "RESIDUAL_NOV_STAGE_KEY_SCOPE")
    return m,keys

def validate_residual_november_report(report,classes,keys,report_sha,backup_sha):
    P.require(report_sha==RESIDUAL_NOV_REPORT_SHA and backup_sha==RESIDUAL_OCT_REPORT_SHA,
              "RESIDUAL_NOV_STAGE_REPORT_PIN")
    chain=P.rebase_chain(report)
    P.require(any(P.narrow_nov_proof(p) for p in chain)
        and any(P.residual_oct_proof(p) for p in chain)
        and report["minute_sha256"][OCT]==P.RESIDUAL_OCT_NEW_SHA
        and report["day_sha256"][OCT]==OCT_DAY_SHA
        and report["minute_sha256"][MONTH]==P.NARROW_NOV_NEW_SHA
        and report["day_sha256"][MONTH]==P.NARROW_NOV_DAY_SHA,
        "RESIDUAL_NOV_STAGE_REPORT_BASE")
    P.require(len(keys)==RESIDUAL_NOV_COUNT and
        keys=={k for k,v in classes.items() if k[0][:7]==MONTH and v=="QMT_INCOMPLETE_GRID"},
        "RESIDUAL_NOV_STAGE_PRIOR_CLASS")

def validate_residual_october_scope(doc,month,folder,digest):
    from prepare_residual_strict_five_period_patch import PINS,FORMAT as PRIVATE_FORMAT
    P.require(month==OCT and folder==RESIDUAL_OCT_PATCH_FOLDER and digest==RESIDUAL_OCT_PATCH_SHA,
              "RESIDUAL_STAGE_OWNER_PATCH_PIN")
    P.require(doc.get("format")==PRIVATE_FORMAT and doc.get("month")==OCT
        and doc.get("stockdays")==RESIDUAL_OCT_COUNT
        and doc.get("quote_review_stockdays")==56
        and doc.get("append_authorized") is False
        and doc.get("formal_market_files_written") is False
        and doc.get("qmt_download_calls")==0
        and doc.get("minute_report_sha256")==RESIDUAL_OCT_REPORT_SHA
        and doc.get("production_gate_sha256")==NARROW_GATE_SHA
        and doc.get("source_receipt_sha256")==PINS[OCT][1]
        and doc.get("source_candidate_sha256")==PINS[OCT][2]
        and doc.get("day_sha256")==OCT_DAY_SHA
        and doc.get("formal_sha256",{}).get("1min")==P.NARROW_OCT_NEW_SHA,
        "RESIDUAL_STAGE_RECEIPT_BINDING")
    # Adapt in memory for shared stage checks; never publish a ready receipt.
    m={**doc,"append_only_ready":True,"existing_derived_conflicts":{}}
    m,keys=validate_scope(dict(format="backtest_exact_five_period_patch_v1",
        append_only_ready=True,formal_market_files_written=False,
        stockdays=RESIDUAL_OCT_COUNT,months=[m]),OCT)
    P.require(all("2026-10-14"<=d<="2026-10-30" and s.startswith("BJ")
        and len(s)==8 and s[2:].isdigit() for d,s in keys),"RESIDUAL_STAGE_KEY_SCOPE")
    return m,keys

def validate_residual_october_base(entry,S):
    P.require(S.accepted_historical_contract(OCT,entry)
        and entry.get("minute_grid_contract")==S.PAID_241_OCT_EXCEPTION_CONTRACT
        and entry.get("sha256")==P.NARROW_OCT_NEW_SHA
        and entry.get("rows")==22720993 and entry.get("native_241_stockdays")==94273
        and "october_exact_append" in entry and "october_narrow_open_append" in entry
        and RESIDUAL_OCT_PROOF_FIELD not in entry,"RESIDUAL_STAGE_BASE_CONTRACT")

def validate_scope(doc,month=MONTH):
    P.require(month in (MONTH,OCT,DEC),"MONTH_SCOPE")
    P.require(doc.get("format")=="backtest_exact_five_period_patch_v1"
              and doc.get("append_only_ready") is True
              and doc.get("formal_market_files_written") is False,"PATCH_NOT_READY")
    P.require(len(doc["months"])==1 and doc["months"][0]["month"]==month,"NOVEMBER_ONLY" if month==MONTH else "OCTOBER_ONLY")
    m=doc["months"][0]
    keys={tuple(k) for k in m["keys"]}
    P.require(len(keys)==len(m["keys"])==m["stockdays"]==doc["stockdays"] and bool(keys),"PATCH_KEY_COUNT")
    P.require(all(len(k)==2 and k[0].startswith(month+"-") for k in keys),"PATCH_KEY_SCOPE")
    P.require(m["append_only_ready"] is True and not m["existing_derived_conflicts"],"DERIVED_CONFLICT")
    P.require(set(m["patches"])==set(PERIOD_COUNTS) and set(m["formal_sha256"])==set(PERIOD_COUNTS),"PATCH_PERIOD_SCOPE")
    for p,n in PERIOD_COUNTS.items():
        P.require(m["patches"][p]["rows"]==n*len(keys),"PATCH_ROW_COUNT:"+p)
    if doc.get("repair_kind")==NARROW_HISTORY_KIND:
        P.require(((month==MONTH and 1<=len(keys)<=143) or (month==OCT and len(keys)==NARROW_OCT_STOCKDAYS)) and doc.get("qmt_download_calls")==0
                  and doc.get("production_gate_sha256")==NARROW_GATE_SHA,
                  "NARROW_HISTORY_MONTH_SCOPE")
    if month==DEC:
        P.require(keys=={DEC_KEY} and doc.get("repair_kind")=="CONFIRMED_ZERO_TURNOVER_OPEN_CLOSE"
                  and doc.get("qmt_download_calls")==0,"DECEMBER_EXACT_SCOPE")
    return m,keys

def validate_october(m,keys):
    P.require(len(keys)==OCT_STOCKDAYS and m["day_sha256"]==OCT_DAY_SHA
              and m["formal_sha256"]==OCT_FORMAL_SHA,"OCTOBER_PINNED_BASE")
    P.require(all(m["patches"][p]["sha256"]==h for p,h in OCT_PATCH_SHA.items()),"OCTOBER_PINNED_PATCH")
    P.require(all("2026-10-14"<=d<="2026-10-30" and len(s)==8
                  and s.startswith("BJ") and s[2:].isdigit() for d,s in keys),"OCTOBER_EXACT_SCOPE")

def stream_append(source,patch,dest,style,keys,period,month=MONTH):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import local_layout as L
    import market_month_storage as S
    import backtest_targeted_market_contract as M
    P.require(not dest.exists() and not dest.is_symlink(),"STAGE_EXISTS")
    table=pq.read_table(patch)
    P.require(table.schema==S.SCHEMA,"PATCH_SCHEMA")
    rows=table.to_pylist()
    by={}
    for r in rows:
        k=M.key(r)
        by.setdefault(k,set())
        P.require(r["ts"] not in by[k],"DUPLICATE_PATCH_TIMESTAMP")
        by[k].add(r["ts"])
    P.require(set(by)==keys and all(len(v)==PERIOD_COUNTS[period] for v in by.values()),"PATCH_ACTUAL_KEYS")
    P.require(len(L.checked_records(table,target_year=int(month[:4]),target_month=int(month[5:])))==len(rows),"PATCH_RECORDS")
    old_count=0
    with pq.ParquetFile(source) as reader:
        P.require(reader.schema_arrow==S.SCHEMA,"SOURCE_SCHEMA")
        expected_old=reader.metadata.num_rows
        with pq.ParquetWriter(dest,S.SCHEMA,compression="zstd") as writer:
            for batch in reader.iter_batches(batch_size=65536,use_threads=False):
                writer.write_table(pa.Table.from_batches([batch]))
                old_count+=batch.num_rows
            P.require(old_count==expected_old,"OLD_ROW_CONSERVATION")
            writer.write_table(L.in_original_schema(table,S.SCHEMA,style))
    with pq.ParquetFile(dest) as pf:
        P.require(pf.metadata.num_rows==old_count+len(rows) and pf.schema_arrow==S.SCHEMA,"STAGED_FOOTER")
    observed=M.minute_groups(dest,keys)
    P.require(set(observed)==keys,"STAGED_KEYS")
    fields=("open","high","low","close","volume","amount")
    expected={(M.key(r),r["ts"]):tuple(r[f] for f in fields) for r in rows}
    actual={(M.key(r),r["ts"]):tuple(r[f] for f in fields) for values in observed.values() for r in values}
    P.require(sum(map(len,observed.values()))==len(rows) and actual==expected,"STAGED_PATCH_VALUES")
    return old_count,len(rows)

def run(root,work,patch_dir,*,month=MONTH,residual_october_stage=False,residual_november_stage=False):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import local_layout as L
    import market_month_storage as S
    import market_derived_cycles as D
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    import update_market as U
    import migrate_paid241_nov as N
    import finish_paid241_cutover as F
    import prepare_paid241_nov_replacement as B
    P.require(not (residual_october_stage and residual_november_stage),"RESIDUAL_STAGE_MODE")
    residual=residual_october_stage
    residual_nov=residual_november_stage
    residual_any=residual or residual_nov
    P.require(patch_dir.resolve().parent==work.resolve() and not patch_dir.is_symlink()
        and (patch_dir.name==RESIDUAL_OCT_PATCH_FOLDER if residual
             else patch_dir.name==RESIDUAL_NOV_PATCH_FOLDER if residual_nov
             else patch_dir.name.startswith("exact-five-period-patch-")),"PATCH_DIR_SCOPE")
    receipt=patch_dir/"receipt.json"
    proof=N.sha(receipt)
    patch_doc=P.load(receipt)
    if residual:
        m,keys=validate_residual_october_scope(patch_doc,month,patch_dir.name,proof)
    elif residual_nov:
        m,keys=validate_residual_november_scope(patch_doc,month,patch_dir.name,proof)
    else:
        m,keys=validate_scope(patch_doc,month)
    narrow=patch_doc.get("repair_kind")==NARROW_HISTORY_KIND
    if narrow or residual_any:
        from recheck_exact_open_conflicts import daily_priority_window
        P.require(not daily_priority_window(),"NARROW_HISTORY_DAILY_UPDATE_PRIORITY_STOP")
    if month==OCT and not narrow and not residual:
        P.require(patch_dir.name==OCT_PATCH_FOLDER,"OCTOBER_PATCH_FOLDER")
        validate_october(m,keys)
    if month==OCT and narrow:
        P.require(patch_dir.name==NARROW_OCT_PATCH_FOLDER and proof==NARROW_OCT_PATCH_SHA
                  and m["day_sha256"]==OCT_DAY_SHA,"NARROW_OCTOBER_EXACT_PATCH_PIN")
    base=L.storage_root(root)
    workspace=work.parent/"market_update"
    P.require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    report_path=work/"minute-exact-review.json"
    report_at_start=N.sha(report_path) if narrow or residual_any else None
    if narrow:
        P.require(N.sha(work.parent.parent/"update_market.py")==NARROW_GATE_SHA
                  and N.sha(Path(U.__file__))==NARROW_GATE_SHA,"NARROW_HISTORY_GATE_CHANGED")
        if month==OCT:
            # The November transaction must have committed and rebased first:
            # both months share minute/derived ledger files. Bind the old
            # October patch to its original immutable report backup, then
            # verify current October scope against the rebased report.
            import backtest_exact_gap_closeout as C
            _,_,jobs,r=P.plan(work)
            P.require(any(P.narrow_nov_proof(p) for p in P.rebase_chain(r))
                      and r["day_sha256"][month]==m["day_sha256"]
                      and r["minute_sha256"][month]==m["formal_sha256"]["1min"],
                      "NARROW_OCTOBER_AFTER_NOVEMBER_REBASE")
            old_report=work/("minute-exact-review-pre-append-"+patch_doc["minute_report_sha256"]+".json")
            P.require(N.sha(old_report)==patch_doc["minute_report_sha256"],"NARROW_OCTOBER_ORIGINAL_REPORT")
            classes=C.classify_keys(work,jobs,r)
            P.require(keys=={k for k,v in classes.items() if k[0][:7]==month and v=="OPEN_PRICE_CONFLICT"},
                      "NARROW_OCTOBER_EXACT_SCOPE")
        else:
            P.require(report_at_start==patch_doc["minute_report_sha256"],"NARROW_HISTORY_EVIDENCE_CHANGED")
    if residual_any:
        from backtest_exact_gap_transaction_apply import verify_narrow_gate
        import backtest_exact_gap_closeout as C
        import prepare_residual_strict_five_period_patch as Q
        verify_narrow_gate(work.parent.parent/"update_market.py",Path(U.__file__),NARROW_GATE_SHA)
        _,_,jobs,r=P.plan(work)
        classes=C.classify_keys(work,jobs,r)
        if residual_nov:
            original_report=work/("minute-exact-review-pre-append-"+RESIDUAL_OCT_REPORT_SHA+".json")
            validate_residual_november_report(r,classes,keys,report_at_start,N.sha(original_report))
        else:
            P.require(report_at_start==RESIDUAL_OCT_REPORT_SHA,"RESIDUAL_STAGE_REPORT_CHANGED")
            P.require(all(classes.get(k)=="QMT_INCOMPLETE_GRID" for k in keys),
                      "RESIDUAL_STAGE_PRIOR_CLASS")
            P.require(any(P.narrow_oct_proof(p) for p in P.rebase_chain(r))
                      and r["minute_sha256"][OCT]==P.NARROW_OCT_NEW_SHA
                      and r["day_sha256"][OCT]==OCT_DAY_SHA,"RESIDUAL_STAGE_REPORT_BASE")
        source_folder,source_receipt_sha,source_candidate_sha,_=Q.PINS[month]
        source_receipt=work/source_folder/"receipt.json"
        source_candidate=source_receipt.parent/"1min-review.parquet"
        P.require(not source_receipt.parent.is_symlink()
                  and N.sha(source_receipt)==source_receipt_sha
                  and N.sha(source_candidate)==source_candidate_sha,"RESIDUAL_STAGE_SOURCE_PIN")
    state=S.state_for(root,workspace=workspace)
    derived=D._ledger(root,workspace)
    entry=state["periods"]["1min"][month]
    if month==OCT:
        P.require(entry.get("minute_grid_contract")==S.PAID_241_OCT_EXCEPTION_CONTRACT
                  and S.accepted_historical_contract(month,entry),"OCTOBER_LEGACY_CONTRACT")
        if residual:
            validate_residual_october_base(entry,S)
        elif narrow:
            P.require(entry["sha256"]==S.OCT_EXACT_APPEND_NEW_SHA
                      and entry["rows"]==OCT_BASE_ROWS+241*OCT_STOCKDAYS
                      and entry["native_241_stockdays"]==OCT_BASE_NATIVE+OCT_STOCKDAYS
                      and "october_exact_append" in entry and "october_narrow_open_append" not in entry,
                      "NARROW_OCTOBER_FIRST_APPEND_REQUIRED")
        else:
            P.require(entry["rows"]==OCT_BASE_ROWS and entry["native_241_stockdays"]==OCT_BASE_NATIVE
                      and "october_exact_append" not in entry,"OCTOBER_ORIGINAL_APPEND_SCOPE")
        P.require(not keys&set(S.OCT_LEGACY_EXCEPTIONS),"OCTOBER_LEGACY_KEY_COLLISION")
    else:
        P.require(entry.get("minute_grid_contract")==S.PAID_241_CONTRACT,"MINUTE_CONTRACT")
    if residual_any:
        if residual_nov:
            oct_entry=state["periods"]["1min"][OCT]
            P.require(S.accepted_historical_contract(OCT,oct_entry)
                and oct_entry["sha256"]==P.RESIDUAL_OCT_NEW_SHA
                and N.sha(M.month_path(base,"1min",OCT))==P.RESIDUAL_OCT_NEW_SHA
                and N.sha(M.month_path(base,"day",OCT))==OCT_DAY_SHA
                and entry["sha256"]==P.NARROW_NOV_NEW_SHA,
                "RESIDUAL_NOV_STAGE_COMMITTED_OCTOBER")
        strict,quote=Q.receipt_keys(P.load(source_receipt),month,m["day_sha256"],
            m["formal_sha256"]["1min"],classes,state["qmt_calibration_sha256"])
        P.require(strict==keys and not strict&quote,"RESIDUAL_STAGE_STRICT_KEYS")
        original=pq.read_table(source_candidate)
        P.require(original.schema==S.SCHEMA and original.num_rows==241*(len(strict)+len(quote)),
                  "RESIDUAL_STAGE_SOURCE_SCHEMA")
        prior_rows=[r for r in original.to_pylist() if M.key(r) in strict]
        patch_rows=pq.read_table(patch_dir/month/"1min.parquet").to_pylist()
        order=lambda r:(M.key(r),r["ts"])
        P.require(len(prior_rows)==241*len(strict)
            and sorted(prior_rows,key=order)==sorted(patch_rows,key=order),
            "RESIDUAL_STAGE_SOURCE_VALUES")
        del original,prior_rows,patch_rows
    targets={p:M.month_path(base,p,month) for p in PERIOD_COUNTS}
    targets.update(minute_ledger=workspace/"commits.json",derived_ledger=workspace/"four_cycle_commits.json")
    for p in D.PERIODS:targets["tx_"+p]=F.txpath(workspace,p,month)
    before={k:N.sha(v) for k,v in targets.items()}
    P.require(entry["sha256"]==before["1min"]==m["formal_sha256"]["1min"],"MINUTE_SOURCE_DRIFT")
    refs,day_sha=M.day_rows(base,month)
    P.require(day_sha==m["day_sha256"],"DAY_SOURCE_DRIFT")
    for p in D.PERIODS:
        e=derived["months"][p][month]
        P.require(e["sha256"]==before[p]==m["formal_sha256"][p] and e["source_month_sha256"]==before["1min"],"DERIVED_SOURCE_DRIFT:"+p)
        F.validate_prior(targets["tx_"+p],p,month,{before[p]})
    for p in PERIOD_COUNTS:
        P.require(not any(M.minute_groups(targets[p],keys).values()),"EXISTING_STOCKDAY:"+p)
        patch=patch_dir/month/(p+".parquet")
        P.require(Path(m["patches"][p]["path"]).resolve()==patch.resolve() and N.sha(patch)==m["patches"][p]["sha256"],"PATCH_HASH:"+p)
    source=pq.read_table(patch_dir/month/"1min.parquet")
    groups={}
    for r in source.to_pylist():groups.setdefault(M.key(r),[]).append(r)
    P.require(set(groups)==keys,"MINUTE_PATCH_SCOPE")
    rules=N.read_rules(root,workspace,state)["periods"]
    for k,rows in groups.items():
        rows.sort(key=lambda r:r["ts"])
        P.require(M.grid_type(rows)=="NATIVE_241" and H.valid(refs.get(k,{}) or {}),"GRID_OR_DAY")
        if month==DEC:
            r=S._json(workspace/"daily"/(DEC_KEY[0]+".json"))
            P.require(r.get("quarantined",{}).get(DEC_KEY[1])==DEC_REASON
                      and r.get("date")==DEC_KEY[0]
                      and "DAILY:"+DEC_KEY[0]+":"+r["sha256"] in entry["sources"],"DECEMBER_ORIGINAL_QUARANTINE")
            U.verify_materialized_ohlc(rows,refs[k],first_traded_open=True)
        elif narrow:
            try:U.verify_materialized_ohlc(rows,refs[k])
            except ValueError as exc:
                P.require(str(exc)=="Independent official DAY materialized OHLC discrepancy: open",
                          "NARROW_HISTORY_NOT_OPEN_ONLY:"+str(exc))
            else:raise ValueError("NARROW_HISTORY_STRICT_NOW_PASSES")
            U.verify_materialized_ohlc(rows,refs[k],first_traded_open=True)
        else:
            U.verify_materialized_ohlc(rows,refs[k])
    for p in D.PERIODS:
        rule=rules[p];expected=[]
        for k in sorted(keys):
            expected.extend(D.aggregate_stock_day(groups[k],p,one_minute_offset_ms=0,
                period_label_shift_ms=rule["timestamp_shift_from_1min_last_ms"],
                volume_factor=rule["volume_factor"],amount_factor=rule["amount_factor"]))
        actual=pq.read_table(patch_dir/month/(p+".parquet")).to_pylist()
        order=lambda r:(M.key(r),r["ts"])
        P.require(sorted(actual,key=order)==sorted(expected,key=order),"DERIVED_PATCH_CHANGED:"+p)
    del source,groups,actual,expected
    folder=work/("exact-append-transaction-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    folder.mkdir()
    backups=folder/"backups"
    files={};counts={}
    for p in PERIOD_COUNTS:
        with pq.ParquetFile(targets[p]) as pf:
            first=next(pf.iter_batches(columns=["symbol"],batch_size=4096),None)
        P.require(first is not None,"EMPTY_FORMAL_PERIOD")
        style=L.symbol_style(pa.Table.from_batches([first]))
        if p=="1min":P.require(style==entry["symbol_style"],"MINUTE_SYMBOL_STYLE")
        dest=folder/(p+".parquet")
        old,added=stream_append(targets[p],patch_dir/month/(p+".parquet"),dest,style,keys,p,month)
        P.require(added==m["patches"][p]["rows"],"ADDED_COUNT")
        if p=="1min":P.require(old==entry["rows"],"OLD_LEDGER_COUNT")
        files[p]=dest;counts[p]={"old_rows":old,"added":added,"total_rows":old+added}
        print("EXACT_APPEND_STAGED="+json.dumps({"period":p,**counts[p]}),flush=True)
    new=copy.deepcopy(state);new_entry=new["periods"]["1min"][month]
    new_entry.update(sha256=N.sha(files["1min"]),rows=counts["1min"]["total_rows"],
                     previous_sha256=before["1min"],backup=str(backups/"1min.parquet"),
                     sources=sorted(set(entry["sources"])|{"EXACT_GAP_APPEND:"+proof}))
    if month==OCT:
        legacy=set(S.OCT_LEGACY_EXCEPTIONS)
        original=M.minute_groups(targets["1min"],legacy)
        staged=M.minute_groups(files["1min"],legacy)
        P.require(set(original)==set(staged)==legacy
                  and all(len(original[k])==len(staged[k])==240 for k in legacy)
                  and all(sorted(original[k],key=lambda r:r["ts"])==sorted(staged[k],key=lambda r:r["ts"])
                          for k in legacy),"OCTOBER_LEGACY_VALUES_CHANGED")
        P.require(new_entry["rows"]==entry["rows"]+241*len(keys),"OCTOBER_ROW_CONSERVATION")
        new_entry.update(native_241_stockdays=entry["native_241_stockdays"]+len(keys),
                         previous_sha256=entry["previous_sha256"],backup=entry.get("backup"))
        proof_field=(RESIDUAL_OCT_PROOF_FIELD if residual else
                     "october_narrow_open_append" if narrow else "october_exact_append")
        new_entry[proof_field]={"format":proof_field+"_v1",
                            "base_sha256":before["1min"],"new_sha256":new_entry["sha256"],
                            "patch_receipt_sha256":proof,"stockdays":len(keys),
                            "backup":str(backups/"1min.parquet")}
        if narrow or residual:
            P.require(new_entry["october_exact_append"]==entry["october_exact_append"],"OCTOBER_FIRST_PROOF_CHANGED")
        if residual:
            P.require(new_entry["october_narrow_open_append"]==entry["october_narrow_open_append"]
                      and new_entry["native_241_stockdays"]==94308
                      and new_entry["rows"]==22729428,"RESIDUAL_STAGE_THIRD_PROOF")
        print("OCTOBER_LEGACY_PRESERVED="+json.dumps({"stockdays":len(legacy),"rows":240*len(legacy),
              "native_241_stockdays":new_entry["native_241_stockdays"],"total_rows":new_entry["rows"],
              "production_guard_required":True},sort_keys=True),flush=True)
    for p in D.PERIODS:
        derived["months"][p][month].update(sha256=N.sha(files[p]),source_month_sha256=new_entry["sha256"])
        k="tx_"+p;files[k]=folder/(k+".json")
        S._save(files[k],F.txdoc(p,month,before[p],N.sha(files[p]),
            {"path":str(backups/(p+".parquet")),"sha256":before[p]},counts[p]["total_rows"],proof))
    for k,doc in (("minute_ledger",new),("derived_ledger",derived)):
        files[k]=folder/(k+".json");S._save(files[k],doc)
    entries={}
    for k,target in targets.items():
        P.require(N.sha(target)==before[k],"TARGET_CHANGED:"+k)
        backup=backups/(k+target.suffix)
        if before[k]:B.backup_once(target,backup,before[k])
        entries[k]={"old":before[k],"new":N.sha(files[k]),"backup":str(backup) if before[k] else None}
    P.require(N.sha(receipt)==proof and N.sha(M.month_path(base,"day",month))==day_sha,"EVIDENCE_CHANGED")
    if narrow:
        P.require(N.sha(work.parent.parent/"update_market.py")==NARROW_GATE_SHA
                  and N.sha(report_path)==report_at_start,
                  "NARROW_HISTORY_EVIDENCE_CHANGED")
    if residual_any:
        verify_narrow_gate(work.parent.parent/"update_market.py",Path(U.__file__),NARROW_GATE_SHA)
        P.require(N.sha(report_path)==report_at_start
                  and N.sha(source_receipt)==source_receipt_sha
                  and N.sha(source_candidate)==source_candidate_sha,
                  "RESIDUAL_STAGE_EVIDENCE_CHANGED")
        if residual_nov:
            P.require(N.sha(original_report)==RESIDUAL_OCT_REPORT_SHA
                and N.sha(M.month_path(base,"1min",OCT))==P.RESIDUAL_OCT_NEW_SHA
                and N.sha(M.month_path(base,"day",OCT))==OCT_DAY_SHA,
                "RESIDUAL_NOV_STAGE_OTHER_MONTH_CHANGED")
    P.require(all(N.sha(targets[k])==v for k,v in before.items()),"FINAL_SOURCE_CHANGED")
    journal={"format":FORMAT,"root":str(base.resolve()),"month":month,"patch_receipt_sha256":proof,
             "day_sha256":day_sha,"entries":entries,"counts":counts,"stockdays":len(keys),
             "formal_market_files_written":False,"status":"PREPARED_NOT_APPLIED","run_dir":str(folder)}
    if residual_any:
        journal.update(repair_kind=RESIDUAL_NOV_KIND if residual_nov else RESIDUAL_OCT_KIND,append_authorized=False,
                       source_receipt_sha256=source_receipt_sha,
                       source_candidate_sha256=source_candidate_sha,
                       minute_report_sha256=report_at_start,
                       production_guard_required=not residual_nov)
    S._save(folder/"journal.json",journal)
    print("EXACT_APPEND_TRANSACTION_RESULT="+json.dumps({**journal,"journal_sha256":N.sha(folder/"journal.json")},sort_keys=True),flush=True)
    return journal

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","work","patch-dir"):p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--month",choices=(MONTH,OCT,DEC),default=MONTH)
    modes=p.add_mutually_exclusive_group()
    modes.add_argument("--residual-october-stage",action="store_true")
    modes.add_argument("--residual-november-stage",action="store_true")
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():
        run(a.root,a.work,a.patch_dir,month=a.month,residual_october_stage=a.residual_october_stage,
            residual_november_stage=a.residual_november_stage)

if __name__=="__main__":main()
