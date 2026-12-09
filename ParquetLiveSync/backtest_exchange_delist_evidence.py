#!/usr/bin/env python3
"""Corroborate exact post-delisting hints against official exchange lists.

No individual symbol queries, no new packages, no market writes. The SSE
DELIST_DATE field is conservatively retained as corroboration, not as an
explicit termination-date certification. SZSE uses its termination tab.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
import backtest_exact_gap_source_pilot as P
import backtest_stock_basic_evidence as S
import backtest_lifecycle_evidence_pilot as E

SSE_URL="https://query.sse.com.cn/commonQuery.do"
SZSE_URL="https://www.szse.cn/api/report/ShowReport"
SSE_PARAMS={"sqlId":"COMMON_SSE_CP_GPJCTPZ_GPLB_GP_L","isPagination":"true",
            "STOCK_CODE":"","CSRC_CODE":"","REG_PROVINCE":"","STOCK_TYPE":"1,2,8",
            "COMPANY_STATUS":"3","type":"inParams","pageHelp.cacheSize":"1",
            "pageHelp.beginPage":"1","pageHelp.pageSize":"500","pageHelp.pageNo":"1","pageHelp.endPage":"1"}
SZSE_PARAMS={"SHOWTYPE":"xlsx","CATALOGID":"1793_ssgs","TABKEY":"tab2","random":"0.6935816432433362"}
MATCH="EXCHANGE_TERMINATION_DATE_CORROBORATED"
SH_MATCH="SSE_DELIST_FIELD_CORROBORATED_NOT_CERTIFIED"

def parse_date(value):
    s=str(value).strip()
    if re.fullmatch(r"\d{8}",s):
        s=s[:4]+"-"+s[4:6]+"-"+s[6:8]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T]00:00:00(?:\.0+)?)?",s):return None
    try:return date.fromisoformat(s[:10])
    except ValueError:return None

def parse_list(market,rows):
    by=defaultdict(list)
    for r in rows:
        if market=="SH":
            # Use the A-share security code if the response supplies it.
            code=str(r.get("A_STOCK_CODE") or r.get("COMPANY_CODE") or "").strip()
            ipo=parse_date(r.get("LIST_DATE"));out=parse_date(r.get("DELIST_DATE"))
            name=str(r.get("COMPANY_ABBR",""))
            if not re.fullmatch(r"6\d{5}",code):continue
        else:
            code=str(r.get("证券代码","")).strip()
            if not re.fullmatch(r"\d{1,6}",code):continue
            code=code.zfill(6)
            if not re.fullmatch(r"[03]\d{5}",code):continue
            ipo=parse_date(r.get("上市日期"));out=parse_date(r.get("终止上市日期"))
            name=str(r.get("证券简称",""))
        if ipo is None or out is None or out<ipo:continue
        by[market+code].append({"ipo":str(ipo),"out":str(out),"name":name})
    return dict(by)

def sse_schema(rows):
    """Report actual raw field names and values; never invent alternative semantics."""
    fields=Counter(k for r in rows for k in r)
    reasons=Counter()
    examples=[]
    known={s[2:] for s,doc in E.EVIDENCE.items() if s.startswith("SH") and doc.get("delisted_from")}
    control_rows=[]
    for r in rows:
        code=str(r.get("A_STOCK_CODE") or r.get("COMPANY_CODE") or "").strip()
        ipo=parse_date(r.get("LIST_DATE"));out=parse_date(r.get("DELIST_DATE"))
        if not re.fullmatch(r"6\d{5}",code):reasons["NOT_A_CODE"]+=1
        elif ipo is None:reasons["IPO_DATE_UNPARSED"]+=1
        elif out is None:reasons["DELIST_DATE_UNPARSED"]+=1
        elif out<ipo:reasons["DATE_ORDER"]+=1
        else:reasons["PARSED"]+=1
        subset={k:v for k,v in r.items() if any(t in k.upper() for t in ("CODE","DATE","STATUS","ABBR"))}
        if len(examples)<3:examples.append(subset)
        if any(str(v).strip() in known for k,v in r.items() if "CODE" in k.upper()):
            control_rows.append(subset)
    return {"fields":dict(fields),"parse_reasons":dict(reasons),
            "examples":examples,"known_control_rows":control_rows}

# The SSE company list field can reflect a later administrative event.
# This exact exception is documented, not a general date tolerance.
SSE_DOCUMENTED_CONTROL={
    "symbol":"SH600190",
    "termination_date":"2025-07-25",
    "list_field_date":"2025-07-28",
    "exit_registration_date":"2025-07-28",
    "termination_notice":"https://www.sse.com.cn/disclosure/announcement/listing/stock/c/c_20250718_10785880.shtml",
    "registration_notice":"https://www.nesc.cn/plat_files/upload/png_upload/20250807/202508071754544960221.pdf",
}

def controls(market,listed):
    known={s:doc["delisted_from"] for s,doc in E.EVIDENCE.items()
           if s.startswith(market) and doc.get("delisted_from")}
    results={s:{"expected":d,"actual":sorted({r["out"] for r in listed.get(s,[])})}
             for s,d in sorted(known.items())}
    if market!="SH":
        return bool(results) and all(r["actual"]==[r["expected"]] for r in results.values()),results
    exact=0
    for s,r in results.items():
        if r["actual"]==[r["expected"]]:
            r["control_class"]="EXACT_ANNOUNCEMENT_MATCH"
            exact+=1
        elif (s==SSE_DOCUMENTED_CONTROL["symbol"]
              and r["expected"]==SSE_DOCUMENTED_CONTROL["termination_date"]
              and r["actual"]==[SSE_DOCUMENTED_CONTROL["list_field_date"]]):
            r["control_class"]="DOCUMENTED_NONTERMINATION_FIELD_DATE"
            r["documented_events"]=dict(SSE_DOCUMENTED_CONTROL)
        else:r["control_class"]="UNEXPLAINED_CONTROL_MISMATCH"
    passed=exact>=3 and all(r["control_class"]!="UNEXPLAINED_CONTROL_MISMATCH"
                            for r in results.values())
    return passed,results

def review(metadata_review,metadata,listed,enabled):
    rows=[];counts=Counter();years=defaultdict(Counter);symbols=defaultdict(Counter)
    for r in metadata_review["records"]:
        s=r["symbol"];market=s[:2];old=r["metadata_review"]
        status=old;entry=None
        if old=="POSTDELIST_METADATA_HINT":
            if not enabled.get(market):status="EXCHANGE_SOURCE_UNVERIFIED"
            else:
                matches=listed.get(market,{}).get(s,[])
                limits=S.boundaries(metadata.get(s,[]))
                if market=="SH" and s==SSE_DOCUMENTED_CONTROL["symbol"]:
                    status="SSE_DOCUMENTED_DATE_SEMANTICS_CONFLICT"
                elif not matches:status="EXCHANGE_LIST_NO_MATCH"
                elif len(matches)!=1 or not limits or limits[1] is None:status="EXCHANGE_IDENTITY_AMBIGUOUS"
                else:
                    entry=matches[0];ipo,out=limits
                    if entry["ipo"]!=str(ipo) or entry["out"]!=str(out):
                        status="EXCHANGE_BAOSTOCK_DATE_DISAGREEMENT"
                    elif date.fromisoformat(r["day"])<=out:
                        status="EXCHANGE_DATE_BOUNDARY_UNRESOLVED"
                    else:status=MATCH if market=="SZ" else SH_MATCH
        row={**r,"exchange_review":status}
        if entry:row["exchange_entry"]=entry
        rows.append(row);counts[status]+=1;years[str(r["year"])][status]+=1;symbols[s][status]+=1
    P.require(len(rows)==sum(metadata_review["counts"].values()),"EXCHANGE_GAP_CONSERVATION")
    return {"counts":dict(counts),"counts_by_year":{y:dict(c) for y,c in sorted(years.items())},
            "records":rows,"symbols":{s:dict(c) for s,c in sorted(symbols.items())},
            "formal_market_files_written":False,"historical_pit_master_certified":False,
            "qmt_download_calls":0}

def fetch(market):
    from urllib.parse import urlencode, urlsplit
    from urllib.request import Request, urlopen
    url,params=(SSE_URL,SSE_PARAMS) if market=="SH" else (SZSE_URL,SZSE_PARAMS)
    request=Request(url+"?"+urlencode(params),headers={"User-Agent":"Mozilla/5.0",
          "Referer":"https://www.sse.com.cn/" if market=="SH" else "https://www.szse.cn/",
          "Accept-Encoding":"identity"})
    with urlopen(request,timeout=25) as response:
        P.require(response.status==200 and urlsplit(response.geturl()).scheme=="https"
                  and urlsplit(response.geturl()).hostname==urlsplit(url).hostname,
                  "EXCHANGE_HTTP_IDENTITY")
        limit=10*1024*1024
        payload=response.read(limit+1)
        P.require(0<len(payload)<=limit,"EXCHANGE_RESPONSE_SIZE")
        return payload

def decode_szse_xlsx(payload):
    """Minimal bounded reader for an official tabular XLSX, not general Excel."""
    import posixpath
    from zipfile import ZipFile
    from xml.etree import ElementTree as ET
    from datetime import timedelta
    ns="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    rel="{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    columns=("证券代码","证券简称","上市日期","终止上市日期")
    with ZipFile(BytesIO(payload)) as z:
        infos=z.infolist()
        P.require(len(infos)<=200 and len({i.filename for i in infos})==len(infos)
                  and sum(i.file_size for i in infos)<=30*1024*1024,"SZSE_XLSX_SIZE")
        def xml(name):
            raw=z.read(name)
            P.require(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(),
                      "SZSE_XLSX_XML_DECLARATION")
            return ET.fromstring(raw)
        wb=xml("xl/workbook.xml")
        prop=wb.find(ns+"workbookPr")
        P.require(prop is None or prop.get("date1904","0") in ("0","false"),
                  "SZSE_XLSX_DATE_SYSTEM")
        sheets=wb.findall(ns+"sheets/"+ns+"sheet")
        P.require(len(sheets)==1,"SZSE_XLSX_SHEET_COUNT")
        rid=sheets[0].get(rel+"id")
        links=[r for r in xml("xl/_rels/workbook.xml.rels") if r.get("Id")==rid]
        P.require(len(links)==1 and links[0].get("TargetMode","Internal")=="Internal"
                  and links[0].get("Type","").endswith("/worksheet"),"SZSE_XLSX_SHEET_REL")
        target=links[0].get("Target","")
        sheet=posixpath.normpath(target.lstrip("/") if target.startswith("/") else "xl/"+target)
        P.require(sheet.startswith("xl/worksheets/") and sheet.endswith(".xml"),
                  "SZSE_XLSX_SHEET_PATH")
        strings=[]
        if "xl/sharedStrings.xml" in z.namelist():
            strings=["".join(t.text or "" for t in item.iter(ns+"t"))
                     for item in xml("xl/sharedStrings.xml").findall(ns+"si")]
        def cell(c):
            P.require(c.find(ns+"f") is None,"SZSE_XLSX_FORMULA")
            kind=c.get("t","n");v=c.findtext(ns+"v","")
            if kind=="inlineStr":return "".join(t.text or "" for t in c.iter(ns+"t"))
            if kind=="s":
                index=int(v)
                P.require(0<=index<len(strings),"SZSE_XLSX_STRING_INDEX")
                return strings[index]
            P.require(kind in ("n","str","d"),"SZSE_XLSX_CELL_TYPE")
            return v
        values=[]
        for row in xml(sheet).findall(ns+"sheetData/"+ns+"row"):
            cells={}
            for c in row.findall(ns+"c"):
                match=re.fullmatch(r"([A-Z]{1,3})[1-9][0-9]*",c.get("r",""))
                P.require(match is not None and match[1] not in cells,"SZSE_XLSX_CELL_REF")
                cells[match[1]]=cell(c).strip()
            if any(cells.values()):values.append(cells)
            P.require(len(values)<=20000,"SZSE_XLSX_ROW_LIMIT")
        headers=[(i,{v:k for k,v in row.items()}) for i,row in enumerate(values[:10])
                 if all(v in row.values() for v in columns)]
        P.require(len(headers)==1,"SZSE_TERMINATION_SCHEMA")
        start,header=headers[0]
        def date_value(v):
            if re.fullmatch(r"[0-9]{4,5}(?:\\.0+)?",v):
                serial=int(float(v))
                P.require(61<=serial<=80000,"SZSE_XLSX_DATE_SERIAL")
                return str(date(1899,12,30)+timedelta(days=serial))
            if re.fullmatch(r"\\d{4}-\\d{2}-\\d{2}T00:00:00",v):return v[:10]
            return v
        rows=[]
        for row in values[start+1:]:
            item={name:row.get(header[name],"") for name in columns}
            if not any(item.values()):continue
            for name in columns[2:]:item[name]=date_value(item[name])
            rows.append(item)
        P.require(bool(rows),"SZSE_EMPTY_RESULT")
        return rows

def decode(market,payload):
    if market=="SH":
        doc=json.loads(payload)
        rows=doc["result"]
        P.require(isinstance(rows,list) and bool(rows),"SSE_EMPTY_RESULT")
        page=doc.get("pageHelp") or {}
        total=page.get("total")
        if total is not None:P.require(int(total)<=len(rows),"SSE_TRUNCATED_LIST")
        P.require(any("DELIST_DATE" in r for r in rows),"SSE_DATE_FIELD")
        return rows
    return decode_szse_xlsx(payload)

def run(root,work,*,replay_dir=None):
    import backtest_targeted_day_repair as H
    _,reports,_,_=P.plan(work)
    ep=work/"day-status-evidence.json";mp=work/"stock-basic-evidence.json"
    sp=work/"baostock-stock-basic-snapshot.json"
    evidence=P.load(ep);meta=P.load(mp);snapshot=P.load(sp)
    P.require(meta["format"]=="backtest_stock_basic_evidence_v1"
              and meta["day_status_sha256"]==H.L.hash_file(ep)
              and meta["source_snapshot_sha256"]==H.L.hash_file(sp),"EXCHANGE_EVIDENCE_STALE")
    base=H.L.storage_root(root);hashes={}
    for year,doc in reports.items():
        path=H.annual(base,"day",int(year))
        digest=doc.get("source_day_sha256_after") or doc["source_day_sha256"]
        P.require(H.L.hash_file(path)==digest==evidence["annual_day_sha256"][year]
                  ==meta["annual_day_sha256"][year],"EXCHANGE_DAY_SOURCE:"+year)
        hashes[year]=digest
    recomputed=S.review(reports,evidence,snapshot["metadata"])
    for field in ("records","counts","counts_by_year"):
        P.require(recomputed[field]==meta[field],"EXCHANGE_METADATA_REPLAY:"+field)
    replay=None
    if replay_dir is not None:
        P.require(replay_dir.is_dir() and not replay_dir.is_symlink()
                  and replay_dir.resolve().parent==work.resolve()
                  and replay_dir.name.startswith("exchange-delist-evidence-"),"EXCHANGE_REPLAY_SCOPE")
        replay=P.load(replay_dir/"receipt.json")
        P.require(replay["format"]=="backtest_exchange_delist_evidence_v1"
                  and replay["prior_day_status_sha256"]==H.L.hash_file(ep)
                  and replay["prior_metadata_sha256"]==H.L.hash_file(mp)
                  and replay["annual_day_sha256"]==hashes,"EXCHANGE_REPLAY_BINDING")
        for market,filename in (("SH","SH.json"),("SZ","SZ.xlsx")):
            raw=replay_dir/filename
            P.require(raw.is_file() and not raw.is_symlink()
                      and raw.stat().st_size<=10*1024*1024
                      and H.L.hash_file(raw)==replay["sources"][market]["raw_sha256"],
                      "EXCHANGE_REPLAY_RAW_SHA:"+market)
    out=work/("exchange-delist-evidence-"+datetime.now(H.L.UTC8).strftime("%Y%m%d-%H%M%S-%f"))
    out.mkdir();listed={};enabled={};sources={}
    for market in ("SH","SZ"):
        try:
            filename=market+(".json" if market=="SH" else ".xlsx")
            payload=(replay_dir/filename).read_bytes() if replay else fetch(market)
            raw=out/filename
            raw.write_bytes(payload)
            rows=decode(market,payload)
            if market=="SH":
                print("SSE_RAW_SCHEMA="+json.dumps(sse_schema(rows),ensure_ascii=True,sort_keys=True),flush=True)
            listed[market]=parse_list(market,rows)
            passed,checks=controls(market,listed[market])
            enabled[market]=passed
            sources[market]={"source_url":SSE_URL if market=="SH" else SZSE_URL,
                "raw_sha256":H.L.hash_file(raw),"raw_rows":len(rows),
                "parsed_symbols":len(listed[market]),"control_pass":passed,"controls":checks}
        except Exception as exc:
            enabled[market]=False
            sources[market]={"control_pass":False,"error":str(exc)[:300],"error_type":type(exc).__name__}
        print("EXCHANGE_DELIST_SOURCE="+json.dumps({"market":market,**sources[market]},sort_keys=True),flush=True)
    result=review(meta,snapshot["metadata"],listed,enabled)
    result.update(format="backtest_exchange_delist_evidence_v1",sources=sources,
                  prior_day_status_sha256=H.L.hash_file(ep),prior_metadata_sha256=H.L.hash_file(mp),
                  annual_day_sha256=hashes,run_dir=str(out),
                  replay_of=str(replay_dir) if replay else None,
                  provider_queries=0 if replay else 2)
    for year,digest in hashes.items():
        P.require(H.L.hash_file(H.annual(base,"day",int(year)))==digest,"EXCHANGE_DAY_CHANGED")
    if replay:
        old_sz=[r for r in replay["records"] if r["symbol"].startswith("SZ")]
        new_sz=[r for r in result["records"] if r["symbol"].startswith("SZ")]
        P.require(old_sz==new_sz,"EXCHANGE_REPLAY_SZ_EVIDENCE_DRIFT")
    H.S._save(out/"receipt.json",result)
    H.S._save(work/"exchange-delist-evidence.json",result)
    print("EXCHANGE_DELIST_EVIDENCE="+json.dumps({k:v for k,v in result.items()
         if k not in ("records","annual_day_sha256","symbols")},sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--worker",action="store_true")
    p.add_argument("--replay-dir",type=Path)
    a=p.parse_args()
    P.require(a.work.name=="backtest_targeted_repair" and a.work.parent.name=="work"
              and not a.work.is_symlink(),"WORK_SCOPE")
    if not a.worker:
        cmd=[sys.executable,"-u","-B",str(Path(__file__).resolve()),
              "--root",str(a.root),"--work",str(a.work),"--worker"]
        if a.replay_dir:cmd.extend(["--replay-dir",str(a.replay_dir)])
        try:sys.exit(subprocess.run(cmd,timeout=180).returncode)
        except subprocess.TimeoutExpired:
            print("EXCHANGE_DELIST_TIMEOUT=180",flush=True);sys.exit(124)
    import live_sync as LIVE
    LIVE.WORK=a.work.resolve().parent
    with LIVE.exclusive_writer():run(a.root,a.work,replay_dir=a.replay_dir)
if __name__=="__main__":main()
