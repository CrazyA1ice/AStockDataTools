#!/usr/bin/env python3
"""Read-only Nov13 QMT recovery/resume audit; optional immutable private receipt.

A recovered 241 candidate must be backed by a SHA-verified original DAT
preimage and current 241 local QMT DAT values. Incomplete stock preimages
are quarantined as REVIEW_REQUIRED, never automatically retried. A plan
is NOT download permission. Never edits original DAT or market Parquet/H5.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

import qmt_paid241_nov13_api_refetch_guarded as F
import qmt_paid241_nov13_ledger_batch_guarded as B
import qmt_paid241_nov13_private_recovery_index as I
import reconcile_paid241_native_dat_legacy_stockdays_readonly as R

FORMAT = "qmt_nov13_private_resume_audit_v1"
MAX_SCAN = 250
MAX_NEXT = 3
RECEIPT = re.compile(r"^nov13-resume-([a-f0-9]{64})\.json$")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _reason(exc):
    value = str(exc)
    if type(exc) is ValueError and re.fullmatch(r"[A-Z][A-Z0-9_]{3,90}", value):
        return value
    return "RESUME_SOURCE_OR_SDK_REVIEW_REQUIRED"


# A copied terminal log can omit entries from long JSON lines. The private
# SHA-pinned receipt is the evidence; never trust a claimed scalar count
# unless all saved detail rows and symbol identities match exactly.
STOCK = re.compile(r"^[0-9]{6}\.(SH|SZ)$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")


def validate_receipt_structure(report):
    """Check content semantics, not merely the filename's SHA-256 digest."""
    require(type(report) is dict
            and report.get("format") == FORMAT
            and report.get("status") == "PRIVATE_NOV13_RESUME_AUDIT_READONLY"
            and report.get("date") == B.DAY
            and report.get("old_240_month_sha256") == B.MONTH_SHA
            and type(report.get("old_240_ledger_stockdays")) is int
            and report["old_240_ledger_stockdays"] == 5215
            and report.get("saved_checkpoint_is_never_download_authorization") is True
            and report.get("scan_is_bounded_not_full_ledger") is True
            and report.get("QMT_history_download_called") is False
            and report.get("QMT_cache_modified_by_this_process") is False
            and report.get("market_files_written") is False
            and report.get("legacy_month_replacement_authorized") is False
            and report.get("independent_official_day_verified") is False
            and report.get("purchased_241_semantics_verified") is False,
            "RESUME_CHECKPOINT_CONTENT_INVALID")
    parts = (
        ("verified_recovered", "verified_recovered_count"),
        ("isolated_for_manual_review", "isolated_for_manual_review_count"),
        ("next_batch", "next_batch_count"),
    )
    identities = []
    for key, count_key in parts:
        rows = report.get(key)
        count = report.get(count_key)
        require(type(rows) is list and type(count) is int
                and len(rows) == count,
                "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH")
        symbols = []
        for entry in rows:
            require(type(entry) is dict
                    and type(entry.get("stock")) is str
                    and STOCK.fullmatch(entry["stock"]) is not None,
                    "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH")
            symbols.append(entry["stock"])
        require(len(set(symbols)) == len(symbols),
                "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH")
        identities.extend(symbols)
    require(len(set(identities)) == len(identities)
            and len(report["verified_recovered"]) <= 5215
            and 0 <= len(report["next_batch"]) <= MAX_NEXT,
            "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH")
    for item in report["verified_recovered"]:
        require(item.get("native_241_bars_verified") == 241,
                "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH")
    for item in report["next_batch"]:
        require(type(item.get("source_sha256")) is str
                and HEX64.fullmatch(item["source_sha256"]) is not None
                and item.get("exact_169_suffix_verified") is True
                and item.get("missing_0930_to_1041") == 72,
                "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH")
    ready = report.get("next_batch_ready_for_separate_authorization")
    require(type(ready) is bool
            and (not ready or (len(report["isolated_for_manual_review"]) == 0
                               and len(report["next_batch"]) >= 1)),
            "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH")
    return {
        "verified_recovered_detail_rows": len(report["verified_recovered"]),
        "isolated_detail_rows": len(report["isolated_for_manual_review"]),
        "next_batch_detail_rows": len(report["next_batch"]),
        "verified_unique_stock_count": len(report["verified_recovered"]),
    }


