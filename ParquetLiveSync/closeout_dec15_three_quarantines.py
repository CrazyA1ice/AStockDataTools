#!/usr/bin/env python3
"""One cache-only follow-up of the three Dec15 producer quarantines.

No history download, price reconstruction, or production write. A complete
native day must pass the strict independent DAY gate before private staging.
The one-shot intent prevents re-query after an interrupted attempt.
"""
from __future__ import annotations
import argparse,hashlib,json,re,sys
from collections import Counter
from datetime import date
from pathlib import Path
from contextlib import ExitStack
import audit_market_quarantine_readonly as AUDIT
import recheck_exact_residual_minutes as R
from recheck_exact_open_conflicts import daily_priority_window
from apply_financial_targeted_revisions import acquire_writer
import apply_capital_extension_transaction as A

DAY="2026-12-15"
SYMBOLS=("SH688549","SH688550","SH688551")
CODES=tuple(s[2:]+"."+s[:2] for s in SYMBOLS)
RUN_SHA="92b9accd1f4975d0b0499a7049eaf65f554fcd6befb504f6eec6bb8922369961"
GATE_SHA="689d2cff5cd78440c2bc2b272b7192c385d888263a5d166410fd5787c391cf24"
DAILY_SHA="f29c4ad32e1e96b9e675fb3504ac3640ec22e94c059a2a661f1168c603a6de7d"
FORMAT="dec15_three_quarantine_cache_closeout_v1"
FOLDER="dec15-three-quarantine-cache-closeout"

def need(ok,message):
    if not ok:raise ValueError(message)

def safe(p):
    need(not any(x.is_symlink() for x in (p,*p.parents)),"DEC15_LINK")

def emit(result):
    print("DEC15_QUARANTINE_CACHE="+json.dumps(result,sort_keys=True),flush=True)

def validate_original(report):
    need(report["status"]=="METADATA_MATCH_QUARANTINE_RETAINED"
        and report["run_receipt_sha256"]==RUN_SHA and report["day"]==DAY
        and report["accepted"]==5574 and report["expected"]==5577
        and report["quarantined"]==3 and report["stage_exit_code"]==0
        and report["bars_per_accepted_stock"]==241
        and report["parquet_content_sha_verified"] is True
        and report["data_quality_cleared"] is False
        and [(x["symbol"],x["category"]) for x in report["stocks"]]==
            [(s,"QMT_RAW_ONE_MINUTE_MISSING") for s in SYMBOLS],"DEC15_ORIGINAL_SCOPE")

def review(frames,inspect,admit):
    need(type(frames) is dict and set(frames)<=set(CODES),"DEC15_CACHE_RESPONSE_SCOPE")
    records=[];tables=[]
    for symbol,code in zip(SYMBOLS,CODES):
        row=dict(symbol=symbol,day=DAY,minute_usable=False,
            confirmed_suspension=False,prohibit_fill=True)
        try:
            row.update(inspect(frames.get(code)))
            if row["grid"]=="EXACT_241":
                table=admit(code,frames[code])
                need(table.num_rows==241,"DEC15_CANDIDATE_ROWS")
                tables.append(table);row["status"]="STRICT_241_PRIVATE_CANDIDATE"
            elif row["grid"]=="EMPTY_CACHE":row["status"]="SOURCE_DATE_UNAVAILABLE"
            else:row["status"]="INCOMPLETE_OR_INVALID_GRID"
        except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
            row.update(status="STRICT_REVIEW_BLOCKED",error_type=type(exc).__name__)
        records.append(row)
    return records,tables

def validate_intent(raw):
    d=json.loads(raw.decode("utf-8"))
    expected=dict(format=FORMAT,day=DAY,run_receipt_sha256=RUN_SHA,
        daily_candidate_sha256=DAILY_SHA,gate_sha256=GATE_SHA,
        symbols=list(SYMBOLS),qmt_download_calls=0)
    need(type(d) is dict and set(d)==set(expected)|{"calibration_sha256","minute_ledger_sha256"}
        and all(d.get(k)==v for k,v in expected.items())
        and type(d["qmt_download_calls"]) is int
        and all(isinstance(d[k],str) and re.fullmatch(r"[0-9a-f]{64}",d[k])
            for k in ("calibration_sha256","minute_ledger_sha256")),"DEC15_INTENT_SCOPE")
    return d

