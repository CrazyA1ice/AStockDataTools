#!/usr/bin/env python3
"""Nominal ordinary-session limit prices, not exchange-certified daily limits.
Use pinned existing ST evidence; never infer IPO/relisting/delisting exceptions.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path
import re
import pyarrow as pa
import pyarrow.parquet as pq
import backtest_exact_gap_source_pilot as P
import backtest_historical_st_evidence as ST
import local_layout as L

TICK=Decimal("0.01")
RULE_START=date(2011,1,1)
RULE_END=date(2026,12,31)
CHINEXT=date(2020,8,24)
STAR=date(2019,7,22)
MAIN_ST_CHANGE=date(2026,7,6)
SCHEMA=pa.schema(list(ST.SCHEMA)+[
    ("ordinary_rate",pa.float64()),("ordinary_limit_up",pa.float64()),
    ("ordinary_limit_down",pa.float64()),("rule_id",pa.string()),
    ("status",pa.string()),("special_session_status",pa.string()),
    ("actual_limit_certified",pa.bool_()),("authorize_execution",pa.bool_())])
SOURCES=[
 "https://www.sse.com.cn/lawandrules/sselawsrules/repeal/rules/c/c_20230418_5720136.shtml",
 "https://investor.szse.cn/column/qa/t20230306_599093.html",
 "https://investor.szse.cn/knowledge/stock/deal/t20180801_553961.html",
 "https://www.szse.cn/aboutus/trends/conference/t20200821_580925.html",
 "https://www.szse.cn/disclosure/notice/general/t20200710_579459.html",
 "https://edu.sse.com.cn/tib/ysptj/c/4869120.shtml",
 "https://star.sse.com.cn/aboutus/mediacenter/hotandd/c/c_20260424_10816474.shtml",
 "https://www.szse.cn/lawrules/service/member/t20260630_621404.html",
]

def ordinary_rule(s,d,is_st):
    if type(d) is not date or not RULE_START<=d<=RULE_END or type(is_st) is not bool:
        return None
    if re.fullmatch(r"SH688[0-9]{3}",s):
        return (20,"STAR_20") if d>=STAR else None
    if re.fullmatch(r"SZ30[01][0-9]{3}",s):
        if d>=CHINEXT:return 20,"CHINEXT_20"
        # Pre-reform ST on ChiNext not assumed from the current rule.
        return None if is_st or s.startswith("SZ301") else (10,"CHINEXT_PRE_REFORM_10")
    if re.fullmatch(r"(SH60[0135]|SZ00[0123])[0-9]{3}",s):
        if is_st and d<MAIN_ST_CHANGE:return 5,"MAIN_ST_5_PRE_20260706"
        return 10,"MAIN_10"
    return None

def nominal_prices(pre,rate):
    if type(pre) not in (int,float) or not (0<pre<1e7):return None
    v=Decimal(str(pre))
    if v<TICK*2 or v!=v.quantize(TICK):return None
    r=Decimal(rate)/100
    up=max((v*(1+r)).quantize(TICK,rounding=ROUND_HALF_UP),v+TICK)
    down=max(TICK,min((v*(1-r)).quantize(TICK,rounding=ROUND_HALF_UP),v-TICK))
    return float(up),float(down)

def derive(row):
    rule=ordinary_rule(row["symbol"],row["d"],row["is_st"])
    result={**row,"ordinary_rate":None,"ordinary_limit_up":None,"ordinary_limit_down":None,
            "rule_id":None,"status":"RULE_UNKNOWN","special_session_status":"NOT_VERIFIED",
            "actual_limit_certified":False,"authorize_execution":False}
    if rule is None:return result
    rate,rule_id=rule;result.update(ordinary_rate=rate/100,rule_id=rule_id)
    prices=nominal_prices(row["provider_preclose"],rate)
    if prices is None:return {**result,"status":"REFERENCE_PRICE_UNKNOWN_OR_OFF_TICK"}
    return {**result,"status":"ORDINARY_SESSION_HYPOTHESIS_ONLY",
            "ordinary_limit_up":prices[0],"ordinary_limit_down":prices[1]}

def run(root,work,pin):
    mpath=work/"historical-st-evidence.json";src=work/"historical-st-evidence.parquet"
    P.require(all(p.is_file() and not p.is_symlink() for p in (mpath,src)) and L.hash_file(mpath)==pin,"LIMIT_ST_PIN")
    m=P.load(mpath)
    P.require(m["format"]=="backtest_historical_st_evidence_v1" and
              m["scope"]=="PR125_PR127_RECEIPT_OBSERVED_DATES_ONLY" and
              m["historical_pit_certified"] is False and m["limit_prices_certified"] is False and
              L.hash_file(src)==m["parquet_sha256"],"LIMIT_ST_SOURCE")
    base=L.storage_root(root)
    # Historical annual hashes were already checked by the source extraction.
    # Carry the exact bindings; no annual OHLC re-scan in this derivation.
    with pq.ParquetFile(src) as pf:
        P.require(pf.schema_arrow==ST.SCHEMA and 0<pf.metadata.num_rows==m["rows"]<=1000000
                  and sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.metadata.num_row_groups))<=256*1024*1024,
                  "LIMIT_SOURCE_SCHEMA")
        raw=pf.read().to_pylist()
    P.require(len({(r["symbol"],r["d"]) for r in raw})==len(raw),"LIMIT_SOURCE_DUPLICATE")
    for row in raw:
        P.require(row["formal_day_sha256"]==m["annual_day_sha256"][str(row["d"].year)]
                  and re.fullmatch(r"[0-9a-f]{64}",row["receipt_sha256"]),"LIMIT_SOURCE_BINDING")
    rows=[derive(r) for r in raw];counts=Counter(r["status"] for r in rows)
    rules=Counter(r["rule_id"] or "UNKNOWN" for r in rows)
    P.require(L.hash_file(src)==m["parquet_sha256"] and L.hash_file(mpath)==pin,"LIMIT_SOURCE_CHANGED")
    out=work/"historical-limit-candidates.parquet";tmp=out.with_suffix(".parquet.part")
    P.require(not out.is_symlink() and not tmp.exists(),"LIMIT_OUTPUT_SCOPE")
    table=pa.Table.from_pylist(rows,schema=SCHEMA);pq.write_table(table,tmp,compression="zstd")
    with pq.ParquetFile(tmp) as pf:P.require(pf.read().equals(table),"LIMIT_ROUNDTRIP")
    tmp.replace(out)
    report={"format":"backtest_historical_limit_candidates_v1","source_st_manifest_sha256":pin,
            "source_st_parquet_sha256":m["parquet_sha256"],"parquet_sha256":L.hash_file(out),
            "rows":len(rows),"symbols":m["symbols"],"counts":dict(counts),"rule_counts":dict(rules),
            "rule_sources":SOURCES,"special_session_status":"NOT_VERIFIED",
            "actual_limit_certified":False,"historical_pit_certified":False,"authorize_execution":False,
            "annual_market_files_rescanned":False,"formal_market_files_written":False,
            "provider_queries":0,"qmt_download_calls":0}
    dest=work/"historical-limit-candidates.json"
    import market_month_storage as S
    S._save(dest,report)
    print("HISTORICAL_LIMIT_CANDIDATES="+json.dumps({**report,"manifest_sha256":L.hash_file(dest)},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--work",type=Path,required=True)
    p.add_argument("--st-sha256",required=True);a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink() and re.fullmatch(r"[0-9a-f]{64}",a.st_sha256),"LIMIT_SCOPE")
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,a.st_sha256)
if __name__=="__main__":main()
