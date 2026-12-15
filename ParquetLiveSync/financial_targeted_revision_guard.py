"""Exact revision allowances bound to immutable 2026-12-15 evidence.

No generic shareholder type waiver. Existing and revised raw observations
remain immutable. A later changed type or lost row requires new evidence.
"""
from __future__ import annotations
import json,re
from collections import Counter
from datetime import date
from pathlib import Path
import qmt_extra_data as E
import capital_extension_batch_guard as B
from capital_extension_daily_guard import require,sha,digest,payload,counter

ASOF="2026-12-15"
LEDGER_SHA="fd3138d980f420977637d9c412416527c38cbe1c85766dbce19d40d85261a6d8"
SUMMARY_SHA="ca23656a03620cb8d207cef20389c13a8ea20fe651405ffb4a12799a20cc7121"
STAGE="financial-targeted-revision-preview-20261215"
FORMAT="financial_targeted_revision_preview_v1"
TABLES={"Capital","Top10Holder","Top10FlowHolder"}

def read(path):
    E._path_check(path)
    return json.loads(path.read_text(encoding="utf-8-sig"))

def summary(workspace):
    path=Path(workspace)/STAGE/("summary-"+LEDGER_SHA+".json")
    require(sha(path)==SUMMARY_SHA,"REVISION_GUARD_SUMMARY_PIN")
    d=read(path)
    require(d["format"]==FORMAT and d["observation_asof"]==ASOF
        and d["ledger_sha256"]==LEDGER_SHA and d["completed"]==48
        and d["kind_counts"]==d["target_counts"]=={"capital_date":40,"holder_type":8}
        and d["status_counts"]=={"PRIVATE_CAPITAL_DATE_VERSION":40,"PRIVATE_HOLDER_TYPE_REVISION":8}
        and d["snapshots_by_table"]=={"Capital":41,"HolderNum":13,"Top10FlowHolder":5,"Top10Holder":16}
        and d["candidate_raw_rows"]==15994 and len(d["stocks"])==48
        and d["qmt_cache_reads"]==d["qmt_download_calls"]==0
        and all(d[k] is False for k in ("formal_files_written","pending_modified","admission_authorized","consumer_integration_verified")),
        "REVISION_GUARD_SUMMARY_SCOPE")
    return d

def receipt(workspace,manifest,code):
    o=manifest["stocks"][code]
    require(E.valid_code(code)==code and o["symbol"]==code,"REVISION_GUARD_CODE")
    p=Path(workspace)/STAGE/code/"receipt.json"
    require(sha(p)==o["receipt_sha256"],"REVISION_GUARD_RECEIPT_PIN")
    d=read(p)
    require(d["format"]==FORMAT and d["symbol"]==code and d["kind"]==o["kind"]
        and d["observation_asof"]==ASOF and d["report"]["status"]==o["status"]
        and digest(d["old_inventory"])==d["old_inventory_sha256"]
        and len(d["old_inventory"])==o["historical_files"]
        and digest(d["policies"])==d["policy_sha256"]
        and all(d[k] is False for k in ("formal_files_written","admission_authorized","consumer_integration_verified")),
        "REVISION_GUARD_RECEIPT_SCOPE")
    expected={"Capital"} if d["kind"]=="capital_date" else {"Top10Holder","Top10FlowHolder"}
    require(bool(d["policies"]) and set(d["policies"])<=expected
        and set(d["strict_other_tables"])==set(E.FIN_TABLES)-set(d["policies"])
        and set(d["staged_tables"])==set(o["snapshots"])
        and set(d["policies"])<=set(d["staged_tables"]),"REVISION_GUARD_TABLE_SCOPE")
    for table,t in d["staged_tables"].items():
        require(table in E.FIN_TABLES and re.fullmatch(r"2026-12-15-[0-9a-f]{16}\.parquet",t["filename"])
            and t["raw_archive_only"] is True and t["provider_publication_semantics_certified"] is False
            and t["earliest_observation_date"]=="2026-12-16"
            and {k:t[k] for k in ("filename","sha256","rows")}==o["snapshots"][table],"REVISION_GUARD_SNAPSHOT")
    return d

def activation_path(workspace,code):
    return Path(workspace)/STAGE/"activation"/(E.valid_code(code)+".json")

def marker(extra,code,d):
    return dict(format="financial_targeted_revision_activation_v1",symbol=code,root=str(extra.resolve()),
        summary_sha256=SUMMARY_SHA,policy_sha256=d["policy_sha256"],
        snapshots={t:v["sha256"] for t,v in d["staged_tables"].items()})