def interrupted_receipt(raw):
    """The intent proves an attempt was authorized, not that SDK read ran."""
    bindings=validate_intent(raw)
    records=[dict(symbol=s,day=DAY,status="INTERRUPTED_ATTEMPT_UNVERIFIED",
        minute_usable=False,confirmed_suspension=False,prohibit_fill=True) for s in SYMBOLS]
    return dict(**bindings,status="INTERRUPTED_ATTEMPT_CLOSED_NO_REQUERY",
        intent_sha256=hashlib.sha256(raw).hexdigest(),records=records,
        status_counts={"INTERRUPTED_ATTEMPT_UNVERIFIED":3},private_candidates=0,
        candidate_sha256=None,original_cache_calls=None,new_cache_calls=0,
        formal_market_files_written=False,append_authorized=False,
        original_quarantines_cleared=False)

def recover_interrupted(U,L,module,out,receipt_relative):
    intent=out/"intent.json";done=out/"receipt.json";candidate=out/"1min-private.parquet"
    partials=[out/(n+".capital-extension-part") for n in ("intent.json","receipt.json")]
    for path in (intent,done,candidate,*partials):safe(path)
    # Never discard or certify a surviving candidate or partial receipt.
    if not intent.is_file() or candidate.exists() or any(p.exists() for p in partials):
        emit(dict(status="INTERRUPTED_ARTIFACT_REVIEW_REQUIRED",intent_present=intent.is_file(),
            candidate_present=candidate.exists(),partial_files=[p.name for p in partials if p.exists()],
            new_cache_calls=0,formal_market_files_written=False))
        return 3
    original=AUDIT.audit(module,DAY,RUN_SHA,True,receipt_relative=receipt_relative)
    validate_original(original)
    need(L.hash_file(module/"work"/"market_update"/"daily"/(DAY+".parquet"))==DAILY_SHA,
        "DEC15_DAILY_CANDIDATE_PIN")
    need(intent.stat().st_size<=16384,"DEC15_INTENT_SIZE")
    raw=intent.read_bytes();result=interrupted_receipt(raw)
    need(intent.read_bytes()==raw and not done.exists() and not candidate.exists()
        and not any(p.exists() for p in partials),"DEC15_INTERRUPTED_ARTIFACT_CHANGED")
    A.atomic_new(done,U.P.canonical(result))
    emit(result);return 0

