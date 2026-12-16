#!/usr/bin/env python3
"""Seal and query the committed 48-stock raw financial revision cohort.

Only immutable, verified snapshots from this exact transaction are exposed.
A consumer verification date is an additional conservative availability fence,
not an assertion about the provider's historical public announcement time.
No full-universe lookup, historical fallback, source fetch or trading feature.
"""
from __future__ import annotations
import argparse,hashlib,json,re,sys
from collections import Counter
from contextlib import ExitStack
from datetime import date,datetime,timedelta
from pathlib import Path

FORMAT="financial_revision_pit_observation_contract_v1"
ASOF="2026-12-15"
SUMMARY="ca23656a03620cb8d207cef20389c13a8ea20fe651405ffb4a12799a20cc7121"
BEFORE="b6980f13150fd817bba815d0f9e4f894cb40e2afad1766a240add0d4d29f34db"
AFTER="ac6a73f8b33330267c9be61602eb03e143eadbe120d22480cb8be059a2d54e8b"
COUNTS={"Capital":41,"HolderNum":13,"Top10FlowHolder":5,"Top10Holder":16}
SUPPORTED={"Capital","Top10Holder","Top10FlowHolder"}
STAGE="financial-targeted-revision-preview-20261215"
FILENAME="pit-observation-contract-v1.json"

def need(ok,message):
    if not ok:raise ValueError(message)

def sha(path):
    safe(path)
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def safe(path):
    need(not any(x.is_symlink() for x in (path,*path.parents)),"PIT_LINK")

def read(path):
    safe(path);need(path.is_file() and path.stat().st_size<=16*1024*1024,"PIT_JSON_FILE")
    return json.loads(path.read_text(encoding="utf-8-sig"))

def day(value):
    if type(value) is int:value=str(value)
    if type(value) is not str:return None
    if re.fullmatch(r"[0-9]{8}",value):
        value=value[:4]+"-"+value[4:6]+"-"+value[6:]
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):return None
    try:return date.fromisoformat(value)
    except ValueError:return None

def iso(value):
    d=day(value)
    need(d is not None and type(value) is str and value==d.isoformat(),"PIT_DATE")
    return d

def row_visibility(table,rows,verified_asof,decision_date):
    verified=iso(verified_asof);decision=iso(decision_date)
    need(verified>=iso(ASOF),"PIT_VERIFY_DATE")
    if table not in SUPPORTED:return [],{"RAW_ARCHIVE_ONLY":len(rows)}
    if decision<=verified:return [],{"BEFORE_CONSUMER_FENCE":len(rows)}
    counts=Counter();out=[]
    keys=Counter(day(r.get("m_timetag")) for r in rows) if table=="Capital" else Counter()
    for row in rows:
        if table=="Capital":
            effective=day(row.get("m_timetag"));ann=day(row.get("m_anntime"))
        else:
            effective=day(row.get("endDate"));ann=day(row.get("declareDate"))
        if effective is None or ann is None or (table!="Capital" and effective>ann):
            counts["INVALID_OR_UNVERIFIED_DATE"]+=1
        elif table=="Capital" and keys[effective]!=1:
            counts["AMBIGUOUS_CHANGE_DATE"]+=1
        elif max(iso(ASOF),verified,effective,ann)>=decision:
            counts["NOT_YET_VISIBLE"]+=1
        else:
            out.append(row);counts["VISIBLE_RAW_OBSERVATION"]+=1
    return out,dict(counts)

def validate_transaction(out,manifest):
    intent=read(out/"apply-intent.json");receipt=read(out/"apply-receipt.json")
    need(intent.get("format")=="financial_targeted_revision_apply_intent_v1"
        and intent.get("summary_sha256")==SUMMARY and intent.get("before_sha256")==BEFORE
        and intent.get("after_sha256")==AFTER and intent.get("rebase") is True
        and intent.get("original_observation_asof")==ASOF and intent.get("activation_started_asof")==ASOF
        and intent.get("skipped")=={} and intent.get("stocks")==sorted(manifest["stocks"])
        and len(intent["stocks"])==48,"PIT_COMMIT_INTENT")
    expected=dict(status="FINANCIAL_TARGETED_REVISION_COMMITTED",summary_sha256=SUMMARY,
        ledger_before_sha256=BEFORE,ledger_after_sha256=AFTER,stocks=48,snapshots=75,
        total_candidate_raw_rows=15994,historical_files_preserved=850,pending_before=326,pending_after=278,
        capital_added_keys=57,allowed_missing_capital_variants=143,holder_type_revision_pairs=8,
        snapshots_by_table=COUNTS,kind_counts={"capital_date":40,"holder_type":8},
        daily_plan_replay="48/48 PASS",formal_files_written=True,old_files_overwritten=False,
        policy_installed=True,rebase=True,skipped_counts={},original_observation_asof=ASOF,
        activation_started_asof=ASOF,consumer_integration_verified=False,
        provider_publication_semantics_certified=False,semantic_equivalence_certified=False,
        earliest_consumer_date=None,qmt_cache_reads=0,qmt_download_calls=0)
    need(all(k in receipt and receipt[k]==v for k,v in expected.items()),"PIT_COMMIT_RECEIPT")
    need(sha(out/"ledger.before.json")==BEFORE and sha(out/"ledger.after.json")==AFTER,"PIT_LEDGER_PINS")
    before=read(out/"ledger.before.json");after=read(out/"ledger.after.json")
    codes=set(intent["stocks"])
    need(codes<=set(before["pending"]) and set(before["pending"])-set(after["pending"])==codes,
        "PIT_LEDGER_REMOVAL")
    expected_state=dict(before,pending={k:v for k,v in before["pending"].items() if k not in codes})
    need(after==expected_state,"PIT_LEDGER_UNRELATED_CHANGE")
    return dict(intent_sha256=sha(out/"apply-intent.json"),receipt_sha256=sha(out/"apply-receipt.json"),
        ledger_before_sha256=BEFORE,ledger_after_sha256=AFTER)

