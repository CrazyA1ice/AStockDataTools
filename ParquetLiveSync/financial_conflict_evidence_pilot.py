#!/usr/bin/env python3
"""Bounded private financial conflict evidence, no import or policy activation."""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
from datetime import datetime
import hashlib,json,os,subprocess,sys
from pathlib import Path
import diagnose_financial_pending_fields as D
from recheck_exact_open_conflicts import daily_priority_window

LEDGER_SHA="1d28df06e8cb891a320a976aef5d011d66c8abeb9f251e7fd1a0f46d7039e7a1"
EXPECTED={"Capital":199,"HolderNum":7,"Top10FlowHolder":48,"Top10Holder":152}
FORMAT="financial_conflict_evidence_pilot_v1"

def require(ok,reason):
    if not ok:raise ValueError(reason)

def sha(path):
    require(path.is_file() and not path.is_symlink(),"EVIDENCE_FILE")
    return hashlib.sha256(path.read_bytes()).hexdigest()

def selection(state):
    summary,groups=D.summarize(state)
    require(summary["pending_total"]==407 and summary["reason_counts"]==
        {"SOURCE_HISTORY_CONFLICT":406,"CACHE_DECODE_ERROR":1}
        and summary["first_reported_conflict_table_counts"]==EXPECTED
        and summary["capital_reported_proof_counts"]=={
            "REPORT_KEYS_ADDED_OR_REMOVED":190,"BUSINESS_OR_DATE_FIELD_CHANGED":7,
            "HISTORICAL_BUSINESS_FIELD_REVISION":2},"PILOT_LEDGER_SCOPE")
    selected=D.select_samples(groups,state,3)
    require(len(selected)==12 and len(set(selected))==12,"PILOT_SELECTION")
    return selected