def run(root,module,receipt_relative,recover=False):
    if daily_priority_window():
        emit(dict(status="DAILY_UPDATE_PRIORITY_WINDOW",qmt_download_calls=0));return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import update_market as U
    import local_layout as L
    import market_month_storage as S
    import backtest_targeted_market_contract as M
    import qmt_backtest_bulk_private as Q
    import qmt_1m_probe as N
    import pyarrow as pa
    import pyarrow.parquet as pq
    need(Path(U.__file__).resolve()==module/"update_market.py"
        and U.LIVE.WORK.resolve()==module/"work"
        and L.hash_file(module/"update_market.py")==GATE_SHA,"DEC15_PRODUCTION_GATE")
    workspace=module/"work"/"market_update";out=module/"work"/"backtest_targeted_repair"/FOLDER
    done=out/"receipt.json";intent=out/"intent.json";candidate=out/"1min-private.parquet"
    for path in (workspace,out,done,intent,candidate):safe(path)
    with ExitStack() as stack:
        if not acquire_writer(stack,U.LIVE.exclusive_writer):
            emit(dict(status="CANONICAL_WRITER_BUSY",qmt_download_calls=0));return 75
        if daily_priority_window():
            emit(dict(status="DAILY_UPDATE_PRIORITY_WINDOW",qmt_download_calls=0));return 75
        if done.exists():
            result=json.loads(done.read_text(encoding="utf-8"))
            need(result["format"]==FORMAT and result["run_receipt_sha256"]==RUN_SHA
                and result["qmt_download_calls"]==0 and result["formal_market_files_written"] is False
                and [r["symbol"] for r in result["records"]]==list(SYMBOLS)
                and (L.hash_file(candidate)==result["candidate_sha256"] if result["private_candidates"] else not candidate.exists()),
                "DEC15_RECEIPT_DRIFT")
            if result["status"]=="INTERRUPTED_ATTEMPT_CLOSED_NO_REQUERY":
                need(intent.is_file() and interrupted_receipt(intent.read_bytes())==result,
                    "DEC15_INTERRUPTED_RECEIPT_DRIFT")
            emit(dict(result,reused_receipt=True,new_cache_calls=0));return 0
        if recover:
            return recover_interrupted(U,L,module,out,receipt_relative)
        need(not intent.exists() and not candidate.exists(),"DEC15_PRIOR_ATTEMPT_REVIEW_REQUIRED")
        need(not list(workspace.glob("intent-*.json")),"DEC15_MARKET_INTENT_PRESENT")
        original=AUDIT.audit(module,DAY,RUN_SHA,True,receipt_relative=receipt_relative)
        validate_original(original)
        day=date.fromisoformat(DAY)
        source=workspace/"daily"/(DAY+".parquet")
        need(L.hash_file(source)==DAILY_SHA,"DEC15_DAILY_CANDIDATE_PIN")
        state=S.state_for(root,workspace=workspace)
        entry=state["periods"]["1min"][DAY[:7]]
        need(DAY in entry["days"] and entry["minute_grid_contract"]==S.PAID_241_CONTRACT,
             "DEC15_MINUTE_LEDGER")
        base=L.storage_root(root)
        minute=M.month_path(base,"1min",DAY[:7]);safe(minute)
        # Read only the three exact stock-days, not a whole-universe audit.
        keys={(DAY,s) for s in SYMBOLS}
        need(not any(M.minute_groups(minute,keys).values()),"DEC15_TARGET_ALREADY_PRESENT")
        ref=U._reference_for_day(root,day)
        need(all(s in ref and ref[s]["volume"]>0 and ref[s]["amount"]>0 for s in SYMBOLS),
             "DEC15_POSITIVE_DAY_REFERENCE")
        cal=S._json(U.P.BASE/"calibration"/"latest.json")
        cal_sha=U.P.sha_bytes(U.P.canonical(cal))
        need(cal["calibration_passed"] is True and cal_sha==state["qmt_calibration_sha256"]
            and len(cal["providers"])==3,"DEC15_CALIBRATION")
        out.mkdir(exist_ok=True)
        bindings=dict(format=FORMAT,day=DAY,run_receipt_sha256=RUN_SHA,
            daily_candidate_sha256=DAILY_SHA,gate_sha256=GATE_SHA,
            calibration_sha256=cal_sha,minute_ledger_sha256=L.hash_file(workspace/"commits.json"),
            symbols=list(SYMBOLS),qmt_download_calls=0)
        if daily_priority_window():
            emit(dict(status="DAILY_UPDATE_PRIORITY_WINDOW",qmt_download_calls=0));return 75
        from xtquant import xtdata
        need(not intent.exists(),"DEC15_INTENT_EXISTS")
        A.atomic_new(intent,U.P.canonical(bindings))
        def inspect(frame):return R.inspect_frame(frame,day,Q,N)
        def admit(code,frame):
            raw=N.normalize_frame(frame,code,day,day)
            U.P.validate_full_days(raw,[day],code)
            # Verify paid calibration originals only if a complete candidate exists.
            for provider in cal["providers"].values():
                path=Path(provider["paid_source_path"]);safe(path)
                need(L.hash_file(path)==provider["paid_source_sha256"],"DEC15_CALIBRATION_SOURCE_CHANGED")
            table=U.normal_qmt_day(raw,code,day,ref[code[-2:]+code[:6]],cal,
                                   allow_zero_turnover_quote_only=False)
            need(M.grid_type(table.to_pylist())=="NATIVE_241"
                 and {M.key(r) for r in table.to_pylist()}=={(DAY,code[-2:]+code[:6])},
                 "DEC15_CANDIDATE_GRID_KEY")
            return table
        try:
            frames=Q.read_qmt(xtdata,list(CODES),"1m",day,day)
        except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
            records=[dict(symbol=s,day=DAY,status="CACHE_QUERY_FAILED",error_type=type(exc).__name__,
                minute_usable=False,confirmed_suspension=False,prohibit_fill=True) for s in SYMBOLS]
            tables=[]
        else:
            records,tables=review(frames,inspect,admit)
        need(L.hash_file(workspace/"commits.json")==bindings["minute_ledger_sha256"]
            and L.hash_file(source)==DAILY_SHA and L.hash_file(module/"update_market.py")==GATE_SHA,
            "DEC15_INPUT_CHANGED")
        digest=None
        if tables:
            table=pa.concat_tables(tables)
            need(table.num_rows==241*len(tables) and table.schema==U.P.PRIVATE_SCHEMA,
                "DEC15_PRIVATE_SCHEMA")
            with candidate.open("xb") as f:pq.write_table(table,f,compression="zstd")
            need(pq.read_table(candidate).equals(table),"DEC15_PRIVATE_READBACK")
            digest=L.hash_file(candidate)
        result=dict(**bindings,status="CACHE_ONLY_REVIEW_COMPLETE",records=records,
            status_counts=dict(Counter(r["status"] for r in records)),private_candidates=len(tables),
            candidate_sha256=digest,new_cache_calls=1,formal_market_files_written=False,
            append_authorized=False,original_quarantines_cleared=False)
        A.atomic_new(done,U.P.canonical(result))
        emit(result);return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    p.add_argument("--receipt-relative",default="last-afternoon-unified.json")
    p.add_argument("--recover-interrupted",action="store_true",help="Seal intent-only attempt; never query QMT")
    a=p.parse_args();return run(a.root,a.module,a.receipt_relative,a.recover_interrupted)
if __name__=="__main__":sys.exit(main())