def audit(root, workspace, datadir, work, *, reader=None, next_count=3,
          scan_limit=100, emit=print):
    require(type(next_count) is int and 1 <= next_count <= MAX_NEXT,
            "RESUME_NEXT_COUNT_INVALID")
    require(type(scan_limit) is int and 1 <= scan_limit <= MAX_SCAN,
            "RESUME_SCAN_LIMIT_INVALID")
    F.validate(datadir, work, (F.ALLOWED[0],), False, False)
    codes = B.legacy_allowlist(root, workspace)
    allowed = set(codes)
    found = I.inventory(work)
    require(set(found).issubset(allowed),
            "RESUME_PREIMAGE_OUTSIDE_FROZEN_LEDGER")
    if reader is None:
        try:
            from xtquant import xtdata
            reader = xtdata
        except Exception as exc:
            raise ValueError("RESUME_QMT_SDK_MISSING") from exc

    good, review = [], []
    for code, folder in found.items():
        try:
            good.append(I.one_stock(datadir, Path(work), code, folder,
                                    reader=reader))
        except Exception as exc:
            # Preserve original preimage and candidate unchanged;
            # one interrupted stock must not be re-downloaded.
            review.append({"stock": code, "reason": _reason(exc)})

    candidates = Path(work) / "candidates"
    for candidate in candidates.iterdir():
        require(candidate.is_file() and not candidate.is_symlink(),
                "RESUME_CANDIDATE_UNSAFE")
        parsed = I.CANDIDATE.fullmatch(candidate.name)
        require(parsed is not None, "RESUME_CANDIDATE_NAME_UNEXPECTED")
        require(parsed.group(1).replace("_", ".") in found,
                "RESUME_CANDIDATE_WITHOUT_PREIMAGE")

    next_batch, inspected, full = [], 0, 0
    for code in codes:
        if code in F.ALLOWED or code in found:
            continue
        if inspected >= scan_limit or len(next_batch) >= next_count:
            break
        inspected += 1
        try:
            _, fingerprint, _grid, exact = B._source_full_or_suffix(
                datadir, code, reader)
            if exact:
                full += 1
            else:
                next_batch.append({
                    "stock": code, "source_sha256": fingerprint["sha256"],
                    "exact_169_suffix_verified": True,
                    "missing_0930_to_1041": 72})
        except Exception as exc:
            review.append({"stock": code, "reason": _reason(exc)})
    R.verify_legacy_snapshot_unchanged(root, workspace, B.MONTH_SHA)
    review.sort(key=lambda item: item["stock"])
    report = {
        "format": FORMAT, "status": "PRIVATE_NOV13_RESUME_AUDIT_READONLY",
        "date": B.DAY, "old_240_month_sha256": B.MONTH_SHA,
        "old_240_ledger_stockdays": len(codes),
        "verified_recovered": good, "verified_recovered_count": len(good),
        "isolated_for_manual_review": review,
        "isolated_for_manual_review_count": len(review),
        "next_batch": next_batch, "next_batch_count": len(next_batch),
        "new_stockdays_inspected": inspected,
        "already_exact_241_no_private_provenance_skipped": full,
        "scan_is_bounded_not_full_ledger": True,
        "next_batch_ready_for_separate_authorization":
            len(review) == 0 and len(next_batch) == next_count,
        "saved_checkpoint_is_never_download_authorization": True,
        "independent_official_day_verified": False,
        "purchased_241_semantics_verified": False,
        "QMT_history_download_called": False,
        "QMT_cache_modified_by_this_process": False,
        "market_files_written": False,
        "legacy_month_replacement_authorized": False,
    }
    # Validate the assembled read-only receipt BEFORE printing it, not
    # only when the caller elects to save a project-private checkpoint.
    validate_receipt_structure(report)
    emit("QMT_NOV13_RESUME_AUDIT=" + json.dumps(report, sort_keys=True))
    return report