def historical_union(extra,code,table,inventory,raw_counter):
    prefix=Path("financial")/table/code;days=set()
    for name,expected in inventory.items():
        rel=Path(name)
        require(not rel.is_absolute() and ".." not in rel.parts,"REVISION_GUARD_HISTORY_PATH")
        if rel.parts[:3]!=prefix.parts:continue
        require(sha(extra/rel)==expected,"REVISION_GUARD_HISTORY_SHA")
        if rel.parent.name=="snapshots":
            require(re.fullmatch(r"\d{4}-\d{2}-\d{2}-[0-9a-f]{16}\.parquet",rel.name),"REVISION_GUARD_HISTORY_NAME")
            days.add(rel.name[:10])
    require(all(date.fromisoformat(day)<=date.fromisoformat(ASOF) for day in days),"REVISION_GUARD_HISTORY_DATE")
    result=Counter()
    for day in sorted(days):
        path=E._financial_snapshot_file(extra,code,table,day)
        require(path is not None and str(path.relative_to(extra)) in inventory,"REVISION_GUARD_HISTORY_SELECTION")
        result|=raw_counter(E._financial_snapshot_rows(extra,code,table,day))
    return max(days) if days else None,result

def type_projection(raw):
    obj=json.loads(raw)
    require("type" in obj,"REVISION_TYPE_FIELD")
    return E.canonical_json({k:v for k,v in obj.items() if k!="type"})

def holder_replay(policy,old,approved,saved,current,asof):
    require(policy["format"]=="holder_type_revision_private_v1"
        and policy["semantic_equivalence_certified"] is False and policy["admission_authorized"] is False
        and digest(payload(old))==policy["old_union_sha256"]
        and digest(payload(approved))==policy["current_sha256"],"REVISION_TYPE_POLICY")
    allowed=Counter();new=Counter();projections=set()
    for pair in policy["exact_pairs"]:
        require(isinstance(pair,list) and len(pair)==2 and all(isinstance(x,str) for x in pair),"REVISION_TYPE_PAIR")
        a,b=pair;key=type_projection(a)
        require(a!=b and key==type_projection(b) and key not in projections
            and E.canonical_json(json.loads(a)["type"])!=E.canonical_json(json.loads(b)["type"]),
            "REVISION_TYPE_PROJECTION")
        require(old[a]==1 and approved[b]==1,"REVISION_TYPE_MULTIPLICITY")
        allowed[a]+=1;new[b]+=1;projections.add(key)
    require(bool(allowed) and len(allowed)==policy["pair_count"] and allowed==old-approved
        and not(new-(approved-old)) and sum((approved-old).values())-len(new)==policy["extra_raw_rows"],
        "REVISION_TYPE_EXACT_SCOPE")
    require(date.fromisoformat(asof)>=date.fromisoformat(ASOF)
        and not ((old|approved)-saved) and not (approved-current)
        and not ((saved-current)-allowed),"REVISION_TYPE_UNAPPROVED_LOSS")
    require(asof!=ASOF or current==approved,"REVISION_TYPE_SAME_DAY")
    # Freeze the approved multiset at each paired projection, even when an
    # old superseded type reappears (it is already in saved, so testing only
    # current-saved would miss that ambiguity).
    def affected(rows):
        return Counter({raw:n for raw,n in rows.items()
            if "type" in json.loads(raw) and type_projection(raw) in projections})
    require(affected(current)==affected(approved),"REVISION_TYPE_NEW_VARIANT")
    return dict(finite_revision_verified=True,revision_kind="holder_type",
        historical_variant_differences=sum((saved-current).values()),semantic_equivalence_certified=False)

def validate_if_active(extra,workspace,code,table,asof,saved,fresh,raw_counter):
    if table not in TABLES:return None
    path=activation_path(workspace,code);E._path_check(path)
    if not path.exists():return None
    try:
        d=receipt(workspace,summary(workspace),code)
        require(read(path)==marker(extra,code,d),"REVISION_GUARD_MARKER")
        if table not in d["policies"]:return None
        t=d["staged_tables"][table]
        target=extra/"financial"/table/code/"snapshots"/t["filename"]
        require(str(target)==t["target"] and sha(target)==t["sha256"]
            and E._financial_snapshot_file(extra,code,table,ASOF)==target,"REVISION_GUARD_ACTIVE")
        approved=raw_counter(E._financial_snapshot_rows(extra,code,table,ASOF))
        day,old=historical_union(extra,code,table,d["old_inventory"],raw_counter)
        require(day is not None and day<ASOF,"REVISION_GUARD_PRIOR_DATE")
        policy=d["policies"][table]
        if table=="Capital":
            require(approved==counter(policy["approved_current"]),"REVISION_GUARD_APPROVED_ROWS")
            proof=d["report"]["proof"]
            result=B.exact_replay(policy,old,saved,fresh,raw_counter,asof,proof["new_keys"],proof["added_keys"])
            return dict(finite_revision_verified=True,revision_kind="capital_date",
                historical_variant_differences=result["m_quarter_differences"],semantic_equivalence_certified=False)
        return holder_replay(policy,old,approved,saved,raw_counter(fresh),asof)
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
        raise ValueError("SOURCE_HISTORY_CONFLICT "+code+" table="+table+" scoped_revision_proof=REFUSED") from exc
