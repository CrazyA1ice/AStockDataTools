#!/usr/bin/env python3
"""Deploy only the exact October storage guard; tolerate line endings alone.

Preserve the actual original bytes. Never normalize away code differences.
This utility does not apply the market transaction or change scheduler state.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

OLD="038bb38e1b585bb043e5f10d3707732d71a6f588"
NEW="5f85bf93640b14e8a0e9d098a188b7d14ca7128f"
TX="exact-append-transaction-20261213-233404-892330"
JOURNAL="e310fd13682c476cf8ff76881c0635e49ae195ae6db2c63f1fdc4ae8f75cbd7a"

def require(ok,message):
    if not ok:raise ValueError(message)

def blob(data):
    return hashlib.sha1(b"blob "+str(len(data)).encode("ascii")+b"\0"+data).hexdigest()

def inspect(data):
    normalized=data.replace(b"\r\n",b"\n")
    raw=blob(data);canonical=blob(normalized)
    return dict(raw_blob=raw,lf_blob=canonical,crlf_count=data.count(b"\r\n"),
        status="OLD" if canonical==OLD else "NEW" if canonical==NEW else "UNKNOWN")

def safe_file(path):
    require(path.is_file() and not any(p.is_symlink() for p in (path,*path.parents)),
            "MISSING_OR_LINKED_FILE:"+str(path))
    return path.read_bytes()

def check(prod,new):
    old_bytes=safe_file(prod);new_bytes=safe_file(new)
    report=inspect(old_bytes)
    print("OCTOBER_GUARD_SOURCE="+json.dumps(report,sort_keys=True),flush=True)
    require(blob(new_bytes)==NEW,"UNEXPECTED_NEW_GUARD_BYTES")
    require(report["status"]!="UNKNOWN","PRODUCTION_CODE_DIFFERS_BEYOND_CRLF")
    return old_bytes,new_bytes

def replace_guard(prod,new,backup):
    before,desired=check(prod,new)
    if before==desired:return "ALREADY_DEPLOYED"
    require(not backup.is_symlink(),"BACKUP_LINK")
    if backup.exists():
        saved=safe_file(backup)
        require(saved==before,"PRODUCTION_BACKUP_BYTES_DIFFER")
    else:
        with backup.open("xb") as f:
            f.write(before);f.flush();os.fsync(f.fileno())
    require(safe_file(backup)==before,"PRODUCTION_BACKUP_VERIFY")
    scratch=None
    try:
        with tempfile.NamedTemporaryFile(dir=prod.parent,prefix=".october-guard-",suffix=".tmp",delete=False) as f:
            scratch=Path(f.name);f.write(desired);f.flush();os.fsync(f.fileno())
        require(safe_file(prod)==before and safe_file(scratch)==desired,"PRODUCTION_PRE_SWAP_CHANGED")
        os.replace(scratch,prod)
        require(safe_file(prod)==desired,"PRODUCTION_POST_SWAP_CHANGED")
    finally:
        if scratch is not None and scratch.exists():scratch.unlink()
    return "DEPLOYED"

def check_transaction(work,tx):
    body=safe_file(tx/"journal.json")
    require(hashlib.sha256(body).hexdigest()==JOURNAL,"OCTOBER_JOURNAL_SHA")
    doc=json.loads(body);workspace=work/"market_update"
    require(not list(workspace.glob("intent-*.json")),"UNRESOLVED_UPDATER_INTENT")
    for filename,key in (("commits.json","minute_ledger"),("four_cycle_commits.json","derived_ledger")):
        h=hashlib.sha256(safe_file(workspace/filename)).hexdigest()
        require(h in (doc["entries"][key]["old"],doc["entries"][key]["new"]),
                "STALE_TRANSACTION_LEDGER:"+filename)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--deploy",action="store_true")
    a=p.parse_args()
    module=a.module.resolve()
    work=module/"work";tx=work/"backtest_targeted_repair"/TX
    prod=module/"market_month_storage.py";new=Path(__file__).resolve().with_name(prod.name)
    check(prod,new)
    check_transaction(work,tx)
    if not a.deploy:return 0
    import backtest_exact_gap_transaction_apply as A
    import live_sync as LIVE
    from recheck_exact_open_conflicts import daily_priority_window
    require(not daily_priority_window(),"DAILY_UPDATE_PRIORITY_WINDOW")
    LIVE.WORK=work
    with LIVE.exclusive_writer():
        A.task_disabled()
        require(not daily_priority_window(),"DAILY_UPDATE_PRIORITY_WINDOW")
        check_transaction(work,tx)
        status=replace_guard(prod,new,tx/"production-market_month_storage-before.py")
        print("OCTOBER_GUARD_DEPLOY="+json.dumps(dict(status=status,blob=blob(safe_file(prod)),
            formal_market_files_written=False),sort_keys=True),flush=True)
    return 0

if __name__=="__main__":sys.exit(main())
