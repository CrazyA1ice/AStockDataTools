"""Exact committed mixed-table Capital policy; no shareholder-field waiver."""
from __future__ import annotations
import json
from pathlib import Path
import qmt_extra_data as E
import capital_extension_batch_guard as B
from capital_extension_daily_guard import require,digest,sha,counter

ASOF="2026-12-15"
STAGE="capital-mixed-table-stage-20261215"
JOURNAL_SHA="5fbf1f77dbdf9c8b74e85c9d8f9973deec9684196d860d44a895118ce392366a"
LEDGER_SHA="2b5d663f92b0cbdb34a98d75f56d774fe47db3d16654c458a36d0cee9baee13d"
POST_SHA="7cbba2363a0b2c1d72fea81c31f6130d32073df0c6fbdefbdf54766ccbc5317c"
PINS={
    "002367.SZ":(1,"fb4f20b18c5ad4a49643e01a314f84a36846c7aa9cfc8610acd750da3cb1bead",109,1,{"Top10Holder":15}),
    "300005.SZ":(1,"dd672bae761800ee834180fd42f717e4e8b435fc65cc62e39323b0f968c8ffe2",123,1,{"HolderNum":1}),
    "300044.SZ":(1,"7191c763cab080326e03767dadfa6fc7640611ed8783bbeb511851be8599283b",145,1,{"HolderNum":2}),
    "301004.SZ":(1,"8a193a69a777ee97bb937810ee3f26816256e0b34fae050cc89bc9cc156202b8",49,2,{"Top10Holder":10}),
    "600033.SH":(1,"2ffe5915d5ba4d345d321032b79f950a136fa32509f545052b8af0bb29d721a8",118,1,{"HolderNum":1}),
    "301023.SZ":(2,"bc14c8a785cd1b9ea4f6cf0adddbfcfedb5625f1e9a52779234b7c1ddc9ce3d2",55,1,{"HolderNum":1}),
    "600106.SH":(2,"751f44357a783417adc1dc3e21dd5d8ae0391d8712a2450d2fd8204a16008e4b",138,1,{"Top10Holder":10}),
    "002460.SZ":(3,"3ddabf918b32fca1868ec9503b7bebf0186a85e392b80e8b9912b7acca41e684",165,1,{"HolderNum":1,"Top10FlowHolder":10,"Top10Holder":11}),
    "002471.SZ":(3,"16b886fb51ebc738cb54f6a9c779980186a591aec62531eda7a75d1ef8f320cd",107,1,{"Top10Holder":16}),
    "300119.SZ":(3,"af9c1eae55968acf9a1628bf4f679bf72de2964c43022a9316c35f42425ed994",113,1,{"HolderNum":2}),
    "301026.SZ":(3,"358ad3d4c05f2b7fd9cd2a4d51032c5c49627a382265b396d025b41f8932f7e1",42,1,{"Top10FlowHolder":10,"Top10Holder":10}),
    "600160.SH":(3,"26e5c33cdf85c5475192ed529dd7615ef2e698734d468db1583a7d814d7a81c2",143,2,{"HolderNum":1}),
    "301035.SZ":(4,"6b4203d22f0d66d95fa6c7490f8c6920ed103d84cf956e74fedb3ec2747a6951",37,1,{"Top10FlowHolder":10,"Top10Holder":10}),
    "600187.SH":(4,"0f5c780a48b8a1d645484a0bd054a59e3fbb16017ad21b776c7942c37b89bfca",132,1,{"Top10Holder":8}),
}

def read_journal(workspace):
    path=Path(workspace)/STAGE/"journal.json"
    require(sha(path)==JOURNAL_SHA,"MIXED_GUARD_JOURNAL_PIN")
    d=json.loads(path.read_text(encoding="utf-8"))
    require(d["format"]=="capital_mixed_table_stage_v1" and d["status"]=="PREPARED_PRIVATE_NOT_APPLIED"
        and d["asof"]==ASOF and d["ledger_sha256"]==LEDGER_SHA
        and d["post_ledger_semantic_sha256"]==POST_SHA and set(d["plans"])==set(PINS)
        and d["stocks"]==14 and d["snapshots"]==32 and d["total_candidate_raw_rows"]==8738
        and d["capital_rows"]==1476 and d["capital_added_keys"]==16
        and d["allowed_missing_variants"]==37 and d["historical_files"]==264
        and d["pending_before"]==396 and d["pending_after_proposed"]==382
        and d["other_added_raw_rows"]=={"HolderNum":9,"Top10FlowHolder":30,"Top10Holder":90}
        and all(d[k] is False for k in ("formal_files_written","admission_authorized","policy_installed","pending_modified")),
        "MIXED_GUARD_JOURNAL_SCOPE")
    return d

def plan_scope(code,p):
    group,receipt,n,k,expected=PINS[code]
    require(p["symbol"]==code and p["group"]==group and p["receipt_sha256"]==receipt
        and p["capital_added_keys"]==k and p["staged_tables"]["Capital"]["rows"]==n
        and set(p["staged_tables"])=={"Capital",*expected}
        and {t:r["added_rows"] for t,r in p["strict_other_tables"].items() if r["added_rows"]}==expected
        and digest(p["policy"])==p["policy_sha256"]
        and digest(p["old_inventory"])==p["old_inventory_sha256"]
        and p["admission_authorized"] is False,"MIXED_GUARD_PLAN_SCOPE")
    for t in p["staged_tables"].values():
        require(t["raw_archive_only"] is True and t["provider_publication_semantics_certified"] is False
            and t["earliest_observation_date"]=="2026-12-16","MIXED_GUARD_ARCHIVE_SCOPE")
    return n,k

def activation_path(workspace,code):
    return Path(workspace)/STAGE/"activation"/(code+".json")

def marker(extra,code,p):
    return dict(format="capital_mixed_activation_v1",symbol=code,root=str(extra.resolve()),
        journal_sha256=JOURNAL_SHA,policy_sha256=p["policy_sha256"],
        snapshots={t:v["sha256"] for t,v in p["staged_tables"].items()})

def validate_if_active(extra,workspace,code,asof,saved,fresh,raw_counter):
    if code not in PINS:return None
    path=activation_path(workspace,code);E._path_check(path)
    if not path.exists():return None
    try:
        p=read_journal(workspace)["plans"][code];n,k=plan_scope(code,p)
        require(sha(path) and json.loads(path.read_text(encoding="utf-8"))==marker(extra,code,p),
            "MIXED_GUARD_MARKER")
        old,versions=B.old_history(extra,code,p,raw_counter)
        require(versions==p["old_capital_versions"],"MIXED_GUARD_HISTORY")
        t=p["staged_tables"]["Capital"]
        target=extra/"financial"/"Capital"/code/"snapshots"/t["filename"]
        require(str(target)==t["target"] and sha(target)==t["sha256"]
            and E._financial_snapshot_file(extra,code,"Capital",ASOF)==target,
            "MIXED_GUARD_ACTIVE_CAPITAL")
        require(raw_counter(E._financial_snapshot_rows(extra,code,"Capital",ASOF))==
            counter(p["policy"]["approved_current"]),"MIXED_GUARD_ACTIVE_ROWS")
        return B.exact_replay(p["policy"],old,saved,fresh,raw_counter,asof,n,k)
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
        raise ValueError("SOURCE_HISTORY_CONFLICT "+code+" table=Capital scoped_mixed_extension_proof=REFUSED") from exc
