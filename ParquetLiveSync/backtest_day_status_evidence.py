#!/usr/bin/env python3
"""Build a gap-only, read-only day status contract from sealed reports and receipts.

Recheck provider raw records against formal traded anchors. Notice evidence,
strict provider evidence and unresolved provider fields have different tiers.
Do not create bars, infer suspension from absence, or certify a PIT universe.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_lifecycle_evidence_pilot as E
import backtest_baostock_day_pilot as B

STRICT="PROVIDER_SUSPENSION_EVIDENCE"
MISSING="PROVIDER_STATUS0_TURNOVER_UNVERIFIED"

def classify(original,notice,provider,pattern):
    if original=="REPAIRED_REAL_TRADED_DAY":return original
    if notice:
        if provider in ("POSITIVE_TRADED_ROW_CALIBRATED","POSITIVE_TRADED_ROW_UNCALIBRATED"):
            return "NOTICE_PROVIDER_TRADED_CONFLICT"
        return notice
    if provider==STRICT:return STRICT
    if pattern=="STATUS0_TURNOVER_MISSING":
        return MISSING
    if provider=="POSITIVE_TRADED_ROW_CALIBRATED":
        return "TRADED_CANDIDATE_PENDING_ROLLUP"
    if provider is not None:return provider
    return "UNREVIEWED_UNKNOWN"

def receipt_digest(doc):
    return hashlib.sha256(json.dumps(doc,sort_keys=True,ensure_ascii=True,
                                    separators=(",",":")).encode("utf-8")).hexdigest()

def reconcile_job(doc,calendar,gaps,original,H):
    """Recompute calibration and provider classes; don't trust saved counts."""
    s=doc["summary"];raw=B.parse_rows(doc["provider_rows"],s["symbol"],calendar)
    traded={d:r for d,r in raw.items() if r["tradestatus"]=="1"
            and not r.get("numeric_invalid") and H.valid(r)}
    gate=H.calibrate(original,traded)
    P.require(gate==s["calibration"],"EVIDENCE_CALIBRATION_DRIFT")
    P.require(not gaps.intersection(original),"EVIDENCE_GAP_PRESENT")
    strict_conflicts=sorted(str(d) for d in original if H.valid(original[d]) and B.suspended(raw.get(d)))
    P.require(strict_conflicts==s["formal_suspension_conflicts"],"EVIDENCE_CONTROL_DRIFT")
    records=B.evaluate(gaps,raw,gate,H.valid)
    if strict_conflicts:
        for r in records:
            if r["classification"]==STRICT:r["classification"]="SUSPENSION_STATUS_CONFLICTING_CONTROL"
    P.require(records==doc["records"],"EVIDENCE_SAVED_CLASS_DRIFT")
    # Any explicit suspended status against a positive formal trade is a
    # conflict, including status=0 records with blank turnover.
    status_conflicts=sorted(str(d) for d,r in original.items()
                            if H.valid(r) and raw.get(d,{}).get("tradestatus")=="0")
    digest=receipt_digest(doc)
    result={}
    for r in records:
        d=date.fromisoformat(r["day"])
        value=raw.get(d)
        provider=r["classification"]
        if status_conflicts and provider==STRICT:
            provider="SUSPENSION_STATUS_CONFLICTING_CONTROL"
        result[d]={"provider_class":provider,
                   "provider_pattern":B.diagnostic(value),
                   "provider_trade_status":value.get("tradestatus") if value else None,
                   "provider_is_st_raw":value.get("isST") if value else None,
                   "provider_calibrated":gate is not None,
                   "provider_control_conflict":bool(status_conflicts),
                   "provider_receipt_content_sha256":digest}
    return result

def build(reports,providers):
    records=[];years={};counts=Counter()
    for year,doc in sorted(reports.items()):
        P.require(str(doc["year"])==year and doc.get("calendar_qmt_verified") is True
                  and doc["format"]=="backtest_pr125_pr127_targeted_day_v1","STATUS_REPORT_SCOPE")
        notice={}
        if year=="2025":
            for s in E.classify_report(doc):
                for r in s["records"]:
                    if r["classification"] in E.NONTRADING_CLASSES:
                        notice[(r["symbol"],r["day"])]=r["classification"]
        yc=Counter();seen=set()
        for r in doc["records"]:
            k=(r["symbol"],r["day"])
            P.require(k not in seen,"STATUS_DUPLICATE_GAP")
            seen.add(k)
            evidence=providers.get((year,k[0]),{}).get(date.fromisoformat(k[1]),{})
            status=classify(r["classification"],notice.get(k),
                            evidence.get("provider_class"),evidence.get("provider_pattern"))
            row={"year":int(year),"symbol":k[0],"day":k[1],
                 "original_classification":r["classification"],"status":status,
                 "notice_class":notice.get(k),**evidence}
            if k in notice:row["notice_sources"]=E.EVIDENCE[k[0]]["sources"]
            records.append(row);yc[status]+=1
        years[year]=dict(yc);counts.update(yc)
        P.require(sum(yc.values())==len(doc["records"]),"STATUS_KEY_CONSERVATION")
    supported=sum(counts[c] for c in E.NONTRADING_CLASSES)+counts[STRICT]
    return {"counts":dict(counts),"counts_by_year":years,"records":records,
            "gap_keys":len(records),"nontrading_evidence_keys":supported,
            "not_supported_nontrading_keys":len(records)-supported,
            "exchange_notice_keys":sum(counts[c] for c in E.NONTRADING_CLASSES),
            "strict_provider_keys":counts[STRICT],"historical_pit_master_certified":False,
            "gap_only_not_universe":True,"formal_market_files_written":False,
            "provider_queries":0,"qmt_download_calls":0}

def run(root,work):
    import backtest_targeted_day_repair as H
    jobs,reports,_,_=P.plan(work)
    receipts=B.existing_receipts(work,jobs,reports)
    base=H.L.storage_root(root)
    providers={};hashes={}
    for year,doc in sorted(reports.items()):
        path=H.annual(base,"day",int(year))
        digest=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(path)==digest,"STATUS_STALE_DAY:"+year)
        hashes[year]=digest
        symbols={s for y,s in receipts if y==year}
        if symbols:
            print("DAY_STATUS_YEAR="+json.dumps({"year":year,"reviewed_symbols":len(symbols)}),flush=True)
            controls={s:{} for s in symbols}
            for r in H.selected_rows(path,symbols):
                s=H.L.normal_symbol(r["symbol"]);d=H.L.market_ts_day(r["ts"])
                P.require(d not in controls[s] and H.valid(r,False),"STATUS_INVALID_CONTROL")
                controls[s][d]=r
            calendar={date.fromisoformat(x) for x in doc["calendar"]}
            for s in sorted(symbols):
                k=(year,s)
                providers[k]=reconcile_job(receipts[k],calendar,jobs[k],controls[s],H)
        P.require(H.L.hash_file(path)==digest,"STATUS_DAY_CHANGED:"+year)
    result=build(reports,providers)
    result.update(format="backtest_day_status_evidence_v1",annual_day_sha256=hashes,
                  reviewed_provider_jobs=len(receipts))
    path=work/"day-status-evidence.json"
    H.S._save(path,result)
    summary={k:v for k,v in result.items() if k not in ("records","annual_day_sha256")}
    summary["evidence_path"]=str(path)
    summary["evidence_sha256"]=H.L.hash_file(path)
    print("DAY_STATUS_EVIDENCE="+json.dumps(summary,sort_keys=True),flush=True)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)
if __name__=="__main__":main()
