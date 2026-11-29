#!/usr/bin/env python3
"""Reconstruct an independently SHA-verifiable, project-private Nov13 recovery index.

Default read-only. Proves each preimage DAT SHA, SHA-labelled private candidate
and CURRENT physical QMT DAT 241 full clock / original 6 fields. Exact
source membership comes from the pinned ORIGINAL legacy 240 November ledger.

The two paths read the SAME QMT provider; this is NOT official DAY or paid
241 semantic certification. Never calls history download, changes official
Parquet/H5, rewrites original backups, or promotes recovered source data.
Optional --write-index makes a new immutable project-private JSON receipt
with exclusive create (no overwrite); it has no license to resume downloads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

import qmt_paid241_nov13_ledger_batch_guarded as B
import qmt_paid241_nov13_api_refetch_guarded as F
import qmt_local_dat_241_native_readonly as N
import verify_qmt_paid241_nov13_private_candidate_readonly as V
import reconcile_paid241_native_dat_legacy_stockdays_readonly as R


FORMAT = "qmt_paid241_nov13_private_recovery_index_v1"
DIR = re.compile(r"^([0-9]{6})_(SH|SZ)$")
BACKUP = re.compile(r"^preimage-([0-9a-f]{64})\.DAT$")
CANDIDATE = re.compile(r"^([0-9]{6}_(?:SH|SZ))-20261113-20261113-([0-9a-f]{16})\.jsonl$")


def require(condition, code):
    if not condition:
        raise ValueError(code)


def _private_dir(path):
    F._no_symlink_parents(path)
    require(Path(path).is_dir() and not Path(path).is_symlink(),
            "RECOVERY_INDEX_PRIVATE_ROOT_INVALID")


def inventory(work):
    """Enumerate only stock-specific first-level dirs, never QMT cache writers."""
    work = Path(work)
    _private_dir(work)
    found = {}
    for folder in work.iterdir():
        if folder.name == "candidates" or folder.name == "recovery-index":
            continue
        if not DIR.fullmatch(folder.name):
            # Do not assume unknown local files are safe to delete or move.
            continue
        require(folder.is_dir() and not folder.is_symlink(),
                "RECOVERY_INDEX_STOCK_FOLDER_UNSAFE")
        code = folder.name[:6] + "." + folder.name[-2:]
        require(code not in found, "RECOVERY_INDEX_DUPLICATE_STOCK")
        found[code] = folder
    require(found, "RECOVERY_INDEX_NO_STOCK_BACKUPS")
    _private_dir(work/"candidates")
    return dict(sorted(found.items()))


def one_stock(datadir, work, code, folder, *, reader):
    require(DIR.fullmatch(folder.name) and folder.name == code.replace(".", "_"),
            "RECOVERY_INDEX_STOCK_ID_MISMATCH")
    backups = list(folder.iterdir())
    require(len(backups) == 1 and backups[0].is_file()
            and not backups[0].is_symlink(), "RECOVERY_INDEX_PREIMAGE_NOT_UNIQUE")
    match = BACKUP.fullmatch(backups[0].name)
    require(match is not None, "RECOVERY_INDEX_PREIMAGE_NAME_INVALID")
    before_sha = match.group(1)
    candidates = [
        p for p in (work/"candidates").iterdir()
        if p.name.startswith(folder.name + "-20261113-20261113-")]
    require(len(candidates) == 1, "RECOVERY_INDEX_CANDIDATE_NOT_UNIQUE")
    candidate = candidates[0]
    require(candidate.is_file() and not candidate.is_symlink(),
            "RECOVERY_INDEX_CANDIDATE_UNSAFE")
    parsed = CANDIDATE.fullmatch(candidate.name)
    require(parsed is not None and parsed.group(1) == folder.name,
            "RECOVERY_INDEX_CANDIDATE_NAME_INVALID")
    candidate_sha = F.sha_file(candidate)
    require(candidate_sha.startswith(parsed.group(2)),
            "RECOVERY_INDEX_CANDIDATE_FILENAME_SHA_MISMATCH")
    source = F.source_path(datadir, code)
    post = N.fingerprint(source)
    require(post["sha256"] != before_sha,
            "RECOVERY_INDEX_QMT_DAT_NOT_CHANGED")
    # The original refetch log identifies the historic post-download SHA.
    # A reconstructed index re-verifies CURRENT provenance and does not
    # claim a previously logged post-SHA if the live cache has since changed.
    checked = V.verify(
        datadir, work, code,
        before_sha=before_sha, after_sha=post["sha256"],
        candidate_sha=candidate_sha,
        allowlist=(code,), reader=reader, emit=lambda _: None)
    require(checked["native_241_bar_count"] == 241
            and checked["physical_DAT_241_clock_verified"]
            and checked["all_241_private_candidate_vs_local_DAT_OHLCVA_verified"],
            "RECOVERY_INDEX_PRIVATE_241_NOT_REVERIFIED")
    return {
        "stock": code, "date": B.DAY, "original_dat_preimage_sha256": before_sha,
        "current_qmt_dat_sha256": post["sha256"],
        "private_241_candidate_sha256": candidate_sha,
        "native_241_bars_verified": 241,
        "independent_official_day_verified": False,
        "purchased_241_semantics_verified": False,
        "current_cache_not_original_log_sha_pinned": True,
    }


def build(root, workspace, datadir, work, *, reader=None, emit=print):
    """Fresh ledger membership, three-file SHA proofs and one physical read."""
    work = Path(work)
    F.validate(datadir, work, (F.ALLOWED[0],), False, False)
    allowed = set(B.legacy_allowlist(root, workspace))
    found = inventory(work)
    require(set(found).issubset(allowed),
            "RECOVERY_INDEX_STOCK_OUTSIDE_PINNED_LEGACY_LEDGER")
    require(len(found) <= 5215, "RECOVERY_INDEX_STOCK_COUNT_INVALID")
    if reader is None:
        try:
            from xtquant import xtdata
            reader = xtdata
        except Exception as exc:
            raise ValueError("RECOVERY_INDEX_QMT_SDK_UNAVAILABLE") from exc
    records = []
    for code, folder in found.items():
        records.append(one_stock(datadir, work, code, folder, reader=reader))
    R.verify_legacy_snapshot_unchanged(root, workspace, B.MONTH_SHA)
    result = {
        "format": FORMAT, "status": "PRIVATE_NOV13_RECOVERED_241_INDEX_READONLY",
        "date": B.DAY, "old_240_month_sha256": B.MONTH_SHA,
        "old_240_ledger_stockdays": 5215, "recovered_private_stockdays": len(records),
        "remaining_original_stockdays_by_count_only": 5215 - len(records),
        "recovered": records,
        "source": "QMT_LOCAL_PRIVATE_DAT_AND_CANDIDATE_ONLY",
        "original_vendor_api_call_receipt_not_replayed": True,
        "independent_official_day_verified": False,
        "purchased_241_semantics_verified": False,
        "QMT_history_download_called": False,
        "QMT_cache_modified_by_this_process": False,
        "market_files_written": False,
        "legacy_month_replacement_authorized": False,
    }
    emit("QMT_NOV13_PRIVATE_RECOVERY_INDEX=" + json.dumps(
        result, ensure_ascii=False, sort_keys=True))
    return result


def save_new_private_receipt(work, result):
    """Exclusive-create a content-addressed private receipt; never overwrite."""
    work = Path(work)
    _private_dir(work)
    folder = work/"recovery-index"
    F._no_symlink_parents(folder)
    folder.mkdir(parents=False, exist_ok=True)
    _private_dir(folder)
    body = (json.dumps(result, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")) + "\n").encode("utf-8")
    sha = hashlib.sha256(body).hexdigest()
    file = folder/("nov13-241-recovery-index-"+sha+".json")
    F._no_symlink_parents(file)
    require(not file.exists(), "RECOVERY_INDEX_RECEIPT_ALREADY_EXISTS")
    with file.open("xb") as output:
        output.write(body)
        output.flush()
        os.fsync(output.fileno())
    require(F.sha_file(file) == sha, "RECOVERY_INDEX_RECEIPT_SHA_DRIFT")
    return {"receipt_sha256":sha,"receipt_file":str(file),
            "market_files_written":False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--workspace",type=Path,required=True)
    parser.add_argument("--data-dir",type=Path,required=True)
    parser.add_argument("--work",type=Path,default=F.ROOT)
    parser.add_argument("--write-index",action="store_true",
                        help="Write ONE new SHA-labelled receipt ONLY in project private work")
    args=parser.parse_args(argv)
    try:
        result=build(args.root,args.workspace,args.data_dir,args.work)
        if args.write_index:
            summary=save_new_private_receipt(args.work,result)
            print("QMT_NOV13_RECOVERY_PRIVATE_RECEIPT="+json.dumps(
                summary,ensure_ascii=False,sort_keys=True))
        return 0
    except Exception as exc:
        value=str(exc)
        known={
            "RECOVERY_INDEX_PRIVATE_ROOT_INVALID",
            "RECOVERY_INDEX_STOCK_FOLDER_UNSAFE",
            "RECOVERY_INDEX_DUPLICATE_STOCK",
            "RECOVERY_INDEX_NO_STOCK_BACKUPS",
            "RECOVERY_INDEX_STOCK_ID_MISMATCH",
            "RECOVERY_INDEX_PREIMAGE_NOT_UNIQUE",
            "RECOVERY_INDEX_PREIMAGE_NAME_INVALID",
            "RECOVERY_INDEX_CANDIDATE_NOT_UNIQUE",
            "RECOVERY_INDEX_CANDIDATE_UNSAFE",
            "RECOVERY_INDEX_CANDIDATE_NAME_INVALID",
            "RECOVERY_INDEX_CANDIDATE_FILENAME_SHA_MISMATCH",
            "RECOVERY_INDEX_QMT_DAT_NOT_CHANGED",
            "RECOVERY_INDEX_PRIVATE_241_NOT_REVERIFIED",
            "RECOVERY_INDEX_STOCK_OUTSIDE_PINNED_LEGACY_LEDGER",
            "RECOVERY_INDEX_STOCK_COUNT_INVALID",
            "RECOVERY_INDEX_QMT_SDK_UNAVAILABLE",
            "RECOVERY_INDEX_RECEIPT_ALREADY_EXISTS",
            "RECOVERY_INDEX_RECEIPT_SHA_DRIFT",
        }
        print(json.dumps({
            "status":"QMT_NOV13_PRIVATE_RECOVERY_INDEX_REVIEW_REQUIRED",
            "failure_code":value if type(exc) is ValueError and value in known
                           else "RECOVERY_INDEX_UNKNOWN_REVIEW_REQUIRED",
            "QMT_history_download_called":False,"market_files_written":False,
            "legacy_month_replacement_authorized":False,
        },sort_keys=True))
        return 3


if __name__=="__main__":
    raise SystemExit(main())
