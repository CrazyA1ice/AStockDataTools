#!/usr/bin/env python3
"""One exact latest-day quarantine; cache first, optional one persisted retry.

Only a complete original QMT stock-day with independent positive official
DAY agreement can become a private candidate. No formal file/ledger writes,
no inference of suspension, no replacement of the original daily receipt.
"""
from datetime import date,datetime
import argparse,json,os,sys
from pathlib import Path
from recheck_exact_open_conflicts import daily_priority_window,GATE_SHA
import backtest_exact_gap_source_pilot as P

DAY=date(2026,12,11)
MONTH="2026-12"
SYMBOL="SH605033"
CODE="605033.SH"
KEY=(str(DAY),SYMBOL)
REASON="ValueError: QMT returned no original OHLCVA 1m: 605033.SH"
RECEIPT_SHA="63895e2e5848516dd66ea36fe0b01c33eb67bdd4733b26d36ff61fe56ce5e800"
COUNTS={"1min":241,"5min":48,"15min":16,"30min":8,"60min":4}

def require(ok,msg):P.require(ok,msg)

def fetch_raw(read,download,normalize,validate,intent,*,allow_download=False):
    """Retry only absent original data, never a nonempty rejected frame."""
    calls=0;error=None
    frame=read()
    def absent(f):return f is None or getattr(f,"empty",False) is True
    if absent(frame) and allow_download and not intent.exists():
        if daily_priority_window():return None,calls,"DAILY_UPDATE_PRIORITY_WINDOW"
        with intent.open("x",encoding="utf-8") as f:
            json.dump(dict(symbol=SYMBOL,day=str(DAY),period="1m",
                           purpose="EXACT_DEC11_QUARANTINE_RETRY"),f)
            f.flush();os.fsync(f.fileno())
        calls=1
        try:download()
        except Exception as exc:error=type(exc).__name__+":"+str(exc)[:200]
        frame=read()
    if absent(frame):
        return None,calls,error or "NO_ORIGINAL_OHLCVA_CACHE"
    try:
        rows=normalize(frame)
        validate(rows)
    except Exception as exc:
        return None,calls,type(exc).__name__+":"+str(exc)[:200]
    return rows,calls,None

def partition(rec):
    require(rec.get("date")==str(DAY) and rec.get("expected_stock_days")==5578
        and rec.get("stock_days_accepted")==5577 and rec.get("quarantined")=={SYMBOL:REASON}
        and rec.get("rows")==5577*241,"DEC11_ORIGINAL_QUARANTINE")

def emit(status,**kw):
    print("DEC11_EXACT_RECHECK="+json.dumps(dict(status=status,symbol=SYMBOL,day=str(DAY),
        original_receipt_sha256=RECEIPT_SHA,formal_market_files_written=False,**kw),
        sort_keys=True,allow_nan=False),flush=True)

