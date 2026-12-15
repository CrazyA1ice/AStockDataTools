#!/usr/bin/env python3
"""Stage the exact 002188 Capital extension and exercise a private PIT reader.

No production activation, financial pending release, SDK read or download.
The allowance is a finite set of exact raw historical variants, not a global
m_quarter exemption. Future observations must retain the approved raw rows.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date,timedelta
import json
from pathlib import Path
import re,sys

import financial_conflict_offline_preview as O
import financial_conflict_evidence_pilot as F
from recheck_exact_open_conflicts import daily_priority_window

FORMAT="capital_extension_transaction_private_v1"
PREVIEW_SHA="ccbfa8c149c12412bb6553a34577c543aaf8d0f383b4a1186c12fe0b0ef25795"
CANDIDATE="2026-12-15-63e7bfd8beb3518f.parquet"
CANDIDATE_SHA="680bf06dc9825ded56197c884af05a06ee39772e836dc69a53a03f93948efca2"
INVENTORY_SHA="ad7413b19295b6d839f7b8bb284279f81462528a17fd5ce2807253615c264c03"
SOURCE_SHA="b6e52f74aeb34e0a7e8137ad6558ca4d60b3170a6ba4e42383810987bfd3c00d"
require=F.require

def counter_payload(counter):
    return [[r,n] for r,n in sorted(counter.items())]

def counter_from_payload(payload):
    require(isinstance(payload,list),"EXTENSION_ALLOWANCE_FORMAT")
    c=Counter()
    for item in payload:
        require(isinstance(item,list) and len(item)==2 and isinstance(item[0],str)
            and type(item[1]) is int and item[1]==1 and item[0] not in c,
            "EXTENSION_ALLOWANCE_VARIANT")
        c[item[0]]=item[1]
    return c

def typed_key(row):
    return json.dumps(row["m_timetag"],ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)

def date_valid(row,asof):
    report=O.provider_date(row.get("m_timetag"));ann=O.provider_date(row.get("m_anntime"))
    return report is not None and ann is not None and report<=ann<=date.fromisoformat(asof)

def prepare_allowance(saved,fresh,raw_counter,asof):
    """Only exact missing old raw variants may be excused by this private rule."""
    proof=O.extension_preview(saved,fresh,asof)
    require(proof["status"]=="PRIVATE_VERSION_PREVIEW_ELIGIBLE","EXTENSION_PROOF")
    current=raw_counter(fresh)
    missing=saved-current
    require(bool(missing) and all(n==1 for n in missing.values())
        and all(n==1 for n in current.values()),"EXTENSION_RAW_MULTIPLICITY")
    # extension_preview already proved a unique typed key and identical
    # business/date projection for every old variant. Bind EXACT raw bytes.
    return dict(format="capital_exact_raw_allowance_v1",
        approved_asof=asof,approved_current=counter_payload(current),
        allowed_missing=counter_payload(missing),
        old_union_sha256=O.digest(counter_payload(saved)),
        current_sha256=O.digest(counter_payload(current)),
        allowed_missing_sha256=O.digest(counter_payload(missing)),
        active=False,admission_authorized=False)

def replay_allowance(policy,saved,fresh,raw_counter,asof):
    """Pure rehearsal of a future strict superset with finite old exceptions.

    Refuse even one previously unapproved missing raw variant. Approved
    current rows must all remain; a new report key can only be a well-formed
    genuine addition with a valid calendar/announcement-date bound.
    This function never authorizes production admission.
    """
    require(policy.get("format")=="capital_exact_raw_allowance_v1"
        and policy.get("active") is False and policy.get("admission_authorized") is False,
        "EXTENSION_POLICY_STATE")
    approved=counter_from_payload(policy["approved_current"])
    allowed=counter_from_payload(policy["allowed_missing"])
    require(O.digest(counter_payload(approved))==policy["current_sha256"]
        and O.digest(counter_payload(allowed))==policy["allowed_missing_sha256"],
        "EXTENSION_POLICY_DIGEST")
    require(date.fromisoformat(asof)>=date.fromisoformat(policy["approved_asof"]),
        "EXTENSION_OBSERVATION_ORDER")
    require(isinstance(saved,Counter) and all(type(n) is int and n==1 for n in saved.values())
        and not (allowed-saved),"EXTENSION_HISTORY_SCOPE")
    baseline=saved|approved
    current=raw_counter(fresh)
    require(all(n==1 for n in current.values()),"EXTENSION_CURRENT_MULTIPLICITY")
    require(not (approved-current),"EXTENSION_APPROVED_RAW_ROW_MISSING")
    require(not ((baseline-current)-allowed),"EXTENSION_UNAPPROVED_RAW_HISTORY_LOSS")
    known_keys={typed_key(json.loads(r)) for r in baseline}
    # Check typed and calendar-date duplicates. Date aliases are not
    # interchangeable report keys and may not create duplicate observations.
    seen=set();calendar=set()
    for row in fresh:
        key=typed_key(row);d=O.provider_date(row.get("m_timetag"))
        require(key not in seen and (d is None or d not in calendar),"EXTENSION_DUPLICATE_REPORT_KEY")
        seen.add(key)
        if d is not None:calendar.add(d)
        if key not in known_keys:require(date_valid(row,asof),"EXTENSION_NEW_DATE_UNVERIFIED")
    # A different raw row at a known key cannot pass unless it is already
    # part of the sealed historical union; unique keys forbid alternatives
    # to any approved current row.
    for raw in current-baseline:
        row=json.loads(raw)
        require(typed_key(row) not in known_keys,"EXTENSION_NEW_VARIANT_AT_OLD_KEY")
    return dict(status="EXACT_ALLOWANCE_REPLAY_PASS",missing_old_variants=sum((baseline-current).values()),
        strict_new_rows=sum((current-baseline).values()),admission_authorized=False)

def select_version(versions,decision_date):
    """End-of-day observation becomes visible only on a later calendar day."""
    cutoff=date.fromisoformat(decision_date)
    dates=[date.fromisoformat(v["asof"]) for v in versions]
    require(len(dates)==len(set(dates)),"PIT_DUPLICATE_OBSERVATION")
    eligible=[v for v in versions if date.fromisoformat(v["asof"])<cutoff]
    return max(eligible,key=lambda v:v["asof"]) if eligible else None

def consumer_rows(rows,observed_asof):
    """Exclude uncertain dates and ALL ambiguous calendar report keys."""
    valid=[];bad=0;keys=Counter()
    for r in rows:
        if not date_valid(r,observed_asof):
            bad+=1;continue
        d=O.provider_date(r["m_timetag"])
        keys[d]+=1;valid.append((d,r))
    duplicate=sum(1 for d,r in valid if keys[d]>1)
    accepted=[r for d,r in valid if keys[d]==1]
    return accepted,dict(raw_rows=len(rows),visible_rows=len(accepted),
        date_unverified_or_future_rows=bad,ambiguous_report_rows=duplicate)

def load_selected(E,extra,workspace,version):
    """Read only the manifest-pinned file, not today's mutable active pointer."""
    asof=version["asof"];name=version["filename"]
    require(re.fullmatch(re.escape(asof)+r"-[0-9a-f]{16}\.parquet",name) is not None,
        "PIT_VERSION_NAME")
    if version["kind"]=="HISTORICAL":
        path=extra/"financial"/"Capital"/O.TARGET/"snapshots"/name
    elif version["kind"]=="PRIVATE_CANDIDATE":
        require(asof==O.ASOF and name==CANDIDATE and version["sha256"]==CANDIDATE_SHA,"PIT_CANDIDATE_PIN")
        path=workspace/"financial-conflict-offline-preview-20261215"/name
    else:raise ValueError("PIT_VERSION_KIND")
    E._path_check(path)
    require(E.L.hash_file(path)==version["sha256"],"PIT_VERSION_SHA")
    arrow=E._read_closed_parquet(path)
    require(arrow.schema==E.RAW_SCHEMA and arrow.num_rows==version["rows"],"PIT_VERSION_SCHEMA")
    require(all(r["asof"]==asof and r["symbol"]==O.TARGET and r["item"]=="Capital"
        and r["index"]==i for i,r in enumerate(arrow.to_pylist())),"PIT_VERSION_IDENTITY")
    require(E._snapshot_path(extra,"financial/Capital/"+O.TARGET,asof,arrow).name==name,
        "PIT_VERSION_CONTENT_NAME")
    rows=[json.loads(x) for x in arrow.column("payload_json").to_pylist()]
    require(E.L.hash_file(path)==version["sha256"],"PIT_VERSION_CHANGED")
    return rows

