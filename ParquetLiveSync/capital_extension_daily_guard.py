"""Exact single-stock Capital extension allowance, inactive unless committed locally.

No provider calls, writes, global field waiver or other-stock policy loading.
"""
from __future__ import annotations
from collections import Counter
from datetime import date
import hashlib,json,re
from pathlib import Path
import qmt_extra_data as E

CODE="002188.SZ"
ASOF="2026-12-15"
JOURNAL_SHA="b16c19083ccd29f4706f650ddf85054c50defb8ada0fa69b7dcf408485cbb7f7"
POLICY_SHA="7ec74fe820826e94593f63d5c92ca5e48100e91e6ba312a1edd82081949d43db"
CANDIDATE="2026-12-15-63e7bfd8beb3518f.parquet"
CANDIDATE_SHA="680bf06dc9825ded56197c884af05a06ee39772e836dc69a53a03f93948efca2"
INVENTORY_SHA="ad7413b19295b6d839f7b8bb284279f81462528a17fd5ce2807253615c264c03"
FORMAT="capital_extension_exact_activation_v1"

def require(ok,reason):
    if not ok:raise ValueError(reason)

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,
        separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()

def sha(path):
    E._path_check(path)
    require(path.is_file() and not path.is_symlink(),"CAPITAL_EXTENSION_FILE")
    return E.L.hash_file(path)

