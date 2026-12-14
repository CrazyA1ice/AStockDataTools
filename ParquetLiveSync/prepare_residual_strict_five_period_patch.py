#!/usr/bin/env python3
"""Build private five-period patches ONLY for the 48 strict cache candidates.

Revalidate the exact owner receipts and current formal files. The 91 quote-only
days are measured separately, never inserted into these patches. No QMT reads,
downloads, formal writes, scheduler edits or transaction authorization.
"""
from collections import Counter,defaultdict
from datetime import datetime
import argparse,json,math,sys
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_exact_gap_closeout as C
import recheck_exact_residual_minutes as R
from recheck_exact_open_conflicts import GATE_SHA,daily_priority_window
import backtest_exact_gap_transaction_prepare as T

MONTHS=tuple(R.EXPECTED)
STRICT="STRICT_241_PRIVATE_CANDIDATE"
QUOTE="QUOTE_ONLY_EXTREMA_PRIVATE_REVIEW"
PINS={
    "2026-10":("residual-minute-review-20261214-223312-461055",
        "4778b6cf425345238dfc45aff4265b0852bf074add69fbb8096fdeb0ee9fc4af",
        "2665d8a31ecf7d950f657b095a7c8d86332b111930f55787bdf1e67fb1ef92f2",
        {STRICT:35,QUOTE:56,"GRID_STILL_UNRESOLVED":4,"STILL_UNRESOLVED":1}),
    "2026-11":("residual-minute-review-20261214-223346-456204",
        "69a7d1bd17c1b70272428e5636955793d9a62823693a4e4bfca9d04b09329768",
        "31f6e6d10b2556474fa414df0a196d13e717ea6b17db0df87c0889f7a3b588ab",
        {STRICT:13,QUOTE:35}),
}
FORMAT="residual_strict_five_period_private_patch_v1"

def receipt_keys(doc,month,day_sha,minute_sha,classes,calibration_sha):
    folder,receipt_sha,candidate_sha,counts=PINS[month]
    P.require(doc.get("format")==R.FORMAT and doc.get("month")==month
        and doc.get("bindings")==dict(report_sha256=R.REPORT_SHA,day_sha256=day_sha,
            minute_sha256=minute_sha,gate_sha256=GATE_SHA,calibration_sha256=calibration_sha)
        and doc.get("candidate_sha256")==candidate_sha
        and doc.get("append_authorized") is False
        and doc.get("formal_market_files_written") is False and doc.get("qmt_download_calls")==0,
        "RESIDUAL_PATCH_RECEIPT_BINDING")
    expected=set(R.select_keys(classes,month))
    records={}
    for row in doc["records"]:
        key=(row["day"],row["symbol"])
        P.require(key in expected and key not in records and row["prior_class"]==classes[key],
                  "RESIDUAL_PATCH_RECEIPT_KEY")
        records[key]=row["status"]
        if row["status"] in (STRICT,QUOTE):
            P.require(row.get("grid")=="EXACT_241" and row.get("raw_rows")==241,
                      "RESIDUAL_PATCH_RECEIPT_GRID")
    P.require(set(records)==expected and dict(Counter(records.values()))==counts
        and doc["private_candidates"]==counts[STRICT]+counts[QUOTE],
        "RESIDUAL_PATCH_RECEIPT_SCOPE")
    return {k for k,v in records.items() if v==STRICT},{k for k,v in records.items() if v==QUOTE}

def verify_rows(U,E,M,key,rows,ref,strict):
    P.require(len(rows)==241 and M.grid_type(rows)=="NATIVE_241"
        and {M.key(r) for r in rows}=={key},"RESIDUAL_PATCH_GRID")
    if strict:
        U.verify_materialized_ohlc(rows,ref)
        return
    try:U.verify_materialized_ohlc(rows,ref)
    except ValueError as exc:
        P.require(str(exc)==R.EXTREMA,"RESIDUAL_PATCH_NOT_EXTREMA")
    else:raise ValueError("RESIDUAL_PATCH_QUOTE_NOW_STRICT")
    detail=E.exception_detail(rows,ref,R.EXTREMA)
    P.require(detail["classification"]==R.QUOTE and not detail["traded_field_differences"],
              "RESIDUAL_PATCH_TRADED_DAY_CONFLICT")

def envelope(rows,ref):
    """Count physical outside-envelope bars, including derived traded buckets."""
    bad=[r for r in rows if r["high"]>ref["high"]+.005 or r["low"]<ref["low"]-.005]
    return dict(outside_bars=len(bad),outside_positive_turnover_bars=sum(r["volume"]>0 for r in bad))

