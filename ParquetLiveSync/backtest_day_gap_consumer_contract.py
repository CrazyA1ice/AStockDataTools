#!/usr/bin/env python3
"""Export a bounded, research-only gap evidence sidecar for backtest consumers.

A gap never authorizes an order, synthetic bar, or a point-in-time universe.
Only dated, exact keys are classified; a missing lookup is UNKNOWN, not tradable.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P
import backtest_day_evidence_closeout as C
import backtest_day_residual_review as R
import backtest_baostock_day_pilot as B
import backtest_day_status_evidence as D

BASE_TIERS={
    "NOTICE_NONTRADING":"NOTICE_NONTRADING",
    "STRICT_PROVIDER_NONTRADING":"STRICT_PROVIDER_NONTRADING",
    "SZ_TERMINATION_CORROBORATION":"SZ_TERMINATION_CORROBORATION",
    "SH_DELIST_FIELD_CORROBORATION_NOT_CERTIFIED":"SH_DELIST_FIELD_CORROBORATION_NOT_CERTIFIED",
}
RESIDUAL_TIERS={
    "STATUS0_BLANK_TURNOVER_FLAT_CALIBRATED":"SUSPENSION_HINT_CALIBRATED_MISSING_TURNOVER",
    "STRICT_SHAPE_UNCALIBRATED":"SUSPENSION_HINT_UNCALIBRATED_ZERO_TURNOVER",
    "STATUS0_BLANK_TURNOVER_FLAT_UNCALIBRATED":"SUSPENSION_HINT_UNCALIBRATED_MISSING_TURNOVER",
    "PROVIDER_CONTROL_CONFLICT":"QUARANTINE_PROVIDER_CONTROL_CONFLICT",
    "STATUS0_NONZERO_TURNOVER":"QUARANTINE_STATUS_TURNOVER_CONFLICT",
    "DATE_ABSENT_UNKNOWN":"UNKNOWN_PROVIDER_DATE_ABSENT",
}

def build(closeout,residual):
    base=C.index(closeout["records"]);extra=C.index(residual["records"])
    wanted={k for k,r in base.items() if r["evidence_tier"]=="RESIDUAL_REVIEW"}
    P.require(set(extra)==wanted and len(extra)==residual["residual_keys"],"CONSUMER_RESIDUAL_SCOPE")
    P.require(len(base)==closeout["gap_keys"] and
              dict(Counter(r["evidence_tier"] for r in base.values()))==closeout["counts"],
              "CONSUMER_CLOSEOUT_COUNTS")
    P.require(dict(Counter(r["diagnostic"] for r in extra.values()))==residual["counts"],
              "CONSUMER_RESIDUAL_COUNTS")
    P.require(closeout["historical_pit_master_certified"] is False
              and residual["historical_pit_master_certified"] is False
              and residual["strict_gate_changed"] is False
              and closeout["formal_market_files_written"] is False
              and residual["formal_market_files_written"] is False,
              "CONSUMER_SOURCE_POLICY")
    counts=Counter();years=defaultdict(Counter);records=[]
    for k,r in sorted(base.items()):
        y,s,d=k
        P.require(date.fromisoformat(d).year==y and r["allow_synthetic_bar"] is False
                  and r["authorize_trade_from_gap"] is False,"CONSUMER_KEY_POLICY")
        item=extra.get(k)
        if item is not None:
            P.require(item["prior_status"]==r["status"] and
                      item["allow_synthetic_bar"] is False and
                      item["authorize_trade_from_gap"] is False,"CONSUMER_RESIDUAL_POLICY")
            tier=RESIDUAL_TIERS.get(item["diagnostic"],"UNKNOWN_RESIDUAL_REVIEW")
        else:
            tier=BASE_TIERS.get(r["evidence_tier"])
            P.require(tier is not None,"CONSUMER_UNKNOWN_BASE_TIER")
        row={"year":y,"symbol":s,"day":d,"evidence_tier":tier,
             "original_status":r["status"],"residual_diagnostic":item["diagnostic"] if item else None,
             "allow_synthetic_bar":False,"authorize_trade_from_gap":False,
             "missing_bar_policy":"BLOCK_EXECUTION_ON_MISSING_BAR",
             "historical_pit_status_certified":False}
        if r.get("notice_sources"):row["notice_sources"]=r["notice_sources"]
        if r.get("exchange_review"):row["exchange_review"]=r["exchange_review"]
        if r.get("provider_receipt_content_sha256"):row["provider_receipt_content_sha256"]=r["provider_receipt_content_sha256"]
        counts[tier]+=1;years[str(y)][tier]+=1;records.append(row)
    return {"format":"backtest_day_gap_consumer_contract_v1","key":["symbol","day"],
            "scope":"PR125_PR127_EXACT_HISTORICAL_DAY_GAPS_ONLY",
            "gap_only_not_universe":True,"research_only":True,"historical_pit_master_certified":False,
            "actual_tradeability_certified":False,"unmapped_key_policy":"UNKNOWN_NOT_TRADE_AUTHORIZATION",
            "missing_bar_policy":"BLOCK_EXECUTION_ON_MISSING_BAR",
            "valuation_mark_policy":"SEPARATE_FROM_EXECUTION_NO_SYNTHETIC_BAR",
            "counts":dict(counts),"counts_by_year":{y:dict(c) for y,c in sorted(years.items())},
            "gap_keys":len(records),"records":records,"formal_market_files_written":False,
            "provider_queries":0,"qmt_download_calls":0}

def run(root,work):
    import backtest_targeted_day_repair as H
    jobs,reports,_,_=P.plan(work)
    cp=work/"day-evidence-closeout.json";rp=work/"day-residual-review.json"
    closeout=P.load(cp);residual=P.load(rp)
    P.require(closeout["format"]=="backtest_day_evidence_closeout_v1"
              and residual["format"]=="backtest_day_residual_review_v1"
              and residual["closeout_sha256"]==H.L.hash_file(cp),"CONSUMER_CLOSEOUT_BINDING")
    source_names={"baostock-stock-basic-snapshot.json","day-status-evidence.json",
                  "exchange-delist-evidence.json","stock-basic-evidence.json"}
    P.require(set(closeout["evidence_input_sha256"])==source_names,"CONSUMER_EVIDENCE_SET")
    for name,digest in closeout["evidence_input_sha256"].items():
        P.require(H.L.hash_file(work/name)==digest,"CONSUMER_EVIDENCE_SHA:"+name)
    base=H.L.storage_root(root);hashes={}
    for y,doc in reports.items():
        expected=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(H.annual(base,"day",int(y)))==expected==closeout["annual_day_sha256"][y],
                  "CONSUMER_ANNUAL_SHA:"+y)
        hashes[y]=expected
    frozen={(int(y),r["symbol"],r["day"]) for y,doc in reports.items() for r in doc["records"]}
    P.require(set(C.index(closeout["records"]))==frozen,"CONSUMER_FROZEN_SCOPE")
    day=P.load(work/"day-status-evidence.json");exchange=P.load(work/"exchange-delist-evidence.json")
    recomputed=C.combine(day,exchange)
    for field in ("records","counts","counts_by_year","residual_by_prior_status","residual_jobs"):
        P.require(recomputed[field]==closeout[field],"CONSUMER_CLOSEOUT_REPLAY:"+field)
    receipt_map=B.existing_receipts(work,jobs,reports)
    prior=C.index(closeout["records"]);grouped=defaultdict(list)
    for r in residual["records"]:
        y,s,d=C.key(r);grouped[(str(y),s)].append(r)
    probe_hashes={}
    for (y,s),rows in sorted(grouped.items()):
        calendar={date.fromisoformat(d) for d in reports[y]["calendar"]}
        doc=receipt_map.get((y,s));provider_known=doc is not None
        if doc is not None:
            digest=D.receipt_digest(doc)
            P.require(all(prior[C.key(r)].get("provider_receipt_content_sha256")==digest for r in rows),
                      "CONSUMER_RECEIPT_BINDING")
        else:
            p=work/"day-residual-provider-probes"/(y+"-"+s+".json")
            if p.is_file():
                doc=P.load(p)
                P.require(doc["format"]=="backtest_residual_provider_probe_v1"
                          and doc["year"]==y and doc["symbol"]==s
                          and doc["formal_day_sha256"]==hashes[y]
                          and doc["target_dates"]==sorted(r["day"] for r in rows),
                          "CONSUMER_PROBE_BINDING")
                probe_hashes[y+"-"+s]=H.L.hash_file(p);provider_known=True
        raw=B.parse_rows(doc["provider_rows"],s,calendar) if doc is not None else {}
        for r in rows:
            k=C.key(r);value=raw.get(date.fromisoformat(r["day"]));old=prior[k]
            expected=("DATE_ABSENT_UNKNOWN" if provider_known and value is None else
                      R.classify_residual(old,value,H.valid))
            P.require(r["raw_provider"]==value and r["diagnostic"]==expected
                      and r["calibrated"]==old.get("provider_calibrated",False),
                      "CONSUMER_RESIDUAL_REPLAY:"+str(k))
    result=build(closeout,residual)
    result.update(annual_day_sha256=hashes,closeout_sha256=H.L.hash_file(cp),
                  residual_sha256=H.L.hash_file(rp),probe_sha256=probe_hashes,
                  input_evidence_sha256=closeout["evidence_input_sha256"])
    for y,digest in hashes.items():
        P.require(H.L.hash_file(H.annual(base,"day",int(y)))==digest,"CONSUMER_ANNUAL_CHANGED")
    p=work/"backtest-day-gap-consumer-contract.json";H.S._save(p,result)
    summary={k:v for k,v in result.items() if k not in ("records","annual_day_sha256")}
    summary["contract_path"]=str(p);summary["contract_sha256"]=H.L.hash_file(p)
    print("DAY_GAP_CONSUMER_CONTRACT="+json.dumps(summary,sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"CONSUMER_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work)
if __name__=="__main__":main()