def key(row):
    return json.dumps(row["m_timetag"],sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def calendar(v):
    if type(v) is int:v=str(v)
    if type(v) is not str:return None
    if re.fullmatch(r"\d{8}",v):v=v[:4]+"-"+v[4:6]+"-"+v[6:]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",v):return None
    try:return date.fromisoformat(v)
    except ValueError:return None

def payload(c):return [[r,n] for r,n in sorted(c.items())]

def counter(items):
    require(isinstance(items,list),"CAPITAL_EXTENSION_COUNTER")
    c=Counter()
    for item in items:
        require(isinstance(item,list) and len(item)==2 and isinstance(item[0],str)
            and type(item[1]) is int and item[1]==1 and item[0] not in c,"CAPITAL_EXTENSION_VARIANT")
        c[item[0]]=1
    return c

def marker(extra):
    return dict(format=FORMAT,symbol=CODE,root=str(extra.resolve()),asof=ASOF,
        journal_sha256=JOURNAL_SHA,policy_sha256=POLICY_SHA,
        snapshot=CANDIDATE,snapshot_sha256=CANDIDATE_SHA)

def activation_path(workspace):
    return Path(workspace)/"capital-extension-stage-20261215"/"activation.json"

def read_journal(workspace):
    path=Path(workspace)/"capital-extension-stage-20261215"/"journal.json"
    require(sha(path)==JOURNAL_SHA,"CAPITAL_EXTENSION_JOURNAL_SHA")
    d=json.loads(path.read_text(encoding="utf-8"))
    require(d.get("format")=="capital_extension_transaction_private_v1"
        and d.get("status")=="PREPARED_PRIVATE_NOT_APPLIED" and d.get("symbol")==CODE
        and d.get("asof")==ASOF and d.get("candidate_sha256")==CANDIDATE_SHA
        and d.get("admission_authorized") is False and digest(d["policy"])==POLICY_SHA
        and digest(d["old_inventory"])==INVENTORY_SHA
        and len(d["old_inventory"])==20,"CAPITAL_EXTENSION_JOURNAL_SCOPE")
    return d

def exact_replay(policy,old,saved,fresh,raw_counter,asof):
    require(policy.get("format")=="capital_exact_raw_allowance_v1"
        and policy.get("active") is False and policy.get("admission_authorized") is False
        and policy.get("approved_asof")==ASOF,"CAPITAL_EXTENSION_POLICY_STATE")
    approved=counter(policy["approved_current"]);allowed=counter(policy["allowed_missing"])
    require(len(approved)==109 and len(allowed)==3
        and digest(payload(old))==policy["old_union_sha256"]
        and digest(payload(approved))==policy["current_sha256"]
        and digest(payload(allowed))==policy["allowed_missing_sha256"]
        and old-approved==allowed,"CAPITAL_EXTENSION_POLICY_BINDING")
    require(date.fromisoformat(asof)>=date.fromisoformat(ASOF)
        and not ((old|approved)-saved),"CAPITAL_EXTENSION_BASELINE_LOST")
    require(all(type(n) is int and n==1 for n in saved.values()),"CAPITAL_EXTENSION_SAVED_DUPLICATE")
    cur=raw_counter(fresh)
    require(all(n==1 for n in cur.values()) and not (approved-cur)
        and not ((saved-cur)-allowed),"CAPITAL_EXTENSION_UNAPPROVED_LOSS")
    # The original approved observation's active pointer is immutable for
    # this policy. No second version on its observation day.
    require(asof!=ASOF or cur==approved,"CAPITAL_EXTENSION_SAME_DAY_VERSION")
    known={key(json.loads(r)) for r in saved}
    seen=set();days=set()
    for row in fresh:
        k=key(row);d=calendar(row.get("m_timetag"))
        require(k not in seen and (d is None or d not in days),"CAPITAL_EXTENSION_DUPLICATE_KEY")
        seen.add(k)
        if d is not None:days.add(d)
        if k not in known:
            ann=calendar(row.get("m_anntime"))
            require(d is not None and ann is not None and d<=ann<=date.fromisoformat(asof),
                "CAPITAL_EXTENSION_NEW_DATE")
    for raw in cur-saved:
        require(key(json.loads(raw)) not in known,"CAPITAL_EXTENSION_NEW_VARIANT")
    return dict(m_quarter_differences=sum((saved-cur).values()),
        finite_extension_verified=True)

def validate_installed(extra,workspace,saved,fresh,raw_counter,asof):
    d=read_journal(workspace)
    require(d["proposed_snapshot"]==str(extra/"financial"/"Capital"/CODE/"snapshots"/CANDIDATE)
        and d["proposed_active_pin"]==str(E._financial_active_path(extra,CODE,"Capital",ASOF)),
        "CAPITAL_EXTENSION_ROOT")
    old=Counter()
    # Only the exact selected Capital history participates in the allowance.
    # The other tables continue through the ordinary strict planner.
    prefix=Path("financial")/"Capital"/CODE
    for name,expected in d["old_inventory"].items():
        rel=Path(name)
        if rel.parts[:3]!=prefix.parts:continue
        require(not rel.is_absolute() and ".." not in rel.parts,"CAPITAL_EXTENSION_PATH")
        require(sha(extra/rel)==expected,"CAPITAL_EXTENSION_OLD_FILE_CHANGED")
    historical=[v for v in d["versions"] if v["kind"]=="HISTORICAL"]
    require(len(historical)==2,"CAPITAL_EXTENSION_HISTORY_COUNT")
    for v in historical:
        day=v["asof"];name=v["filename"]
        require(re.fullmatch(re.escape(day)+r"-[0-9a-f]{16}\.parquet",name) is not None
            and date.fromisoformat(day)<date.fromisoformat(ASOF),"CAPITAL_EXTENSION_HISTORY_NAME")
        p=extra/prefix/"snapshots"/name
        require(sha(p)==v["sha256"] and E._financial_snapshot_file(extra,CODE,"Capital",day)==p,
            "CAPITAL_EXTENSION_HISTORY_SELECTION")
        rows=E._financial_snapshot_rows(extra,CODE,"Capital",day)
        require(len(rows)==v["rows"],"CAPITAL_EXTENSION_HISTORY_ROWS")
        old|=raw_counter(rows)
    target=extra/prefix/"snapshots"/CANDIDATE
    require(sha(target)==CANDIDATE_SHA and E._financial_snapshot_file(extra,CODE,"Capital",ASOF)==target,
        "CAPITAL_EXTENSION_ACTIVE_SNAPSHOT")
    rows=E._financial_snapshot_rows(extra,CODE,"Capital",ASOF)
    require(raw_counter(rows)==counter(d["policy"]["approved_current"]),"CAPITAL_EXTENSION_ACTIVE_ROWS")
    return exact_replay(d["policy"],old,saved,fresh,raw_counter,asof)

def validate_if_active(extra,workspace,code,asof,saved,fresh,raw_counter):
    if code!=CODE:return None
    path=activation_path(workspace);E._path_check(path)
    if not path.exists():return None
    try:
        require(not path.is_symlink() and path.is_file()
            and json.loads(path.read_text(encoding="utf-8"))==marker(extra),
            "CAPITAL_EXTENSION_ACTIVATION")
        return validate_installed(extra,workspace,saved,fresh,raw_counter,asof)
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
        raise ValueError("SOURCE_HISTORY_CONFLICT "+code+" table=Capital scoped_extension_proof=REFUSED") from exc