def query_private(E,extra,workspace,versions,decision_date):
    """Private callable reader: return raw values and counts with provenance."""
    version=select_version(versions,decision_date)
    if version is None:return [],dict(status="NO_OBSERVED_SNAPSHOT",decision_date=decision_date)
    rows=load_selected(E,extra,workspace,version)
    usable,counts=consumer_rows(rows,version["asof"])
    return usable,dict(status="PRIVATE_OBSERVATION_ONLY",decision_date=decision_date,
        observed_asof=version["asof"],kind=version["kind"],snapshot_sha256=version["sha256"],
        **counts,provider_publication_semantics_certified=False,
        production_admission_authorized=False)

def run(root,module):
    if daily_priority_window():return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and E.WORK.resolve()==workspace,"EXTENSION_PRODUCTION_SCOPE")
    ledger=workspace/"financial-cache-progress.json"
    preview_dir=workspace/"financial-conflict-offline-preview-20261215"
    source_dir=workspace/"financial-conflict-pilot-20261215"
    out=workspace/"capital-extension-stage-20261215"
    for p in (ledger,preview_dir,source_dir,out):E._path_check(p)
    with E.LIVE.exclusive_writer():
        require(F.sha(ledger)==F.LEDGER_SHA,"EXTENSION_LEDGER_PIN")
        state=json.loads(ledger.read_text(encoding="utf-8-sig"))
        require(state.get("root")==str(extra.resolve()) and O.TARGET in F.selection(state),
            "EXTENSION_LEDGER_SCOPE")
        manifest=preview_dir/"receipt.json"
        require(F.sha(manifest)==PREVIEW_SHA,"EXTENSION_PREVIEW_PIN")
        p=json.loads(manifest.read_text(encoding="utf-8"))
        require(p.get("format")==O.FORMAT and p.get("target")==O.TARGET
            and p.get("candidate_filename")==CANDIDATE and p.get("candidate_sha256")==CANDIDATE_SHA
            and p.get("source_sha256")==SOURCE_SHA and p.get("ledger_sha256")==F.LEDGER_SHA
            and p.get("admission_authorized") is False and p.get("formal_files_written") is False
            and p.get("target_preview",{}).get("status")=="PRIVATE_VERSION_PREVIEW_ELIGIBLE",
            "EXTENSION_PREVIEW_SCOPE")
        inventory=O.old_inventory(E,extra,O.TARGET,E.FIN_TABLES)
        require(len(inventory)==20 and O.digest(inventory)==INVENTORY_SHA,"EXTENSION_OLD_INVENTORY_PIN")
        rec,fresh=O.read_evidence(source_dir,O.TARGET,E.FIN_TABLES)
        require(rec["source_sha256"]==SOURCE_SHA,"EXTENSION_SOURCE_PIN")
        results=F.compare(I,E,extra,O.TARGET,fresh)
        require(results==rec["tables"] and [k for k,v in results.items() if v["removed_or_revised"]]==["Capital"],
            "EXTENSION_NINE_TABLE_REPLAY")
        _,saved=I._prior_rows(extra,O.TARGET,"Capital")
        policy=prepare_allowance(saved,fresh["Capital"],I._rows,O.ASOF)
        rehearsal=replay_allowance(policy,saved,fresh["Capital"],I._rows,O.ASOF)
        candidate=preview_dir/CANDIDATE
        require(E.L.hash_file(candidate)==CANDIDATE_SHA,"EXTENSION_CANDIDATE_PIN")
        expected=E.snapshot_table(O.ASOF,O.TARGET,"Capital",fresh["Capital"])
        require(E._read_closed_parquet(candidate).equals(expected,check_metadata=False)
            and expected.num_rows==109,"EXTENSION_CANDIDATE_VALUES")
        # Build an immutable list of selected historical observations.
        folder=extra/"financial"/"Capital"/O.TARGET/"snapshots"
        dates=sorted({path.name[:10] for path in folder.glob("*.parquet")})
        versions=[]
        for asof in dates:
            require(date.fromisoformat(asof)<date.fromisoformat(O.ASOF),"EXTENSION_PRIOR_OBSERVATION")
            path=E._financial_snapshot_file(extra,O.TARGET,"Capital",asof)
            require(path is not None,"EXTENSION_MISSING_SELECTED_VERSION")
            arrow=E._verify_financial_snapshot_file(extra,O.TARGET,"Capital",asof,path)
            versions.append(dict(kind="HISTORICAL",asof=asof,filename=path.name,
                sha256=E.L.hash_file(path),rows=arrow.num_rows))
        require(bool(versions),"EXTENSION_NO_HISTORY")
        versions.append(dict(kind="PRIVATE_CANDIDATE",asof=O.ASOF,filename=CANDIDATE,
            sha256=CANDIDATE_SHA,rows=109))
        queries={}
        for day in ("2026-12-14","2026-12-15","2026-12-16"):
            _,queries[day]=query_private(E,extra,workspace,versions,day)
        require(all(queries[d].get("kind")!="PRIVATE_CANDIDATE" for d in ("2026-12-14","2026-12-15"))
            and queries["2026-12-16"]["kind"]=="PRIVATE_CANDIDATE","EXTENSION_PIT_FENCE")
        # Other tables may have strict additions. Report actions rather than
        # hiding them behind a Capital-only transaction or releasing pending.
        other={}
        for table in E.FIN_TABLES:
            if table=="Capital":continue
            old,prior=I._prior_rows(extra,O.TARGET,table);prior=prior or Counter()
            cur=I._rows(fresh[table])
            require(not(prior-cur),"EXTENSION_OTHER_TABLE_HISTORY_LOSS")
            require(old is None or old<=O.ASOF,"EXTENSION_OTHER_TABLE_FUTURE_BASELINE")
            other[table]=dict(action="STRICT_ADDITIONS_REQUIRE_SEPARATE_STAGE" if cur-prior
                else "UNCHANGED_OR_NO_SOURCE_RECORDS",added_rows=sum((cur-prior).values()))
        target=extra/"financial"/"Capital"/O.TARGET/"snapshots"/CANDIDATE
        pin=E._financial_active_path(extra,O.TARGET,"Capital",O.ASOF)
        E._path_check(target);E._path_check(pin)
        require(not target.exists() and not pin.exists()
            and E._financial_snapshot_file(extra,O.TARGET,"Capital",O.ASOF) is None,
            "EXTENSION_TARGET_ALREADY_EXISTS")
        require(F.sha(ledger)==F.LEDGER_SHA and F.sha(manifest)==PREVIEW_SHA
            and E.L.hash_file(candidate)==CANDIDATE_SHA
            and O.old_inventory(E,extra,O.TARGET,E.FIN_TABLES)==inventory,"EXTENSION_FINAL_DRIFT")
        require(not daily_priority_window(),"DAILY_UPDATE_PRIORITY_WINDOW")
        out.mkdir(exist_ok=True)
        doc=dict(format=FORMAT,status="PREPARED_PRIVATE_NOT_APPLIED",symbol=O.TARGET,
            asof=O.ASOF,ledger_sha256=F.LEDGER_SHA,preview_sha256=PREVIEW_SHA,
            source_sha256=SOURCE_SHA,old_inventory_sha256=INVENTORY_SHA,
            old_inventory=inventory,versions=versions,policy=policy,
            replay=rehearsal,other_table_actions=other,private_query_checks=queries,
            proposed_snapshot=str(target),proposed_active_pin=str(pin),
            candidate_sha256=CANDIDATE_SHA,earliest_consumer_date="2026-12-16",
            qmt_cache_reads=0,qmt_download_calls=0,formal_files_written=False,
            pending_modified=False,policy_installed=False,admission_authorized=False,
            consumer_integration_verified=False)
        journal=out/"journal.json";E._path_check(journal)
        if journal.exists():require(json.loads(journal.read_text(encoding="utf-8"))==doc,
            "EXTENSION_EXISTING_STAGE_CHANGED")
        else:F.write_new(journal,doc)
        # Do not print private raw variants from the finite allowance.
        public={k:v for k,v in doc.items() if k not in ("old_inventory","versions","policy")}
        public.update(journal_sha256=F.sha(journal),journal_path=str(journal),
            historical_versions=len(versions)-1,allowed_missing_variants=len(policy["allowed_missing"]),
            policy_sha256=O.digest(policy))
        print("CAPITAL_EXTENSION_STAGE="+json.dumps(public,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--module",type=Path,required=True)
    a=p.parse_args();return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
