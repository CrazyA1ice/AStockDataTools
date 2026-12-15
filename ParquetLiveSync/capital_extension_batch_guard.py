"""Finite per-security Capital allowance for the ten sealed group candidates.

Receipt SHA pins are immutable; activation is separate. No SDK, no writes.
This module deliberately leaves the earlier 002188 single-stock guard alone.
"""
from __future__ import annotations
import json,re
from collections import Counter
from datetime import date
from pathlib import Path
import qmt_extra_data as E
from capital_extension_daily_guard import require,digest,sha,key,calendar,payload,counter

ASOF="2026-12-15"
LEDGER_SHA="8c7b837e3010266034801942e1179f63ac0568109212b5560d10b410a6a1e6f8"
SCREEN="capital-extension-grouped-screen-20261215"
STAGE="capital-extension-batch-stage-20261215"
FORMAT="capital_extension_batch_activation_v1"
PINS={
    "002278.SZ":(1,"1c5cf2b0a8b2f1c6c7a39ff83761b437c53158d742b724eefd3695212ac07733","1f31abe1c33076506facaa69fe36d78edd8d22466660462ac4093be3755e16ad",104,1),
    "003028.SZ":(1,"c3061405e728c93c5ab4c0c55854bb0e69ea4582296962e9ebc08186d983b775","e3869d0883a19bfe1e2c1d8d34ce20cc3ac34dcf2cefef9bdf0e2a0ac84b6c2a",50,2),
    "003036.SZ":(1,"c2a35b4aa4a7703c1cd60f001a9bf13fa8a3fa6336fbf27f82994409ffb574b7","0c9c8dfa68b5cb8794f718e55edb8ff33e79ec6ae497015d7726c0bae1229c43",35,1),
    "002432.SZ":(2,"d842339e48a6cc9c40704523806bdba88a0d68f93d17b5d60bf9f409a9d2bb9c","58fd5f634e9b8a83194d7c8b382c7eec68543318833b001ca280292f75eeb1f0",119,1),
    "301021.SZ":(2,"05840996158ef1328db01130f6e215c329c68d7faa0da4233f94592e975d3d91","79eefc8936e9cf56fbcaca741eb996191510454f1158d5e9e7a348c24982ad62",50,1),
    "600109.SH":(2,"321c6993fbfdc8f29b5184f25c2d010fdaee60815c6410752212e319286c2b3a","1a8558f6eb1d61ce22a913957bd92153ea2a5b52089213ba9b373dff96a129cf",145,1),
    "002468.SZ":(3,"ec4f6e34dec97d48c56f5e1dce24db3fe298c81b85fea027a5b60014c0b668b0","03b56e0d88c83cdbaeadc227dc88cb5859393cf81a8808033cd9c48149f55a5e",92,2),
    "300109.SZ":(3,"a54d0632cf6696a05df4827a99246a7ef75101b9dd4f5da5092959d44ec532f5","3e8aca4294d5e524d003557a819834826eb18cc549f7331bd1aa53375eb8f9ba",149,1),
    "002517.SZ":(4,"ae4dc5ae7492b079223be7f94a95c0775cc3fe89ac1b631ba230235225d73fd7","950fe1950ef0de476d18ee8220e145d3c23ee6a0f93b77a0d294b1380e296bf8",139,1),
    "301066.SZ":(4,"b9df0768474608c2a7170e0438b309177248a5385f394c81b1610b8d7219089a","71e7ec5632edd313ad1e7f1bb6244a41bfefb0054411b97291403db02f6314b0",39,2),
}

def read_receipt(workspace,code):
    group,receipt_sha,candidate_sha,n,added=PINS[code]
    folder=Path(workspace)/SCREEN/("group-%02d"%group)/code
    path=folder/"receipt.json"
    require(sha(path)==receipt_sha,"BATCH_CAPITAL_RECEIPT_PIN")
    d=json.loads(path.read_text(encoding="utf-8"))
    info=d["classification"];proof=info["capital_preview"]["proof"]
    require(d["format"]=="capital_extension_grouped_screen_v1"
        and d["symbol"]==code and d["observation_asof"]==ASOF
        and d["ledger_sha256"]==LEDGER_SHA and d["candidate_sha256"]==candidate_sha
        and d["formal_files_written"] is False and d["admission_authorized"] is False
        and info["status"]=="PRIVATE_EXTENSION_CANDIDATE"
        and info["conflicting_tables"]==["Capital"] and info["other_table_additions"]=={}
        and info["capital_preview"]["status"]=="PRIVATE_VERSION_PREVIEW_ELIGIBLE"
        and proof["new_keys"]==n and proof["old_keys"]==n-added
        and proof["added_keys"]==added and proof["removed_keys"]==0
        and proof["changed_shared_keys"]==0
        and d["earliest_consumer_date"]=="2026-12-16"
        and digest(d["policy"])==d["policy_sha256"]
        and digest(d["old_inventory"])==d["old_inventory_sha256"]
        and len(d["old_inventory"])==d["historical_files"],
        "BATCH_CAPITAL_RECEIPT_SCOPE")
    require(re.fullmatch(re.escape(ASOF)+r"-[0-9a-f]{16}\.parquet",d["candidate_filename"]) is not None,
        "BATCH_CAPITAL_FILENAME")
    return folder,d