def validate_contract(doc):
    need(doc["format"]==FORMAT and doc["summary_sha256"]==SUMMARY
        and doc["observation_asof"]==ASOF and doc["stocks"]==48
        and doc["snapshot_count"]==75 and doc["rows"]==15994
        and doc["provider_publication_semantics_certified"] is False
        and doc["consumer_integration_verified"] is False
        and doc["trading_signal_authorized"] is False,"PIT_CONTRACT_SCOPE")
    verified=iso(doc["consumer_verified_asof"])
    need(verified>=iso(ASOF) and doc["earliest_consumer_date"]==(verified+timedelta(days=1)).isoformat(),
        "PIT_CONTRACT_FENCE")
    records=doc["snapshots"];keys={(r["symbol"],r["table"]) for r in records}
    need(len(records)==len(keys)==75 and len({s for s,t in keys})==48
        and dict(Counter(t for s,t in keys))==COUNTS and sum(r["rows"] for r in records)==15994,
        "PIT_CONTRACT_COUNTS")
    for r in records:
        need(isinstance(r["symbol"],str) and re.fullmatch(r"[0-9]{6}[.](SH|SZ|BJ)",r["symbol"])
            and r["table"] in COUNTS and r["observation_asof"]==ASOF
            and re.fullmatch(r"2026-12-15-[0-9a-f]{16}[.]parquet",r["filename"])
            and re.fullmatch(r"[0-9a-f]{64}",r["sha256"])
            and type(r["rows"]) is int and r["rows"]>0
            and r["visibility_policy"]==("DATED_RAW_OBSERVATION" if r["table"] in SUPPORTED else "RAW_ARCHIVE_ONLY"),
            "PIT_CONTRACT_ENTRY")
    return doc

def load_contract(path,expected_sha):
    need(isinstance(expected_sha,str) and re.fullmatch(r"[0-9a-f]{64}",expected_sha)
        and sha(path)==expected_sha,"PIT_CONTRACT_PIN")
    doc=validate_contract(read(path))
    need(sha(path)==expected_sha,"PIT_CONTRACT_CHANGED")
    return doc

def query(E,extra,contract_path,expected_sha,code,table,decision_date):
    """Local API; return raw dated observations and provenance, no trade signals."""
    doc=load_contract(contract_path,expected_sha)
    decision=iso(decision_date)
    need(str(extra.resolve())==doc["root"],"PIT_QUERY_ROOT")
    need(E.valid_code(code)==code and table in COUNTS,"PIT_QUERY_SCOPE")
    entry=next((r for r in doc["snapshots"] if (r["symbol"],r["table"])==(code,table)),None)
    report=dict(symbol=code,table=table,decision_date=decision_date,contract_sha256=expected_sha,
        provider_publication_semantics_certified=False,trading_signal_authorized=False)
    if entry is None:return [],dict(report,status="OUTSIDE_SEALED_SNAPSHOT_SCOPE")
    if table not in SUPPORTED:return [],dict(report,status="RAW_ARCHIVE_ONLY")
    if decision<iso(doc["earliest_consumer_date"]):
        return [],dict(report,status="BEFORE_CONSUMER_FENCE",earliest_consumer_date=doc["earliest_consumer_date"])
    path=extra/"financial"/table/code/"snapshots"/entry["filename"]
    need(sha(path)==entry["sha256"],"PIT_QUERY_SNAPSHOT_PIN")
    arrow=E._verify_financial_snapshot_file(extra,code,table,ASOF,path)
    need(arrow.num_rows==entry["rows"],"PIT_QUERY_SNAPSHOT_ROWS")
    rows=[json.loads(x) for x in arrow.column("payload_json").to_pylist()]
    need(all(type(r) is dict for r in rows) and sha(path)==entry["sha256"],"PIT_QUERY_PAYLOAD_CHANGED")
    visible,counts=row_visibility(table,rows,doc["consumer_verified_asof"],decision_date)
    return visible,dict(report,status="DATED_RAW_OBSERVATION",snapshot_sha256=entry["sha256"],
        observed_asof=ASOF,earliest_consumer_date=doc["earliest_consumer_date"],counts=counts)

