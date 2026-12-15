#!/usr/bin/env python3
"""Offline adjudication of the 12 sealed financial samples, private Capital preview.

No xtquant, no cache requests, no production import or activation. One exact
observed extension-only stock may receive a PRIVATE versioned snapshot.
Old data, active pins and pending state are never changed.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date,timedelta
import hashlib,json,re,sys
from pathlib import Path

import financial_conflict_evidence_pilot as F
from recheck_exact_open_conflicts import daily_priority_window

ASOF="2026-12-15"
TARGET="002188.SZ"
FORMAT="financial_conflict_offline_preview_v1"
PINS={
    "002188.SZ":"309a0c89e085cd39c0f57232e2fbefc28a5bc00a830c777e4b1f6781a28e51cb",
    "002850.SZ":"48dbc1f9bec2cdbb18e832c71e8249f5dc3c9f7abe3a2a49051a26311b8f1423",
    "200055.SZ":"aef29407b6f536a0239821d55d7179ee205cac8bbbcd9b3834abd80641db7f69",
    "002131.SZ":"a2f7458e83bb4ccc8749c429e4b7ff3713f4a52dee5642e5f99557729b08aef2",
    "002132.SZ":"bc3df4fbf4c59ef78ebc005d6face3aaab33a3bd41d03e88e36019068a1b3c00",
    "002133.SZ":"b3cd1b614825739c2c58cba2ad127ede96faf10f4629bab02a9749cfe11ba6e3",
    "002146.SZ":"b8b74a3f44133537230bc102a622e65a45f4bb10e842150ff6c4bebc163c0bf3",
    "002149.SZ":"f7be5c615fe5cd60951cf0437ce667fa8697a2cac861b690a3ee2e2017326321",
    "002153.SZ":"5cdb3b685e916f1b5870f1b02c3c0882e940c4a57278e2a8384b937b82ba0cde",
    "002297.SZ":"e764b98956f39b86ceff92d8b8b719fb6d8a338077bfa15ce1742bf38b196866",
    "002328.SZ":"4bc3caf174f875486b7c104c4d84befbbc693cf0fb20a81fa3b3c645c2ea7edb",
    "002572.SZ":"f016042bc1461615a0c818f9f034c134c2b1b26d9e3cfb2e8cd3d143d2da220a",
}
EXPECTED_CONFLICTS={"Capital":10,"HolderNum":3,"Top10FlowHolder":3,"Top10Holder":4}
require=F.require

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,
        separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()

def read_evidence(folder,code,tables):
    sub=folder/code
    require(not sub.is_symlink(),"OFFLINE_EVIDENCE_LINK")
    receipt=sub/"receipt.json";source=sub/"source.json";intent=sub/"intent.json"
    require(F.sha(receipt)==PINS[code],"OFFLINE_RECEIPT_PIN")
    r=json.loads(receipt.read_text(encoding="utf-8"))
    binding=dict(format=F.FORMAT,symbol=code,ledger_sha256=F.LEDGER_SHA,
        qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
    require(all(r.get(k)==v for k,v in binding.items()) and
        r.get("status")=="COMPARED" and r.get("all_nine_tables_checked") is True
        and r.get("strict_candidate") is False,"OFFLINE_RECEIPT_SCOPE")
    require(intent.is_file() and not intent.is_symlink()
        and json.loads(intent.read_text(encoding="utf-8"))==binding,"OFFLINE_INTENT_SCOPE")
    require(source.stat().st_size<=256*1024*1024 and F.sha(source)==r["source_sha256"],
        "OFFLINE_SOURCE_PIN")
    d=json.loads(source.read_text(encoding="utf-8"))
    require(d.get("format")=="qmt_financial_cache_batch_v1" and d.get("mode")=="cache"
        and d.get("symbols")==[code] and d.get("missing_symbols")==[]
        and d.get("refresh_start")==d.get("refresh_end")==""
        and set(d["records"])==set(d["row_counts"])=={code},"OFFLINE_SOURCE_SCOPE")
    fresh=d["records"][code]
    require(set(fresh)==set(tables) and d["row_counts"][code]=={k:len(v) for k,v in fresh.items()}
        and all(isinstance(v,list) and len(v)<=100000 and all(isinstance(x,dict)
            and isinstance(x.get("_index"),str) for x in v) for v in fresh.values()),
        "OFFLINE_NINE_TABLES")
    return r,fresh

def provider_date(value):
    """Recognize only explicit calendar encodings; do not guess epochs or units."""
    if type(value) is int: value=str(value)
    if type(value) is not str:return None
    if re.fullmatch(r"[0-9]{8}",value):
        value=value[:4]+"-"+value[4:6]+"-"+value[6:]
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):return None
    try:return date.fromisoformat(value)
    except ValueError:return None

def extension_preview(saved,fresh,asof):
    proof=F.capital_extension(saved,fresh)
    if proof["classification"]!="ADDED_KEYS_OLD_BUSINESS_PRESERVED_REVIEW_ONLY":
        return dict(status="BLOCKED_CAPITAL_SEMANTICS",proof=proof)
    def key(row):return json.dumps(row["m_timetag"],ensure_ascii=False,separators=(",",":"),sort_keys=True)
    historical={key(json.loads(r)) for r in saved}
    added=[r for r in fresh if key(r) not in historical]
    require(len(added)==proof["added_keys"],"OFFLINE_ADDED_KEY_COUNT")
    observed=date.fromisoformat(asof)
    date_counts=Counter()
    for row in added:
        report=provider_date(row.get("m_timetag"))
        announce=provider_date(row.get("m_anntime"))
        if report is None or announce is None:date_counts["UNVERIFIED_DATE_ENCODING"]+=1
        elif report>announce or announce>observed:date_counts["INVALID_OR_FUTURE_DATE"]+=1
        else:date_counts["CALENDAR_DATES_VALID"]+=1
    return dict(status="PRIVATE_VERSION_PREVIEW_ELIGIBLE" if
        date_counts=={"CALENDAR_DATES_VALID":len(added)} else "BLOCKED_ADDED_DATE_EVIDENCE",
        proof=proof,added_date_checks=dict(date_counts),
        observation_asof=asof,earliest_consumer_date=(observed+timedelta(days=1)).isoformat(),
        provider_date_semantics_independently_certified=False,admission_authorized=False)

def visible(preview,decision_date):
    """Conservative private candidate fence, not an installed consumer."""
    return (preview.get("status")=="PRIVATE_VERSION_PREVIEW_ELIGIBLE"
        and date.fromisoformat(decision_date)>=date.fromisoformat(preview["earliest_consumer_date"]))

def old_inventory(E,extra,code,tables):
    """Bind physical immutable files and active pointers for this one stock."""
    records={}
    for table in tables:
        base=extra/"financial"/table/code
        E._path_check(base)
        for kind,pattern in (("snapshots","*.parquet"),("active","*.json")):
            folder=base/kind;E._path_check(folder)
            for path in sorted(folder.glob(pattern)):
                E._path_check(path)
                require(path.is_file() and not path.is_symlink(),"OFFLINE_OLD_FILE")
                records[str(path.relative_to(extra))]=E.L.hash_file(path)
    return records

def run(root,module):
    if daily_priority_window():return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    import pyarrow.parquet as pq
    workspace=module/"work"/"qmt_extra"
    require(Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and E.WORK.resolve()==workspace,"OFFLINE_PRODUCTION_SCOPE")
    extra=E._storage(root);ledger=workspace/"financial-cache-progress.json"
    folder=workspace/"financial-conflict-pilot-20261215"
    out=workspace/"financial-conflict-offline-preview-20261215"
    for p in (ledger,folder,out):E._path_check(p)
    with E.LIVE.exclusive_writer():
        require(F.sha(ledger)==F.LEDGER_SHA,"OFFLINE_LEDGER_PIN")
        state=json.loads(ledger.read_text(encoding="utf-8-sig"))
        require(state.get("root")==str(extra.resolve()) and set(F.selection(state))==set(PINS),
            "OFFLINE_LEDGER_SCOPE")
        counts=Counter();table_counts=Counter();patterns=Counter();samples={}
        inventory=old_inventory(E,extra,TARGET,E.FIN_TABLES)
        target_fresh=None;target_receipt=None;target_proof=None
        for code in PINS:
            if daily_priority_window():return 75
            E._path_check(folder/code)
            rec,fresh=read_evidence(folder,code,E.FIN_TABLES)
            results=F.compare(I,E,extra,code,fresh)
            require(results==rec["tables"],"OFFLINE_PRIOR_OR_SOURCE_DRIFT:"+code)
            conflicts=sorted(k for k,v in results.items() if v["removed_or_revised"])
            table_counts.update(conflicts)
            diagnosis=results["Capital"].get("capital_extension_diagnosis",{}).get("classification")
            patterns[diagnosis]+=1
            if code==TARGET:
                require(conflicts==["Capital"],"OFFLINE_TARGET_OTHER_TABLE_CONFLICT")
                _,saved=I._prior_rows(extra,code,"Capital")
                require(saved and results["Capital"]["latest_saved_asof"]<ASOF,
                    "OFFLINE_TARGET_REQUIRES_PRIOR_DAY")
                target_proof=extension_preview(saved,fresh["Capital"],ASOF)
                require(target_proof["proof"].get("added_keys")==1
                    and target_proof["proof"].get("old_keys")==108
                    and target_proof["proof"].get("new_keys")==109,"OFFLINE_TARGET_KEY_SCOPE")
                target_fresh=fresh;target_receipt=rec
            elif diagnosis=="OLD_BUSINESS_OR_DATE_VARIANTS_CHANGED":counts["BUSINESS_REVISION_BLOCKED"]+=1
            else:counts["OTHER_TABLE_CONFLICT_BLOCKED"]+=1
            samples[code]=dict(conflicting_tables=conflicts,capital_diagnosis=diagnosis,
                receipt_sha256=PINS[code],source_sha256=rec["source_sha256"],
                other_table_additions={t:v["new_or_revised"] for t,v in results.items()
                    if t!="Capital" and v["new_or_revised"]})
        require(dict(table_counts)==EXPECTED_CONFLICTS and dict(patterns)=={
            "ADDED_KEYS_OLD_BUSINESS_PRESERVED_REVIEW_ONLY":1,
            "OLD_BUSINESS_OR_DATE_VARIANTS_CHANGED":2,
            "SAME_KEYS_OLD_BUSINESS_PRESERVED_REVIEW_ONLY":9},"OFFLINE_PILOT_COUNTS")
        counts[target_proof["status"]]+=1
        require(F.sha(ledger)==F.LEDGER_SHA and inventory==old_inventory(E,extra,TARGET,E.FIN_TABLES),
            "OFFLINE_PREIMAGE_CHANGED")
        out.mkdir(exist_ok=True)
        candidate_sha=None;candidate_name=None
        if target_proof["status"]=="PRIVATE_VERSION_PREVIEW_ELIGIBLE":
            arrow=E.snapshot_table(ASOF,TARGET,"Capital",target_fresh["Capital"])
            require(arrow.num_rows==109 and arrow.schema==E.RAW_SCHEMA,"OFFLINE_PRIVATE_SCHEMA")
            candidate_name=E._snapshot_path(extra,"financial/Capital/"+TARGET,ASOF,arrow).name
            candidate=out/candidate_name
            E._path_check(candidate)
            if not candidate.exists():
                # Private stage only, with exclusive scratch and verified roundtrip.
                scratch=out/(candidate_name+".part")
                require(not scratch.exists(),"OFFLINE_PRIVATE_INTERRUPTED")
                pq.write_table(arrow,scratch,compression="zstd")
                require(E._read_closed_parquet(scratch).equals(arrow,check_metadata=False),"OFFLINE_ROUNDTRIP")
                scratch.rename(candidate)
            require(E._read_closed_parquet(candidate).equals(arrow,check_metadata=False),"OFFLINE_PRIVATE_CHANGED")
            candidate_sha=E.L.hash_file(candidate)
        require(F.sha(ledger)==F.LEDGER_SHA and inventory==old_inventory(E,extra,TARGET,E.FIN_TABLES),
            "OFFLINE_POSTIMAGE_CHANGED")
        for code in PINS:
            r,_=read_evidence(folder,code,E.FIN_TABLES)
            require(r["source_sha256"]==samples[code]["source_sha256"],"OFFLINE_SOURCE_CHANGED")
        result=dict(format=FORMAT,ledger_sha256=F.LEDGER_SHA,verified_samples=12,
            all_table_conflicts=dict(table_counts),capital_diagnoses=dict(patterns),
            classifications=dict(counts),samples=samples,target=TARGET,target_preview=target_proof,
            candidate_filename=candidate_name,candidate_sha256=candidate_sha,
            historical_physical_inventory_sha256=digest(inventory),historical_files=len(inventory),
            source_receipt_sha256=PINS[TARGET],source_sha256=target_receipt["source_sha256"],
            qmt_cache_reads=0,qmt_download_calls=0,formal_files_written=False,
            pending_modified=False,admission_authorized=False,consumer_integration_verified=False)
        manifest=out/"receipt.json"
        E._path_check(manifest)
        if manifest.exists():require(json.loads(manifest.read_text(encoding="utf-8"))==result,"OFFLINE_EXISTING_RECEIPT_CHANGED")
        else:F.write_new(manifest,result)
        print("FINANCIAL_OFFLINE_PREVIEW="+json.dumps({k:v for k,v in result.items() if k!="samples"}|
            {"receipt_sha256":F.sha(manifest),"receipt_path":str(manifest)},sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--module",type=Path,required=True)
    a=p.parse_args();return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