def capital_extension(saved,fresh):
    """Diagnostic only: do old typed report keys and business variants survive?

    Exact JSON values retain date types, announcement dates and all fields
    except _index and m_quarter. Never infer a missing old variant equivalent
    to a newly revised business row; duplicate keys are separately blocked.
    """
    def canon(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    def split(row):
        key=row.get("m_timetag")
        if key is None or isinstance(key,(bool,list,dict)) or str(key).strip() in ("","0") or "m_quarter" not in row:
            raise ValueError("CAPITAL_KEY_OR_LAYOUT")
        return canon(key),canon({k:v for k,v in row.items() if k not in ("_index","m_quarter")})
    old=defaultdict(set);new=defaultdict(set)
    try:
        if not saved:return {"classification":"BASELINE_MISSING"}
        for raw,n in saved.items():
            if n!=1:return {"classification":"HISTORICAL_DUPLICATE_RAW"}
            key,business=split(json.loads(raw));old[key].add(business)
        for row in fresh:
            key,business=split(row)
            if key in new:return {"classification":"FRESH_DUPLICATE_REPORT_KEY"}
            new[key].add(business)
        added=set(new)-set(old);removed=set(old)-set(new)
        changed={k for k in old.keys()&new.keys() if old[k]!=new[k]}
        status=("OLD_REPORT_KEYS_MISSING" if removed else
                "OLD_BUSINESS_OR_DATE_VARIANTS_CHANGED" if changed else
                "ADDED_KEYS_OLD_BUSINESS_PRESERVED_REVIEW_ONLY" if added else
                "SAME_KEYS_OLD_BUSINESS_PRESERVED_REVIEW_ONLY")
        return dict(classification=status,old_keys=len(old),new_keys=len(new),
            added_keys=len(added),removed_keys=len(removed),changed_shared_keys=len(changed),
            historical_multi_business_keys=sum(len(v)>1 for v in old.values()),
            admission_authorized=False)
    except (TypeError,ValueError,KeyError,AttributeError):
        return {"classification":"MALFORMED_KEY_OR_LAYOUT"}

class ExplicitTables:
    """Require explicit nine-table response BEFORE legacy worker normalizes it."""
    def __init__(self,xt,tables):self.xt=xt;self.tables=set(tables)
    def get_financial_data(self,symbols,tables,**kwargs):
        require(set(tables)==self.tables,"PILOT_REQUEST_TABLE_SCOPE")
        data=self.xt.get_financial_data(symbols,tables,**kwargs)
        require(isinstance(data,dict) and not set(data)-set(symbols),"PILOT_SOURCE_SYMBOL_SCOPE")
        for group in data.values():
            if group is None:continue
            require(isinstance(group,dict) and set(group)==self.tables
                and all(v is not None and hasattr(v,"to_dict") for v in group.values()),
                "PILOT_SOURCE_TABLE_OMITTED_OR_NULL")
        return data

def worker(module,code,output):
    # Only this subprocess touches the SDK. No download method is exposed.
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_worker as W
    from xtquant import xtdata
    require(E.valid_code(code)==code,"PILOT_CODE")
    try:
        W.collect(ExplicitTables(xtdata,E.FIN_TABLES),[code],output,mode="cache",
                  progress=lambda _:None)
    except UnicodeDecodeError:return 85
    except Exception as exc:
        # No raw values, paths or provider exceptions printed.
        print("FINANCIAL_PILOT_WORKER_ERROR="+type(exc).__name__,flush=True);return 86
    return 0

def compare(F,E,extra,code,tables):
    from qmt_capital_semantic_proof import prove_historical_union
    require(set(tables)==set(E.FIN_TABLES),"PILOT_TABLE_COVERAGE")
    result={}
    for table in E.FIN_TABLES:
        fresh=tables[table]
        require(isinstance(fresh,list) and len(fresh)<=100000 and all(
            isinstance(r,dict) and isinstance(r.get("_index"),str) for r in fresh),"PILOT_ROWS")
        asof,saved=F._prior_rows(extra,code,table);saved=saved or Counter()
        current=F._rows(fresh)
        diff=D.difference(saved,current)
        diff.pop("examples",None) # do not expose raw values
        diff["latest_saved_asof"]=asof
        if table=="Capital" and saved:
            proof=prove_historical_union(saved,fresh)
            diff["capital_original_classification"]=proof["classification"]
            diff["capital_extension_diagnosis"]=capital_extension(saved,fresh)
        result[table]=diff
    return result

def write_new(path,obj):
    require(not path.exists() and not path.is_symlink(),"PILOT_ARTIFACT_EXISTS")
    with path.open("x",encoding="utf-8") as f:
        json.dump(obj,f,sort_keys=True,ensure_ascii=True,allow_nan=False)
        f.flush();os.fsync(f.fileno())

def run(root,module):
    if daily_priority_window():return 75
    module=module.resolve()
    sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as F
    workspace=module/"work"/"qmt_extra"
    require(Path(F.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
            and E.WORK.resolve()==workspace,"PILOT_PRODUCTION_SCOPE")
    extra=E._storage(root);ledger=workspace/"financial-cache-progress.json"
    E._path_check(ledger)
    require(ledger.stat().st_size<=16*1024*1024 and sha(ledger)==LEDGER_SHA,"PILOT_LEDGER_PIN")
    state=json.loads(ledger.read_text(encoding="utf-8-sig"))
    require(state.get("root")==str(extra.resolve()),"PILOT_ROOT")
    codes=selection(state)
    folder=workspace/"financial-conflict-pilot-20261215"
    E._path_check(folder)
    with E.LIVE.exclusive_writer():
        require(sha(ledger)==LEDGER_SHA,"PILOT_LEDGER_CHANGED")
        folder.mkdir(exist_ok=True)
        counts=Counter();capital=Counter();conflicts=Counter()
        for code in codes:
            if daily_priority_window():break
            sub=folder/code;E._path_check(sub);sub.mkdir(exist_ok=True)
            intent=sub/"intent.json";receipt=sub/"receipt.json";raw=sub/"source.json"
            E._path_check(intent);E._path_check(receipt);E._path_check(raw)
            binding=dict(format=FORMAT,symbol=code,ledger_sha256=LEDGER_SHA,
                         qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
            if receipt.exists():
                rec=json.loads(receipt.read_text(encoding="utf-8"))
                require(all(rec.get(k)==v for k,v in binding.items()),"PILOT_RECEIPT_BINDING")
                require(rec.get("source_sha256")== (sha(raw) if raw.exists() else None),"PILOT_SOURCE_CHANGED")
            else:
                if intent.exists():
                    require(json.loads(intent.read_text(encoding="utf-8"))==binding,"PILOT_INTENT_BINDING")
                    rec=dict(**binding,status="INTERRUPTED_UNVERIFIED",source_sha256=sha(raw) if raw.exists() else None)
                else:
                    require(not raw.exists(),"PILOT_UNBOUND_SOURCE")
                    write_new(intent,binding)
                    try:
                        proc=subprocess.run([sys.executable,"-u","-B",str(Path(__file__).resolve()),
                            "--module",str(module),"--worker",code,"--output",str(raw)],
                            timeout=90,check=False)
                        if proc.returncode==85:rec=dict(**binding,status="CACHE_DECODE_ERROR")
                        elif proc.returncode!=0:rec=dict(**binding,status="WORKER_UNVERIFIED")
                        else:
                            data=json.loads(raw.read_text(encoding="utf-8"))
                            require(data.get("format")=="qmt_financial_cache_batch_v1"
                                and data.get("mode")=="cache" and data.get("symbols")==[code]
                                and data.get("refresh_start")==data.get("refresh_end")=="",
                                "PILOT_SOURCE_ENVELOPE")
                            if data["missing_symbols"]==[code]:
                                require(not data["records"],"PILOT_MISSING_SCOPE")
                                rec=dict(**binding,status="NO_CACHE")
                            else:
                                require(data["missing_symbols"]==[] and set(data["records"])=={code},"PILOT_PRESENT_SCOPE")
                                tables=data["records"][code]
                                require(data["row_counts"][code]=={k:len(v) for k,v in tables.items()},"PILOT_SOURCE_COUNTS")
                                results=compare(F,E,extra,code,tables)
                                rec=dict(**binding,status="COMPARED",all_nine_tables_checked=True,
                                    tables=results,strict_candidate=not any(x["removed_or_revised"] for x in results.values()))
                    except (subprocess.TimeoutExpired,ValueError,KeyError,TypeError,OSError,RuntimeError) as exc:
                        rec=dict(**binding,status="UNVERIFIED",error_type=type(exc).__name__)
                    rec["source_sha256"]=sha(raw) if raw.exists() else None
                require(sha(ledger)==LEDGER_SHA,"PILOT_LEDGER_CHANGED")
                write_new(receipt,rec)
            counts[rec["status"]]+=1
            if rec["status"]=="COMPARED":
                for table,diff in rec["tables"].items():
                    if diff["removed_or_revised"]:conflicts[table]+=1
                d=rec["tables"]["Capital"].get("capital_extension_diagnosis",{})
                if d:capital[d["classification"]]+=1
            print("FINANCIAL_PILOT_SAMPLE="+json.dumps(dict(symbol=code,status=rec["status"],
                strict_candidate=rec.get("strict_candidate",False),
                conflicting_tables=[k for k,v in rec.get("tables",{}).items() if v["removed_or_revised"]],
                capital_diagnosis=rec.get("tables",{}).get("Capital",{}).get("capital_extension_diagnosis"),
                receipt_sha256=sha(receipt)),sort_keys=True),flush=True)
        require(sha(ledger)==LEDGER_SHA,"PILOT_LEDGER_CHANGED")
        result=dict(selected=len(codes),completed=sum(counts.values()),status_counts=dict(counts),
            capital_diagnosis_counts=dict(capital),all_table_conflict_counts=dict(conflicts),
            ledger_sha256=LEDGER_SHA,private_evidence_dir=str(folder),qmt_download_calls=0,
            formal_files_written=False,pending_modified=False,admission_authorized=False)
        print("FINANCIAL_CONFLICT_PILOT="+json.dumps(result,sort_keys=True),flush=True)
        return 0 if sum(counts.values())==len(codes) else 75

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--worker")
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    if a.worker:
        require(a.output is not None and a.root is None,"PILOT_WORKER_ARGS")
        return worker(a.module,a.worker,a.output)
    require(a.root is not None and a.output is None,"PILOT_ARGS")
    return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