def save_checkpoint(work, report):
    """Immutable project-private JSON; unchanged replay fails closed."""
    root = Path(work)
    I._private_dir(root)
    # Never place generated files directly under D:\ChatGPT or another
    # project's root. The ordinary private QMT workspace is project-owned.
    require(root.name == "qmt_paid241_nov13_api_refetch"
            and root.parent.name == "work"
            and root.parent.parent.name == "ParquetLiveSync"
            and any(parent.name == "AStockDataTools" for parent in root.parents),
            "RESUME_CHECKPOINT_NOT_PROJECT_LOCAL")
    require(report.get("format") == FORMAT
            and report.get("old_240_month_sha256") == B.MONTH_SHA
            and report.get("saved_checkpoint_is_never_download_authorization") is True
            and report.get("QMT_history_download_called") is False
            and report.get("market_files_written") is False
            and report.get("legacy_month_replacement_authorized") is False,
            "RESUME_CHECKPOINT_REPORT_INVALID")
    validate_receipt_structure(report)
    folder = root / "batch-plans"
    F._no_symlink_parents(folder)
    folder.mkdir(exist_ok=True)
    I._private_dir(folder)
    body = (json.dumps(report, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":")) + "\n").encode("utf-8")
    sha = hashlib.sha256(body).hexdigest()
    dest = folder / ("nov13-resume-" + sha + ".json")
    require(not dest.exists() and not dest.is_symlink(),
            "RESUME_CHECKPOINT_ALREADY_EXISTS")
    with dest.open("xb") as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())
    require(F.sha_file(dest) == sha, "RESUME_CHECKPOINT_WRITE_SHA_MISMATCH")
    return {"checkpoint_sha256": sha, "checkpoint_file": str(dest),
            "market_files_written": False}


def check_checkpoint(work, name):
    """Verify saved bytes only, not freshness of a previously selected DAT."""
    require(Path(name).name == name, "RESUME_CHECKPOINT_NAME_UNSAFE")
    match = RECEIPT.fullmatch(name)
    require(match is not None, "RESUME_CHECKPOINT_NAME_UNSAFE")
    file = Path(work) / "batch-plans" / name
    F._no_symlink_parents(file)
    require(file.is_file() and not file.is_symlink()
            and 0 < file.stat().st_size < 1024 * 1024,
            "RESUME_CHECKPOINT_FILE_INVALID")
    require(F.sha_file(file) == match.group(1), "RESUME_CHECKPOINT_SHA_DRIFT")
    result = json.loads(file.read_text(encoding="utf-8"))
    checked = validate_receipt_structure(result)
    return {"status": "PRIVATE_CHECKPOINT_BYTES_VERIFIED_NOT_CURRENT_PLAN",
            "checkpoint_sha256": match.group(1),
            **checked,
            "verified_recovered_count": result["verified_recovered_count"],
            "isolated_for_manual_review_count":
                result["isolated_for_manual_review_count"],
            "next_batch": result["next_batch"],
            "original_DAT_plan_freshness_recheck_required": True,
            "QMT_history_download_called": False,
            "market_files_written": False}


