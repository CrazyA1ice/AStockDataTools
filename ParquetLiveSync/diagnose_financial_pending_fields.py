#!/usr/bin/env python3
"""Read-only exact pending-ledger analysis and bounded cache-only field comparison.

No provider download, no admission waiver, no state/cursor/snapshot writes.
Single-field similarity is a diagnostic, not proof of record identity.
"""
import argparse
from collections import Counter,defaultdict
from datetime import datetime
import hashlib,json,re,sys,tempfile
from pathlib import Path
from recheck_exact_open_conflicts import daily_priority_window

TABLES=("Top10Holder","Top10FlowHolder")
REASONS=("NO_CACHE","SOURCE_HISTORY_CONFLICT","CACHE_DECODE_ERROR")

def summarize(state):
    if state.get("format")!="qmt_financial_cache_import_v1" or not isinstance(state.get("pending"),dict):
        raise ValueError("PENDING_LEDGER_FORMAT")
    counts=Counter();tables=Counter();groups=defaultdict(list)
    for code,row in sorted(state["pending"].items()):
        if not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)",code) or row.get("reason") not in REASONS:
            raise ValueError("PENDING_LEDGER_ENTRY")
        reason=row["reason"];counts[reason]+=1
        if reason=="SOURCE_HISTORY_CONFLICT":
            match=re.search(r"\btable=([A-Za-z0-9_]+)",row.get("detail",""))
            table=match.group(1) if match else "UNSPECIFIED"
            tables[table]+=1;groups[table].append(code)
    return dict(pending_total=sum(counts.values()),reason_counts=dict(counts),
        first_reported_conflict_table_counts=dict(tables),
        daily_date=state.get("daily_date"),daily_cursor=state.get("daily_cursor"),
        first_conflict_not_all_tables=True),groups

def difference(saved,current):
    """Compare counters of canonical JSON rows (already exclude _index).

    Match only unique mutual one-field neighbours in the unmatched sets;
    do not use a guessed shareholder key or assume a changed field harmless.
    Cap the quadratic comparison; retain unmatched counts on overflow.
    """
    missing=saved-current;added=current-saved
    out=dict(prior_rows=sum(saved.values()),current_rows=sum(current.values()),
        removed_or_revised=sum(missing.values()),new_or_revised=sum(added.values()),
        unique_one_field_pairs=0,changed_field_counts={},examples=[],
        semantic_equivalence_certified=False)
    if len(missing)*len(added)>10000:
        out["comparison_budget_exceeded"]=True;return out
    old={k:json.loads(k) for k in missing};new={k:json.loads(k) for k in added}
    forward=defaultdict(list);back=defaultdict(list)
    for a,x in old.items():
        for b,y in new.items():
            fields=sorted(k for k in x.keys()|y.keys()
                          if k not in x or k not in y or
                          json.dumps(x[k],sort_keys=True)!=json.dumps(y[k],sort_keys=True))
            if len(fields)==1:
                forward[a].append((b,fields[0]));back[b].append(a)
    counts=Counter()
    for a,links in forward.items():
        if len(links)!=1:continue
        b,field=links[0]
        if len(back[b])!=1:continue
        n=min(missing[a],added[b]);counts[field]+=n
        if len(out["examples"])<3:
            out["examples"].append(dict(field=field,old_value=old[a].get(field),
                new_value=new[b].get(field),old_field_present=field in old[a],
                new_field_present=field in new[b],matched_multiplicity=n))
    out["unique_one_field_pairs"]=sum(counts.values())
    out["changed_field_counts"]=dict(counts)
    return out

def emit(tag,obj):
    print(tag+"="+json.dumps(obj,ensure_ascii=True,sort_keys=True,allow_nan=False),flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--sample-per-table",type=int,default=0)
    a=p.parse_args()
    if not 0<=a.sample_per_table<=3:raise ValueError("SAMPLE_LIMIT")
    module=a.module.resolve();workspace=module/"work"/"qmt_extra"
    path=workspace/"financial-cache-progress.json"
    if not path.is_file() or any(x.is_symlink() for x in (path,*path.parents)):
        raise ValueError("PENDING_LEDGER_PATH")
    body=path.read_bytes()
    if len(body)>16*1024*1024:raise ValueError("PENDING_LEDGER_SIZE")
    state=json.loads(body.decode("utf-8-sig"));report,groups=summarize(state)
    emit("FINANCIAL_PENDING_BREAKDOWN",dict(**report,ledger_sha256=hashlib.sha256(body).hexdigest(),
        qmt_download_calls=0,formal_files_written=False))
    if not a.sample_per_table:return 0
    if daily_priority_window():
        emit("FINANCIAL_FIELD_DIAGNOSIS",dict(status="DAILY_UPDATE_PRIORITY_WINDOW",sampled=0,
            qmt_download_calls=0,formal_files_written=False));return 75
    sys.path.insert(0,str(module))
    import qmt_extra_financial_cache_import as F
    import qmt_extra_data as E
    if Path(F.__file__).resolve()!=module/"qmt_extra_financial_cache_import.py" or E.WORK.resolve()!=workspace:
        raise ValueError("PRODUCTION_MODULE_SCOPE")
    extra=E._storage(a.root)
    if state.get("root")!=str(extra.resolve()):raise ValueError("PENDING_ROOT_MISMATCH")
    selected=sorted({s for t in TABLES for s in groups[t][:a.sample_per_table]})
    completed=0
    with E.LIVE.exclusive_writer(),tempfile.TemporaryDirectory(prefix="finance-field-review-") as tmp:
        if path.read_bytes()!=body:raise ValueError("PENDING_LEDGER_CHANGED")
        for code in selected:
            if daily_priority_window():break
            try:
                present,missing=F._worker_batch([code],"cache",
                    datetime.now(E.L.UTC8).date().isoformat(),120,Path(tmp),90)
            except F.QMTCacheDecodeError:
                emit("FINANCIAL_FIELD_SAMPLE",dict(symbol=code,status="CACHE_DECODE_ERROR"));completed+=1;continue
            if missing:
                emit("FINANCIAL_FIELD_SAMPLE",dict(symbol=code,status="NO_CACHE"));completed+=1;continue
            details={}
            for table in E.FIN_TABLES:
                _,saved=F._prior_rows(extra,code,table)
                result=difference(saved or Counter(),F._rows(present[code][table]))
                if result["removed_or_revised"]:details[table]=result
            emit("FINANCIAL_FIELD_SAMPLE",dict(symbol=code,status="COMPARED",
                all_nine_tables_checked=True,conflicting_tables=details));completed+=1
        if path.read_bytes()!=body:raise ValueError("PENDING_LEDGER_CHANGED")
    emit("FINANCIAL_FIELD_DIAGNOSIS",dict(status="COMPLETE" if completed==len(selected) else "DEFERRED",
        selected=len(selected),sampled=completed,qmt_download_calls=0,formal_files_written=False,
        pending_ledger_modified=False,semantic_admission_authorized=False))
    return 0 if completed==len(selected) else 75

if __name__=="__main__":sys.exit(main())
