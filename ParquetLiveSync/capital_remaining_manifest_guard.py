"""Manifest-bound finite Capital allowances, no per-stock code generation."""
from __future__ import annotations
import json,re
from pathlib import Path
import qmt_extra_data as E
import capital_extension_batch_guard as B
from capital_extension_daily_guard import require,sha,digest,counter

ASOF="2026-12-15"
STAGE="capital-remaining-screen-20261215"
SUMMARY_SHA="2ed97c8b89a40ee076aed3ed3138707fed8bbfd1c2c8d412e8b57751d1e0f196"
LEDGER_SHA="7cbba2363a0b2c1d72fea81c31f6130d32073df0c6fbdefbdf54766ccbc5317c"
FORMAT="capital_remaining_screen_v1"
CANDIDATE={"PRIVATE_CAPITAL_CANDIDATE","PRIVATE_MIXED_CANDIDATE"}
COUNTS={"BLOCKED_ADDED_DATE_EVIDENCE":31,"BLOCKED_CAPITAL_SEMANTICS":7,
    "OTHER_TABLE_CONFLICT_BLOCKED":26,"PRIVATE_CAPITAL_CANDIDATE":34,"PRIVATE_MIXED_CANDIDATE":51}
TABLE_COUNTS={"Capital":85,"HolderNum":18,"Top10FlowHolder":34,"Top10Holder":41}
ADDED={"Capital":104,"HolderNum":36,"Top10FlowHolder":391,"Top10Holder":500}

def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))

def summary(workspace):
    p=Path(workspace)/STAGE/"summary.json"
    require(sha(p)==SUMMARY_SHA,"REMAINING_GUARD_SUMMARY_PIN")
    d=read(p)
    require(d["format"]==FORMAT and d["ledger_sha256"]==LEDGER_SHA
        and d["selected"]==d["completed"]==149 and d["groups_completed"]==d["groups_total"]==15
        and d["group_capture_counts"]=={"CAPTURED":15}
        and d["status_counts"]==COUNTS and d["snapshots_by_table"]==TABLE_COUNTS
        and d["added_raw_rows_or_capital_keys"]==ADDED
        and d["private_candidate_raw_rows"]==43434 and d["allowed_missing_variants"]==288
        and set(d["groups"])=={str(i) for i in range(1,16)}
        and d["qmt_download_calls"]==0 and all(d[k] is False for k in
            ("formal_files_written","pending_modified","admission_authorized")),
        "REMAINING_GUARD_SUMMARY_SCOPE")
    return d

def group_doc(workspace,manifest,group):
    require(type(group) is int and 1<=group<=15,"REMAINING_GUARD_GROUP")
    folder=Path(workspace)/STAGE/("group-%02d"%group)
    p=folder/"summary.json"
    require(sha(p)==manifest["groups"][str(group)],"REMAINING_GUARD_GROUP_PIN")
    d=read(p);codes=d["symbols"]
    require(d["format"]==FORMAT and d["ledger_sha256"]==LEDGER_SHA
        and len(codes)==(9 if group==15 else 10) and codes==sorted(set(codes))
        and all(E.valid_code(c)==c for c in codes) and set(codes)==set(d["outcomes"]),
        "REMAINING_GUARD_GROUP_SCOPE")
    return folder,d