def old_history(extra,code,d,raw_counter):
    prefix=Path("financial")/"Capital"/code
    days=set()
    for name,expected in d["old_inventory"].items():
        rel=Path(name)
        require(not rel.is_absolute() and ".." not in rel.parts,"BATCH_CAPITAL_OLD_PATH")
        if rel.parts[:3]!=prefix.parts:continue
        require(sha(extra/rel)==expected,"BATCH_CAPITAL_OLD_FILE_CHANGED")
        if rel.parent.name=="snapshots":
            require(re.fullmatch(r"\d{4}-\d{2}-\d{2}-[0-9a-f]{16}\.parquet",rel.name) is not None,
                "BATCH_CAPITAL_OLD_NAME")
            days.add(rel.name[:10])
    require(bool(days) and all(date.fromisoformat(x)<date.fromisoformat(ASOF) for x in days),
        "BATCH_CAPITAL_OLD_DATES")
    old=Counter();versions=[]
    for day in sorted(days):
        path=E._financial_snapshot_file(extra,code,"Capital",day)
        require(path is not None and str(path.relative_to(extra)) in d["old_inventory"],
            "BATCH_CAPITAL_HISTORY_SELECTION")
        rows=E._financial_snapshot_rows(extra,code,"Capital",day)
        old|=raw_counter(rows)
        versions.append(dict(asof=day,filename=path.name,sha256=sha(path),rows=len(rows)))
    require(digest(payload(old))==d["policy"]["old_union_sha256"],"BATCH_CAPITAL_OLD_UNION")
    return old,versions

def exact_replay(policy,old,saved,fresh,raw_counter,asof,n,added):
    require(policy.get("format")=="capital_exact_raw_allowance_v1"
        and policy.get("approved_asof")==ASOF and policy.get("active") is False
        and policy.get("admission_authorized") is False,"BATCH_CAPITAL_POLICY_STATE")
    approved=counter(policy["approved_current"]);allowed=counter(policy["allowed_missing"])
    require(len(approved)==n and bool(allowed)
        and all(type(v) is int and v==1 for v in old.values())
        and digest(payload(old))==policy["old_union_sha256"]
        and digest(payload(approved))==policy["current_sha256"]
        and digest(payload(allowed))==policy["allowed_missing_sha256"]
        and old-approved==allowed,"BATCH_CAPITAL_POLICY_BINDING")
    old_keys={key(json.loads(r)) for r in old};approved_keys={key(json.loads(r)) for r in approved}
    require(len(old_keys)==n-added and len(approved_keys)==n and old_keys<approved_keys,
        "BATCH_CAPITAL_KEY_SCOPE")
    require(date.fromisoformat(asof)>=date.fromisoformat(ASOF)
        and not ((old|approved)-saved) and all(type(v) is int and v==1 for v in saved.values()),
        "BATCH_CAPITAL_BASELINE_LOST")
    cur=raw_counter(fresh)
    require(all(v==1 for v in cur.values()) and not (approved-cur)
        and not ((saved-cur)-allowed),"BATCH_CAPITAL_UNAPPROVED_LOSS")
    require(asof!=ASOF or cur==approved,"BATCH_CAPITAL_SAME_DAY_VERSION")
    known={key(json.loads(r)) for r in saved}
    seen=set();days=set()
    for row in fresh:
        k=key(row);d=calendar(row.get("m_timetag"))
        require(k not in seen and (d is None or d not in days),"BATCH_CAPITAL_DUPLICATE_KEY")
        seen.add(k)
        if d is not None:days.add(d)
        if k not in known:
            ann=calendar(row.get("m_anntime"))
            require(d is not None and ann is not None and d<=ann<=date.fromisoformat(asof),
                "BATCH_CAPITAL_NEW_DATE")
    for raw in cur-saved:
        require(key(json.loads(raw)) not in known,"BATCH_CAPITAL_NEW_VARIANT")
    return dict(m_quarter_differences=sum((saved-cur).values()),finite_extension_verified=True)

def marker(extra,code,d):
    return dict(format=FORMAT,symbol=code,root=str(extra.resolve()),asof=ASOF,
        receipt_sha256=PINS[code][1],candidate_sha256=PINS[code][2],
        candidate_filename=d["candidate_filename"],policy_sha256=d["policy_sha256"])

def activation_path(workspace,code):
    return Path(workspace)/STAGE/"activation"/(code+".json")

def validate_if_active(extra,workspace,code,asof,saved,fresh,raw_counter):
    if code not in PINS:return None
    path=activation_path(workspace,code);E._path_check(path)
    if not path.exists():return None
    try:
        _,d=read_receipt(workspace,code)
        require(sha(path) and json.loads(path.read_text(encoding="utf-8"))==marker(extra,code,d),
            "BATCH_CAPITAL_ACTIVATION")
        old,_=old_history(extra,code,d,raw_counter)
        target=extra/"financial"/"Capital"/code/"snapshots"/d["candidate_filename"]
        require(sha(target)==PINS[code][2] and E._financial_snapshot_file(extra,code,"Capital",ASOF)==target,
            "BATCH_CAPITAL_ACTIVE_SNAPSHOT")
        rows=E._financial_snapshot_rows(extra,code,"Capital",ASOF)
        require(raw_counter(rows)==counter(d["policy"]["approved_current"]),"BATCH_CAPITAL_ACTIVE_ROWS")
        return exact_replay(d["policy"],old,saved,fresh,raw_counter,asof,*PINS[code][3:])
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
        raise ValueError("SOURCE_HISTORY_CONFLICT "+code+" table=Capital scoped_batch_extension_proof=REFUSED") from exc