def run(root,module,allow_download):
    if daily_priority_window():
        emit("DAILY_UPDATE_PRIORITY_WINDOW",qmt_download_calls=0);return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import local_layout as L
    import update_market as U
    import market_month_storage as S
    import market_derived_cycles as D
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    import migrate_paid241_nov as N
    import qmt_backtest_bulk_private as Q
    from qmt_1m_probe import normalize_frame
    import pyarrow.parquet as pq
    import pyarrow as pa
    from xtquant import xtdata
    require(Path(U.__file__).resolve()==module/"update_market.py","DEC11_PRODUCTION_IMPORT")
    work=module/"work"/"backtest_targeted_repair";workspace=work.parent/"market_update"
    require(work.is_dir() and not any(p.is_symlink() for p in (work,*work.parents))
        and U.LIVE.WORK.resolve()==work.parent,"DEC11_CANONICAL_WORK")
    if daily_priority_window():
        emit("DAILY_UPDATE_PRIORITY_WINDOW",qmt_download_calls=0);return 75
    base=L.storage_root(root)
    with U.LIVE.exclusive_writer():
        require(not list(workspace.glob("intent-*.json")),"DEC11_PENDING_WRITER_INTENT")
        receipt=workspace/"daily"/(str(DAY)+".json")
        require(L.hash_file(receipt)==RECEIPT_SHA,"DEC11_ORIGINAL_RECEIPT_CHANGED")
        rec=P.load(receipt);partition(rec)
        require(rec.get("format")==U.FORMAT and rec.get("minute_grid_contract")==S.PAID_241_CONTRACT,
                "DEC11_RECEIPT_FORMAT")
        state=S.state_for(root,workspace=workspace);entry=state["periods"]["1min"][MONTH]
        require("DAILY:"+str(DAY)+":"+rec["sha256"] in entry["sources"],"DEC11_DAILY_NOT_COMMITTED")
        derived=D._ledger(root,workspace)
        files={p:M.month_path(base,p,MONTH) for p in COUNTS}
        hashes={p:L.hash_file(path) for p,path in files.items()}
        require(hashes["1min"]==entry["sha256"],"DEC11_MINUTE_LEDGER_DRIFT")
        for p in D.PERIODS:
            info=derived["months"][p][MONTH]
            require(hashes[p]==info["sha256"] and info["source_month_sha256"]==hashes["1min"],
                    "DEC11_DERIVED_LEDGER_DRIFT:"+p)
        counts={p:len(M.minute_groups(path,{KEY}).get(KEY,[])) for p,path in files.items()}
        if any(counts.values()):
            emit("ALREADY_PRESENT_OR_PARTIAL_REVIEW",formal_key_rows=counts,qmt_download_calls=0)
            return 0
        refs,day_sha=M.day_rows(base,MONTH);ref=refs.get(KEY)
        require(H.valid(ref or {}),"DEC11_NO_POSITIVE_FORMAL_DAY")
        independent=U._reference_for_day(root,DAY).get(SYMBOL)
        require(independent is not None and all(float(ref[k])==float(independent[k]) for k in U.FIELDS),
                "DEC11_OFFICIAL_DAY_REFERENCE_MISMATCH")
        calibration=S._json(U.P.BASE/"calibration"/"latest.json")
        require(calibration.get("calibration_passed") is True and
            U.P.sha_bytes(U.P.canonical(calibration))==state["qmt_calibration_sha256"],
            "DEC11_CALIBRATION_DRIFT")
        gate_sha=L.hash_file(Path(U.__file__))
        require(gate_sha==GATE_SHA,"DEC11_DEPLOYED_GATE_CHANGED")
        if daily_priority_window():
            emit("DAILY_UPDATE_PRIORITY_WINDOW",qmt_download_calls=0);return 75
        intent=work/"dec11-sh605033-1min-download-once.json"
        require(not intent.is_symlink(),"DEC11_LINKED_INTENT")
        raw,calls,error=fetch_raw(
            lambda:Q.read_qmt(xtdata,[CODE],"1m",DAY,DAY).get(CODE),
            lambda:xtdata.download_history_data2([CODE],period="1m",
                start_time=DAY.strftime("%Y%m%d"),end_time=DAY.strftime("%Y%m%d"),
                callback=None,incrementally=False),
            lambda f:normalize_frame(f,CODE,DAY,DAY),
            lambda rows:U.P.validate_full_days(rows,[DAY],CODE),
            intent,allow_download=allow_download)
        def unchanged():
            require(L.hash_file(receipt)==RECEIPT_SHA and L.hash_file(Path(U.__file__))==gate_sha
                and L.hash_file(M.month_path(base,"day",MONTH))==day_sha
                and all(L.hash_file(files[p])==h for p,h in hashes.items()),"DEC11_INPUT_CHANGED")
        notes=[];values={}
        if raw is not None:
            try:
                table=U.normal_qmt_day(raw,CODE,DAY,ref,calibration,
                    allow_zero_turnover_quote_only=False,day_advisory=notes)
                rows=table.to_pylist()
                require(M.grid_type(rows)=="NATIVE_241" and {M.key(r) for r in rows}=={KEY},
                        "DEC11_GRID_OR_KEY")
                U.verify_materialized_ohlc(rows,ref)
                # No rule inference or full-history anchor scan.
                require((workspace/"four_cycle_paid_rules.json").is_file(),"DEC11_SEALED_RULES_MISSING")
                rules=N.read_rules(root,workspace,state)["periods"]
                values={"1min":rows}
                for p in D.PERIODS:
                    rule=rules[p]
                    values[p]=D.aggregate_stock_day(rows,p,one_minute_offset_ms=0,
                        period_label_shift_ms=rule["timestamp_shift_from_1min_last_ms"],
                        volume_factor=rule["volume_factor"],amount_factor=rule["amount_factor"])
                require(all(len(values[p])==n and {M.key(r) for r in values[p]}=={KEY}
                            for p,n in COUNTS.items()),"DEC11_DERIVED_SCOPE")
            except (ValueError,KeyError,TypeError,RuntimeError) as exc:
                error=type(exc).__name__+":"+str(exc)[:200];values={}
        unchanged()
        out=work/("dec11-sh605033-recheck-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
        out.mkdir();patches={}
        for p,rows in values.items():
            file=out/(p+".parquet")
            pq.write_table(pa.Table.from_pylist(rows,schema=S.SCHEMA),file,compression="zstd")
            patches[p]=dict(rows=len(rows),sha256=L.hash_file(file))
        doc=dict(format="dec11_exact_quarantine_recheck_v1",day=str(DAY),symbol=SYMBOL,
            original_receipt_sha256=RECEIPT_SHA,day_sha256=day_sha,
            formal_sha256=hashes,gate_sha256=gate_sha,patches=patches,
            qmt_download_calls=calls,download_intent_exists=intent.exists(),
            reason=error,formal_market_files_written=False,append_authorized=False)
        S._save(out/"receipt.json",doc)
        emit("PRIVATE_FIVE_PERIOD_CANDIDATE_READY" if patches else "STILL_UNRESOLVED",
            qmt_download_calls=calls,reason=error,download_intent_exists=intent.exists(),
            formal_key_rows=counts,private_rows={p:v["rows"] for p,v in patches.items()},
            receipt_path=str(out/"receipt.json"),receipt_sha256=L.hash_file(out/"receipt.json"))
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--download-once",action="store_true")
    a=p.parse_args();return run(a.root,a.module,a.download_once)

if __name__=="__main__":sys.exit(main())
