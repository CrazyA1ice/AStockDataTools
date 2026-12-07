#!/usr/bin/env python3
"""Three issuer lifecycle evidence pilot against the pinned 2025 gap report.

No provider calls, no market writes, no gap rediscovery. The manifest covers
only these three exchange securities in 2025; not a complete PIT master.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path
import backtest_exact_gap_source_pilot as P

# Exchange decisions and issuer notices (some reproduced by designated media).
# Half-open suspension intervals; delisting starts on the actual removal date.
# Never use the decision date as the final trading date.
EVIDENCE={
    "SH600898":{
        "name":"国美通讯设备股份有限公司",
        "suspended_from":"2025-01-13","resume":None,"delisted_from":"2025-02-10",
        "decision":"2025-01-24",
        "sources":[
            "https://www.sse.com.cn/disclosure/announcement/listing/stock/c/c_20250124_10770702.shtml",
            "https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=10704193&stockid=600898",
            "https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=10732087&stockid=600898"]},
    "SH603963":{
        "name":"大理药业股份有限公司",
        "suspended_from":"2025-02-10","resume":None,"delisted_from":"2025-03-21",
        "decision":"2025-03-14",
        "sources":[
            "https://www.sse.com.cn/disclosure/announcement/listing/stock/c/c_20250314_10775841.shtml",
            "https://finance.sina.com.cn/roll/2025-02-08/doc-ineisxxp9505979.shtml",
            "https://paper.cnstock.com/html/2025-03/15/content_2036553.htm"]},
    "SZ000584":{
        "name":"江苏哈工智能机器人股份有限公司",
        "suspended_from":"2025-04-28","resume":"2025-06-20","delisted_from":"2025-07-11",
        "decision":"2025-06-12","last_trade":"2025-07-10",
        "sources":[
            "https://q.stock.sohu.com/cn/000584/bw_48.shtml",
            "https://paper.cnstock.com/html/2025-06/19/content_2082418.htm",
            "https://www.szse.cn/certificate/maind/maindynamice/t20250612_613999.html",
            "https://paper.cnstock.com/html/2025-06/13/content_2080661.htm",
            "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?CompanyCode=10000921&gather=1&id=11232741"]},
}

def evidence_class(symbol,day):
    if symbol not in EVIDENCE or day.year!=2025:
        return None
    e=EVIDENCE[symbol]
    delisted=date.fromisoformat(e["delisted_from"])
    suspended=date.fromisoformat(e["suspended_from"])
    end=date.fromisoformat(e["resume"]) if e["resume"] else delisted
    if day>=delisted:
        return "DELISTED_EXCHANGE_NOTICE"
    if suspended<=day<end:
        return "SUSPENDED_EXCHANGE_ISSUER_NOTICE"
    return None

def classify_report(doc):
    P.require(doc.get("format")=="backtest_pr125_pr127_targeted_day_v1" and doc.get("year")==2025,"REPORT_IDENTITY")
    P.require(doc.get("calendar_qmt_verified") is True,"CALENDAR_NOT_VERIFIED")
    calendar={date.fromisoformat(x) for x in doc["calendar"]}
    P.require(len(calendar)==len(doc["calendar"]) and all(d.year==2025 for d in calendar),"CALENDAR_INVALID")
    symbols=set(doc["sample_symbols"])
    records={}
    for r in doc["records"]:
        k=(r["symbol"],date.fromisoformat(r["day"]))
        P.require(k not in records and k[0] in symbols and k[1] in calendar,"INVALID_GAP_KEY")
        records[k]=r
    results=[]
    for s in sorted(EVIDENCE.keys() & symbols):
        gaps={d:r for (sym,d),r in records.items() if sym==s}
        # A non-gap or already repaired key within a non-trading interval
        # contradicts the evidence/symbol mapping. Do not classify that
        # security until its actual observations have been reconciled.
        conflicts=sorted(str(d) for d in calendar if evidence_class(s,d)
                         and (d not in gaps or gaps[d]["classification"]=="REPAIRED_REAL_TRADED_DAY"))
        details=[]
        for d,r in sorted(gaps.items()):
            before=r["classification"]
            status=evidence_class(s,d) if not conflicts and before=="UNKNOWN_NO_TRADED_SOURCE" else None
            details.append({"symbol":s,"day":str(d),"original_classification":before,
                            "classification":status or before})
        counts=Counter(r["classification"] for r in details)
        results.append({"symbol":s,"source_evidence":EVIDENCE[s],
                        "gap_count":len(gaps),"observed_nontrading_conflicts":conflicts,
                        "classes":dict(counts),"records":details})
    return results

def run(root,work):
    import backtest_targeted_day_repair as H
    _,reports,_,_=P.plan(work)
    doc=reports["2025"]
    source=H.annual(H.L.storage_root(root),"day",2025)
    digest=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
    P.require(H.L.hash_file(source)==digest,"STALE_2025_REPORT")
    results=classify_report(doc)
    classes=Counter()
    for r in results:
        classes.update(r["classes"])
    P.require(H.L.hash_file(source)==digest,"FORMAL_DAY_CHANGED")
    out=work/("lifecycle-evidence-pilot-"+datetime.now(H.L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir()
    summary={"format":"backtest_lifecycle_evidence_pilot_v1",
             "year":2025,"formal_day_sha256":digest,"classes":dict(classes),
             "sample_gap_keys":sum(r["gap_count"] for r in results),
             "securities":len(results),
             "classified_nontrading":classes["DELISTED_EXCHANGE_NOTICE"]+classes["SUSPENDED_EXCHANGE_ISSUER_NOTICE"],
             "conflicting_securities":sum(bool(r["observed_nontrading_conflicts"]) for r in results),
             "historical_pit_master_certified":False,
             "formal_market_files_written":False,"provider_calls":0,"run_dir":str(out)}
    H.S._save(out/"receipt.json",{"summary":summary,"results":results})
    for r in results:
        print("LIFECYCLE_EVIDENCE_STOCK="+json.dumps({k:v for k,v in r.items() if k!="records"},ensure_ascii=True,sort_keys=True),flush=True)
    print("LIFECYCLE_EVIDENCE_RESULT="+json.dumps(summary,sort_keys=True),flush=True)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work" and not a.work.is_symlink(),"WORK_SCOPE")
    run(a.root,a.work)

if __name__=="__main__":
    main()