def aggregate(D,M,key,rows,rules,ref):
    result={"1min":rows}
    for p in D.PERIODS:
        rule=rules[p]
        bars=D.aggregate_stock_day(rows,p,one_minute_offset_ms=0,
            period_label_shift_ms=rule["timestamp_shift_from_1min_last_ms"],
            volume_factor=rule["volume_factor"],amount_factor=rule["amount_factor"])
        P.require(len(bars)==T.PERIOD_COUNTS[p] and {M.key(r) for r in bars}=={key}
            and len({r["ts"] for r in bars})==len(bars),"RESIDUAL_PATCH_AGGREGATION")
        for name,value in (("open",rows[0]["open"]),("high",max(r["high"] for r in rows)),
                ("low",min(r["low"] for r in rows)),("close",rows[-1]["close"])):
            actual={"open":bars[0]["open"],"high":max(r["high"] for r in bars),
                    "low":min(r["low"] for r in bars),"close":bars[-1]["close"]}[name]
            P.require(math.isclose(actual,value,rel_tol=0,abs_tol=1e-10),
                      "RESIDUAL_PATCH_DERIVED_PRICE_CHANGED:"+p+":"+name)
        result[p]=bars
    return result

def run(root,module,month):
    P.require(month in MONTHS,"RESIDUAL_PATCH_MONTH")
    if daily_priority_window():
        print("RESIDUAL_PATCH_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import pyarrow as pa
    import pyarrow.parquet as pq
    import local_layout as L
    import update_market as U
    import market_month_storage as S
    import market_derived_cycles as D
    import backtest_targeted_market_contract as M
    import backtest_targeted_day_repair as H
    import migrate_paid241_nov as N
    import reconcile_paid241_nov_day_exceptions as E
    P.require(Path(U.__file__).resolve()==module/"update_market.py"
        and L.hash_file(Path(U.__file__))==GATE_SHA,"RESIDUAL_PATCH_PRODUCTION_GATE")
    work=module/"work"/"backtest_targeted_repair";workspace=work.parent/"market_update"
    P.require(work.is_dir() and not any(p.is_symlink() for p in (work,*work.parents))
        and U.LIVE.WORK.resolve()==work.parent,"RESIDUAL_PATCH_WORK_SCOPE")
    base=L.storage_root(root)
    with U.LIVE.exclusive_writer():
        if daily_priority_window():
            print("RESIDUAL_PATCH_DEFERRED=DAILY_UPDATE_PRIORITY_WINDOW",flush=True);return 75
        P.require(not list(workspace.glob("intent-*.json")),"RESIDUAL_PATCH_WRITER_INTENT")
        report_path=work/"minute-exact-review.json";report_sha=L.hash_file(report_path)
        _,_,jobs,report=P.plan(work);classes=C.classify_keys(work,jobs,report)
        P.require(report_sha==R.REPORT_SHA,"RESIDUAL_PATCH_REPORT_PIN")
        refs,day_sha=M.day_rows(base,month)
        formal={p:M.month_path(base,p,month) for p in T.PERIOD_COUNTS}
        hashes={p:L.hash_file(path) for p,path in formal.items()}
        P.require(day_sha==report["day_sha256"][month]
            and hashes["1min"]==report["minute_sha256"][month],"RESIDUAL_PATCH_SOURCE_STALE")
        state=S.state_for(root,workspace=workspace);derived=D._ledger(root,workspace)
        P.require(state["periods"]["1min"][month]["sha256"]==hashes["1min"],
            "RESIDUAL_PATCH_MINUTE_LEDGER")
        for p in D.PERIODS:
            e=derived["months"][p][month]
            P.require(e["sha256"]==hashes[p] and e["source_month_sha256"]==hashes["1min"],
                "RESIDUAL_PATCH_DERIVED_LEDGER:"+p)
        P.require((workspace/"four_cycle_paid_rules.json").is_file(),"RESIDUAL_PATCH_SEALED_RULES_REQUIRED")
        rules=N.read_rules(root,workspace,state)["periods"]
        calibration_path=U.P.BASE/"calibration"/"latest.json"
        calibration=S._json(calibration_path)
        calibration_sha=U.P.sha_bytes(U.P.canonical(calibration))
        P.require(calibration.get("calibration_passed") is True and
                  calibration_sha==state["qmt_calibration_sha256"],"RESIDUAL_PATCH_CALIBRATION")
        receipt_folder,receipt_sha,candidate_sha,_=PINS[month]
        path=work/receipt_folder/"receipt.json"
        candidate=path.parent/"1min-review.parquet"
        P.require(not path.parent.is_symlink() and C.digest(path)==receipt_sha
            and C.digest(candidate)==candidate_sha,"RESIDUAL_PATCH_EXACT_OWNER_PIN")
        strict,quote=receipt_keys(P.load(path),month,day_sha,hashes["1min"],classes,calibration_sha)
        groups=defaultdict(list)
        with pq.ParquetFile(candidate) as pf:
            P.require(pf.schema_arrow==S.SCHEMA and pf.metadata.num_rows==241*(len(strict)+len(quote)),
                      "RESIDUAL_PATCH_CANDIDATE_SCHEMA_COUNT")
            for batch in pf.iter_batches(batch_size=65536):
                for row in batch.to_pylist():groups[M.key(row)].append(row)
        P.require(set(groups)==strict|quote,"RESIDUAL_PATCH_CANDIDATE_KEYS")
        P.require(not any(any(M.minute_groups(path,strict).values()) for path in formal.values()),
                  "RESIDUAL_PATCH_FORMAL_COLLISION")
        patches={p:[] for p in T.PERIOD_COUNTS}
        quote_effect={p:Counter() for p in T.PERIOD_COUNTS}
        for key,rows in sorted(groups.items()):
            rows.sort(key=lambda r:r["ts"])
            ref=refs.get(key,{}) or {}
            P.require(H.valid(ref),"RESIDUAL_PATCH_POSITIVE_DAY")
            verify_rows(U,E,M,key,rows,ref,key in strict)
            derived_rows=aggregate(D,M,key,rows,rules,ref)
            for p,bars in derived_rows.items():
                effect=envelope(bars,ref)
                if key in strict:
                    P.require(not effect["outside_bars"],"RESIDUAL_PATCH_STRICT_ENVELOPE:"+p)
                    patches[p].extend(bars)
                else:
                    quote_effect[p].update(effect)
                    quote_effect[p]["affected_stockdays"]+=int(bool(effect["outside_bars"]))
                    quote_effect[p]["positive_turnover_affected_stockdays"]+=int(bool(effect["outside_positive_turnover_bars"]))
        P.require(C.digest(path)==receipt_sha and C.digest(candidate)==candidate_sha
            and L.hash_file(report_path)==report_sha
            and L.hash_file(M.month_path(base,"day",month))==day_sha
            and L.hash_file(Path(U.__file__))==GATE_SHA
            and U.P.sha_bytes(U.P.canonical(S._json(calibration_path)))==calibration_sha
            and all(L.hash_file(path)==hashes[p] for p,path in formal.items()),
            "RESIDUAL_PATCH_INPUT_CHANGED")
        out=work/("residual-strict-five-period-"+datetime.now(L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
        folder=out/month;folder.mkdir(parents=True)
        files={}
        for p,rows in patches.items():
            P.require(len(rows)==len(strict)*T.PERIOD_COUNTS[p],"RESIDUAL_PATCH_ROW_COUNT")
            target=folder/(p+".parquet")
            pq.write_table(pa.Table.from_pylist(rows,schema=S.SCHEMA),target,compression="zstd")
            files[p]=dict(path=str(target),rows=len(rows),sha256=L.hash_file(target))
        doc=dict(format=FORMAT,month=month,stockdays=len(strict),keys=[list(k) for k in sorted(strict)],
            quote_review_stockdays=len(quote),quote_envelope_impact={p:dict(v) for p,v in quote_effect.items()},
            formal_sha256=hashes,day_sha256=day_sha,patches=files,
            source_receipt_sha256=receipt_sha,source_candidate_sha256=candidate_sha,
            minute_report_sha256=report_sha,production_gate_sha256=GATE_SHA,
            append_authorized=False,formal_market_files_written=False,qmt_download_calls=0)
        S._save(out/"receipt.json",doc)
        print("RESIDUAL_STRICT_PATCH_RESULT="+json.dumps(dict(month=month,stockdays=len(strict),
            quote_review_stockdays=len(quote),quote_envelope_impact=doc["quote_envelope_impact"],
            patch_dir=str(out),patch_receipt_sha256=L.hash_file(out/"receipt.json"),
            rows={p:v["rows"] for p,v in files.items()},append_authorized=False,
            formal_market_files_written=False,qmt_download_calls=0),sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,type=Path)
    p.add_argument("--module",required=True,type=Path)
    p.add_argument("--month",required=True,choices=MONTHS)
    a=p.parse_args()
    return run(a.root,a.module,a.month)

if __name__=="__main__":sys.exit(main())