def receipt(folder,group,code):
    outcome=group["outcomes"][code]
    require(outcome["symbol"]==code and outcome["status"] in CANDIDATE,"REMAINING_GUARD_NOT_CANDIDATE")
    p=folder/code/"receipt.json"
    require(sha(p)==outcome["receipt_sha256"],"REMAINING_GUARD_RECEIPT_PIN")
    d=read(p);info=d["classification"];proof=info["capital_preview"]["proof"]
    require(d["format"]==FORMAT and d["symbol"]==code and d["observation_asof"]==ASOF
        and d["ledger_sha256"]==LEDGER_SHA and d["capture_receipt_sha256"]==group["capture_sha256"]
        and d["status"]==outcome["status"] and d["formal_files_written"] is False
        and d["admission_authorized"] is False and d["qmt_download_calls"]==0
        and info["conflicting_tables"]==["Capital"] and info["other_table_additions"]==outcome["other_table_additions"]
        and info["capital_preview"]==outcome["capital_preview"]
        and info["capital_preview"]["status"]=="PRIVATE_VERSION_PREVIEW_ELIGIBLE"
        and proof["removed_keys"]==proof["changed_shared_keys"]==0
        and proof["added_keys"]>0 and proof["new_keys"]==proof["old_keys"]+proof["added_keys"]
        and digest(d["policy"])==d["policy_sha256"] and digest(d["old_inventory"])==d["old_inventory_sha256"]
        and len(d["old_inventory"])==d["historical_files"]
        and len(d["policy"]["allowed_missing"])==outcome["allowed_missing_variants"]
        and d["earliest_consumer_date"]=="2026-12-16",
        "REMAINING_GUARD_RECEIPT_SCOPE")
    require(set(d["staged_tables"])=={"Capital",*info["other_table_additions"]}
        and set(d["strict_other_tables"])==set(E.FIN_TABLES)-{"Capital"}
        and {k:v["added_rows"] for k,v in d["strict_other_tables"].items() if v["added_rows"]}==info["other_table_additions"]
        and d["staged_tables"]["Capital"]["rows"]==proof["new_keys"]
        and d["capital_private_query"]["ambiguous_report_rows"]==0,
        "REMAINING_GUARD_TABLE_SCOPE")
    for table,t in d["staged_tables"].items():
        require(table in E.FIN_TABLES and re.fullmatch(r"2026-12-15-[0-9a-f]{16}\.parquet",t["filename"])
            and t["raw_archive_only"] is True and t["provider_publication_semantics_certified"] is False
            and t["earliest_observation_date"]=="2026-12-16"
            and {k:t[k] for k in ("filename","sha256","rows")}==outcome["snapshots"][table],
            "REMAINING_GUARD_SNAPSHOT_SCOPE")
    return d

def activation_path(workspace,code):
    return Path(workspace)/STAGE/"activation"/(E.valid_code(code)+".json")

def marker(extra,code,group,d):
    return dict(format="capital_remaining_activation_v1",symbol=code,root=str(extra.resolve()),
        group=group,summary_sha256=SUMMARY_SHA,policy_sha256=d["policy_sha256"],
        snapshots={t:v["sha256"] for t,v in d["staged_tables"].items()})

def validate_if_active(extra,workspace,code,asof,saved,fresh,raw_counter):
    path=activation_path(workspace,code);E._path_check(path)
    if not path.exists():return None
    try:
        require(sha(path),"REMAINING_GUARD_MARKER")
        m=read(path);g=m["group"]
        folder,doc=group_doc(workspace,summary(workspace),g)
        d=receipt(folder,doc,code)
        require(m==marker(extra,code,g,d),"REMAINING_GUARD_MARKER_SCOPE")
        old,_=B.old_history(extra,code,d,raw_counter)
        t=d["staged_tables"]["Capital"]
        target=extra/"financial"/"Capital"/code/"snapshots"/t["filename"]
        require(str(target)==t["target"] and sha(target)==t["sha256"]
            and E._financial_snapshot_file(extra,code,"Capital",ASOF)==target,"REMAINING_GUARD_ACTIVE")
        require(raw_counter(E._financial_snapshot_rows(extra,code,"Capital",ASOF))==
            counter(d["policy"]["approved_current"]),"REMAINING_GUARD_ACTIVE_ROWS")
        proof=d["classification"]["capital_preview"]["proof"]
        return B.exact_replay(d["policy"],old,saved,fresh,raw_counter,asof,proof["new_keys"],proof["added_keys"])
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
        raise ValueError("SOURCE_HISTORY_CONFLICT "+code+" table=Capital scoped_remaining_proof=REFUSED") from exc