def run(root,module):
    from recheck_exact_open_conflicts import daily_priority_window
    if daily_priority_window():print("FINANCIAL_PIT_DEFERRED=DAILY_PRIORITY",flush=True);return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import financial_targeted_revision_guard as G
    import apply_capital_extension_transaction as A
    from apply_financial_targeted_revisions import acquire_writer
    workspace=module/"work"/"qmt_extra";extra=E._storage(root);out=workspace/STAGE
    path=out/FILENAME;safe(path)
    need(Path(E.__file__).resolve()==module/"qmt_extra_data.py"
        and Path(G.__file__).resolve()==module/"financial_targeted_revision_guard.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,"PIT_CANONICAL_SCOPE")
    with ExitStack() as stack:
        if not acquire_writer(stack,E.LIVE.exclusive_writer):
            print("FINANCIAL_PIT_DEFERRED=WRITER_BUSY",flush=True);return 75
        if daily_priority_window():print("FINANCIAL_PIT_DEFERRED=DAILY_PRIORITY",flush=True);return 75
        manifest=G.summary(workspace);bindings=validate_transaction(out,manifest)
        verified=datetime.now(E.L.UTC8).date()
        if path.exists():
            existing=validate_contract(read(path))
            need(existing["transaction"]==bindings and existing["root"]==str(extra.resolve()),
                "PIT_EXISTING_CONTRACT_DRIFT")
            verified=iso(existing["consumer_verified_asof"])
        records=[]
        for code in sorted(manifest["stocks"]):
            if daily_priority_window():print("FINANCIAL_PIT_DEFERRED=DAILY_PRIORITY",flush=True);return 75
            d=G.receipt(workspace,manifest,code)
            need(G.read(G.activation_path(workspace,code))==G.marker(extra,code,d),"PIT_ACTIVATION_MARKER")
            for table,t in sorted(d["staged_tables"].items()):
                target=extra/"financial"/table/code/"snapshots"/t["filename"]
                need(str(target)==t["target"] and sha(target)==t["sha256"]
                    and E._financial_snapshot_file(extra,code,table,ASOF)==target,"PIT_FORMAL_SNAPSHOT")
                arrow=E._verify_financial_snapshot_file(extra,code,table,ASOF,target)
                need(arrow.num_rows==t["rows"] and sha(target)==t["sha256"],"PIT_FORMAL_ROWS")
                records.append(dict(symbol=code,table=table,observation_asof=ASOF,
                    filename=t["filename"],sha256=t["sha256"],rows=t["rows"],
                    visibility_policy="DATED_RAW_OBSERVATION" if table in SUPPORTED else "RAW_ARCHIVE_ONLY"))
        need(validate_transaction(out,manifest)==bindings,"PIT_COMMIT_DRIFT")
        if not path.exists():
            verified=datetime.now(E.L.UTC8).date()
        doc=dict(format=FORMAT,root=str(extra.resolve()),summary_sha256=SUMMARY,
            observation_asof=ASOF,consumer_verified_asof=verified.isoformat(),
            earliest_consumer_date=(verified+timedelta(days=1)).isoformat(),transaction=bindings,
            stocks=48,snapshot_count=75,rows=15994,snapshots=records,
            provider_publication_semantics_certified=False,consumer_integration_verified=False,
            trading_signal_authorized=False)
        validate_contract(doc)
        need(not daily_priority_window(),"PIT_PRIORITY_BEFORE_SEAL")
        A.atomic_new(path,E.canonical_json(doc).encode("utf-8"))
        # Query fence itself is checked against a real sealed entry. Do not log values.
        first=next(r for r in records if r["table"] in SUPPORTED)
        before,br=query(E,extra,path,sha(path),first["symbol"],first["table"],verified.isoformat())
        after,ar=query(E,extra,path,sha(path),first["symbol"],first["table"],doc["earliest_consumer_date"])
        need(not before and br["status"]=="BEFORE_CONSUMER_FENCE"
            and ar["status"]=="DATED_RAW_OBSERVATION","PIT_QUERY_FENCE_REPLAY")
        print("FINANCIAL_PIT_CONTRACT="+json.dumps(dict(status="SEALED_OBSERVATION_CONTRACT",
            contract_sha256=sha(path),contract_path=str(path),stocks=48,snapshots=75,rows=15994,
            dated_snapshot_count=62,raw_archive_only_snapshots=13,
            consumer_verified_asof=doc["consumer_verified_asof"],earliest_consumer_date=doc["earliest_consumer_date"],
            before_fence_rows=len(before),after_fence_rows=len(after),sample_query=ar["counts"],
            provider_publication_semantics_certified=False,consumer_integration_verified=False,
            formal_financial_files_written=False,qmt_cache_reads=0,qmt_download_calls=0),sort_keys=True),flush=True)
    return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    a=p.parse_args();return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
