#!/usr/bin/env python3
"""Use a SHA-pinned Nov13 private checkpoint to bound ONE next-three QMT batch.

This controller does not treat a saved checkpoint as download authorization:
it independently reruns the entire read-only evidence and DAT-SHA audit,
then independently reselects 3 source-eligible 169-suffix original ledger
stockdays. Download can occur only with BOTH explicit flags. The API core
backs up each original DAT first, and writes only QMT client cache and
private 241 candidate files. Original Parquet/H5 and old 240 ledger remain
read-only. No auto retry of any stock with an existing original preimage.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import qmt_paid241_nov13_ledger_batch_guarded as B
import qmt_paid241_nov13_resume_audit_readonly as C

FORMAT = "qmt_nov13_sha_checkpoint_bound_three_stock_pilot_v1"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(root, workspace, datadir, work, checkpoint_name, *,
        download=False, allow_cache_mutation=False, scan_limit=50,
        reader=None, emit=print):
    require(type(download) is bool and type(allow_cache_mutation) is bool,
            "BOUND_BATCH_FLAGS_INVALID")
    if download:
        require(allow_cache_mutation,
                "BOUND_BATCH_QMT_CACHE_MUTATION_NOT_AUTHORIZED")
    require(type(scan_limit) is int and 1 <= scan_limit <= C.MAX_SCAN,
            "BOUND_BATCH_SCAN_LIMIT_INVALID")
    if reader is None:
        try:
            from xtquant import xtdata
            reader = xtdata
        except Exception as exc:
            raise ValueError("BOUND_BATCH_QMT_SDK_UNAVAILABLE") from exc
    # The checkpoint's entire private evidence set and all next-three DAT
    # source SHA identities must still equal a fresh live-only SDK audit.
    verified = C.verify_checkpoint_fresh(
        root, workspace, datadir, work, checkpoint_name,
        reader=reader, next_count=3, scan_limit=scan_limit)
    require(verified["freshness_is_instantaneous_not_download_authorization"],
            "BOUND_BATCH_CHECKPOINT_NOT_FRESHLY_VERIFIED")
    expected = [
        {"stock": item["stock"], "source_sha256": item["source_sha256"]}
        for item in verified["next_batch"]
    ]
    require(len(expected) == 3 and len({v["stock"] for v in expected}) == 3,
            "BOUND_BATCH_EXPECTED_THREE_INVALID")
    # A second independent ledger/source preflight prevents the checkpoint
    # from selecting stock names the established guarded downloader would
    # not itself choose, including previously attempted backup stocks.
    plan = B.plan(root, workspace, datadir, work, max_codes=3, sdk=reader)
    current = [
        {"stock": item["stock"], "source_sha256": item["source_sha256"]}
        for item in plan["selected"]
    ]
    require(current == expected, "BOUND_BATCH_FRESH_LEDGER_PLAN_CHANGED")
    report = {
        "format": FORMAT, "status": "BOUND_THREE_PRIVATE_CHECKPOINT_PLAN",
        "date": B.DAY,
        "checkpoint_sha256": verified["checkpoint_sha256"],
        "verified_recovered_before": verified["verified_recovered_count"],
        "selected": current, "selected_count": len(current),
        "independent_official_day_verified": False,
        "purchased_241_semantics_verified": False,
        "QMT_history_download_called": False,
        "QMT_cache_modified_by_this_process": False,
        "market_files_written": False,
        "legacy_month_replacement_authorized": False,
        "checkpoint_is_not_download_authorization": True,
    }
    emit("QMT_NOV13_BOUND_BATCH_PLAN=" + json.dumps(report, sort_keys=True))
    if not download:
        return report
    # B.run separately recomputes the current original month ledger and
    # source DAT SHA, then F.run revalidates actual preflight SHA and
    # backs up each preimage exclusively before any SDK cache mutation.
    result = B.run(
        root, workspace, datadir, work, max_codes=3,
        download=True, allow_cache_mutation=True, sdk=reader, emit=emit)
    require(result["stocks"] == [item["stock"] for item in expected]
            and result["codes_with_exact_241_post_refetch"] == 3,
            "BOUND_BATCH_API_RESULT_NOT_PINNED")
    post = C.audit(
        root, workspace, datadir, work, reader=reader,
        next_count=3, scan_limit=scan_limit, emit=lambda _:None)
    # The audit's declared total, detailed rows and unique stock identities
    # must agree. Otherwise a partial 14/15 recovery could be accidentally
    # reported as 15 when the details list still contains 15 stale entries.
    recovered_rows = post["verified_recovered"]
    recovered_codes = [item["stock"] for item in recovered_rows]
    unique_codes = set(recovered_codes)
    require(type(post["verified_recovered_count"]) is int
            and post["verified_recovered_count"] == len(recovered_rows)
            and len(unique_codes) == len(recovered_rows)
            and len(unique_codes) == verified["verified_recovered_count"] + 3
            and post["isolated_for_manual_review_count"] == 0
            and all(item["stock"] in unique_codes for item in expected),
            "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED")
    completed = {
        **report,
        "status": "BOUND_THREE_PRIVATE_API_RECOVERY_VERIFIED",
        "QMT_history_download_called": True,
        "QMT_cache_modified_by_this_process": True,
        "verified_recovered_after": post["verified_recovered_count"],
        "old_checkpoint_now_stale": True,
        "needs_new_independent_private_checkpoint": True,
    }
    emit("QMT_NOV13_BOUND_BATCH_COMPLETE=" +
         json.dumps(completed, sort_keys=True))
    return completed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--checkpoint-name", required=True)
    ap.add_argument("--scan-limit", type=int, default=50)
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--allow-qmt-cache-mutation", action="store_true")
    args = ap.parse_args(argv)
    try:
        run(args.root, args.workspace, args.data_dir, args.work,
            args.checkpoint_name, download=args.download,
            allow_cache_mutation=args.allow_qmt_cache_mutation,
            scan_limit=args.scan_limit)
        return 0
    except Exception as exc:
        msg = str(exc)
        known = {
            "BOUND_BATCH_FLAGS_INVALID",
            "BOUND_BATCH_QMT_CACHE_MUTATION_NOT_AUTHORIZED",
            "BOUND_BATCH_SCAN_LIMIT_INVALID",
            "BOUND_BATCH_QMT_SDK_UNAVAILABLE",
            "BOUND_BATCH_CHECKPOINT_NOT_FRESHLY_VERIFIED",
            "BOUND_BATCH_EXPECTED_THREE_INVALID",
            "BOUND_BATCH_FRESH_LEDGER_PLAN_CHANGED",
            "BOUND_BATCH_API_RESULT_NOT_PINNED",
            "BOUND_BATCH_POST_RECOVERY_EVIDENCE_REVIEW_REQUIRED",
        }
        print(json.dumps({
            "status": "NOV13_BOUND_BATCH_REVIEW_REQUIRED",
            "failure_code": msg if type(exc) is ValueError
            and msg in known else "BOUND_BATCH_OTHER_REVIEW_REQUIRED",
            "QMT_cache_may_have_been_modified": args.download,
            "market_files_written": False,
            "legacy_month_replacement_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