def verify_checkpoint_fresh(root, workspace, datadir, work, name, *,
                            reader=None, next_count=3, scan_limit=100):
    """Compare an immutable old receipt to a NEW independent live read-only audit.

    Both stages remain read-only; no checkpoint can grant permission to download
    or bypass the source DAT preflight required by a separate API recovery run.
    Recovered candidate and DAT SHA identities, all quarantined exceptions,
    original ledger identity, and next-stock source SHA are compared in full.
    """
    saved = check_checkpoint(work, name)
    file = Path(work) / "batch-plans" / name
    # Recheck bytes after the first check (avoid using unchecked changed bytes).
    require(F.sha_file(file) == saved["checkpoint_sha256"],
            "RESUME_CHECKPOINT_SHA_DRIFT")
    prior = json.loads(file.read_text(encoding="utf-8"))
    require(type(prior) is dict and prior.get("format") == FORMAT
            and prior.get("QMT_history_download_called") is False
            and prior.get("market_files_written") is False
            and prior.get("legacy_month_replacement_authorized") is False
            and prior.get("saved_checkpoint_is_never_download_authorization") is True,
            "RESUME_CHECKPOINT_CONTENT_INVALID")
    current = audit(root, workspace, datadir, work, reader=reader,
                    next_count=next_count, scan_limit=scan_limit,
                    emit=lambda _: None)
    require(current == prior, "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN")
    require(current["isolated_for_manual_review_count"] == 0
            and current["next_batch_count"] == next_count
            and current["next_batch_ready_for_separate_authorization"] is True,
            "RESUME_CHECKPOINT_NEXT_BATCH_NOT_READY")
    return {
        "status": "PRIVATE_CHECKPOINT_MATCHES_FRESH_READONLY_AUDIT",
        "checkpoint_sha256": saved["checkpoint_sha256"],
        "verified_recovered_count": current["verified_recovered_count"],
        "isolated_for_manual_review_count": 0,
        "next_batch": current["next_batch"],
        "legacy_month_sha_rechecked": True,
        "recovered_private_evidence_rechecked": True,
        "source_DAT_sha_rechecked": True,
        "freshness_is_instantaneous_not_download_authorization": True,
        "QMT_history_download_called": False,
        "QMT_cache_modified_by_this_process": False,
        "market_files_written": False,
        "legacy_month_replacement_authorized": False,
    }


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--workspace", type=Path, required=True)
    cli.add_argument("--data-dir", type=Path, required=True)
    cli.add_argument("--work", type=Path, default=F.ROOT)
    cli.add_argument("--next-count", type=int, default=3)
    cli.add_argument("--scan-limit", type=int, default=100)
    exclusive = cli.add_mutually_exclusive_group()
    exclusive.add_argument("--save-checkpoint", action="store_true")
    exclusive.add_argument("--check-checkpoint")
    exclusive.add_argument("--verify-checkpoint-fresh")
    args = cli.parse_args(argv)
    try:
        if args.verify_checkpoint_fresh is not None:
            result = verify_checkpoint_fresh(
                args.root, args.workspace, args.data_dir, args.work,
                args.verify_checkpoint_fresh, next_count=args.next_count,
                scan_limit=args.scan_limit)
            print("QMT_NOV13_FRESH_CHECKPOINT=" +
                  json.dumps(result, sort_keys=True))
        elif args.check_checkpoint is not None:
            result = check_checkpoint(args.work, args.check_checkpoint)
            print("QMT_NOV13_SAVED_CHECKPOINT=" + json.dumps(result, sort_keys=True))
        else:
            result = audit(args.root, args.workspace, args.data_dir,
                           args.work, next_count=args.next_count,
                           scan_limit=args.scan_limit)
            if args.save_checkpoint:
                receipt = save_checkpoint(args.work, result)
                print("QMT_NOV13_CHECKPOINT_SAVED=" +
                      json.dumps(receipt, sort_keys=True))
        return 0
    except Exception as exc:
        value = str(exc)
        known = {
            "RESUME_NEXT_COUNT_INVALID", "RESUME_SCAN_LIMIT_INVALID",
            "RESUME_PREIMAGE_OUTSIDE_FROZEN_LEDGER",
            "RESUME_QMT_SDK_MISSING", "RESUME_CANDIDATE_UNSAFE",
            "RESUME_CANDIDATE_NAME_UNEXPECTED",
            "RESUME_CANDIDATE_WITHOUT_PREIMAGE",
            "RESUME_CHECKPOINT_REPORT_INVALID",
            "RESUME_CHECKPOINT_NOT_PROJECT_LOCAL",
            "RESUME_CHECKPOINT_ALREADY_EXISTS",
            "RESUME_CHECKPOINT_WRITE_SHA_MISMATCH",
            "RESUME_CHECKPOINT_NAME_UNSAFE",
            "RESUME_CHECKPOINT_FILE_INVALID",
            "RESUME_CHECKPOINT_SHA_DRIFT",
            "RESUME_CHECKPOINT_CONTENT_INVALID",
            "RESUME_CHECKPOINT_EVIDENCE_COUNT_MISMATCH",
            "RESUME_CHECKPOINT_STALE_SOURCES_OR_PLAN",
            "RESUME_CHECKPOINT_NEXT_BATCH_NOT_READY",
        }
        print(json.dumps({
            "status": "NOV13_RESUME_AUDIT_REVIEW_REQUIRED",
            "failure_code": value if type(exc) is ValueError
            and value in known else "RESUME_UNKNOWN_ERROR_REVIEW_REQUIRED",
            "QMT_history_download_called": False,
            "market_files_written": False,
            "legacy_month_replacement_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
