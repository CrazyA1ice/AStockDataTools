#!/usr/bin/env python3
"""Re-verify a user-pinned Nov13 SHA candidate and its original QMT DAT preimage.

A candidate is NOT an independent official DAY validation and is never
imported into market databases. No download/subscription/cache writer.
All three evidence hashes are caller-supplied from the original refetch log.
No raw OHLCVA printed. Fail closed if live DAT changed since that report.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import re

import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N
import qmt_paid241_nov13_api_refetch_guarded as R

FORMAT = "qmt_nov13_refetch_triple_sha_private_candidate_reverify_v1"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
FIELDS = frozenset(("datetime_cn", "symbol", *N.FIELDS))


def verify(root, work, code, *, before_sha, after_sha, candidate_sha,
           reader=None, allowlist=R.ALLOWED, emit=print):
    """Verify evidence after a successful QMT download, without re-downloading."""
    # Standalone verifier remains limited to the original nine examples.
    # A caller that first certifies the exact original ledger membership
    # may pass a narrower allowlist to verify recovered regular stockdays.
    root, work = R.validate(root, work, (code,), False, False,
                            allowlist=allowlist)
    R.require(all(type(s) is str and HEX64.fullmatch(s)
                  for s in (before_sha, after_sha, candidate_sha)),
              "REVERIFY_SHA_ARGUMENT_INVALID")
    R.require(before_sha != after_sha,
              "REVERIFY_SOURCE_SHA_DID_NOT_CHANGE")
    source = R.source_path(root, code)
    before = N.fingerprint(source)
    R.require(before["sha256"] == after_sha,
              "REVERIFY_SOURCE_SHA_NOT_PINNED")
    backup = work / code.replace(".", "_") / ("preimage-" + before_sha + ".DAT")
    R._no_symlink_parents(backup)
    R.require(backup.is_file() and not backup.is_symlink()
              and R.sha_file(backup) == before_sha,
              "REVERIFY_ORIGINAL_BACKUP_SHA_INVALID")
    slug = code.replace(".", "_") + "-20261113-20261113"
    candidate = work / "candidates" / (slug + "-" + candidate_sha[:16] + ".jsonl")
    R._no_symlink_parents(candidate)
    R.require(candidate.is_file() and not candidate.is_symlink()
              and 0 < candidate.stat().st_size < 256 * 1024
              and R.sha_file(candidate) == candidate_sha,
              "REVERIFY_PRIVATE_CANDIDATE_SHA_INVALID")
    native = []
    with candidate.open("r", encoding="utf-8") as stream:
        for line in stream:
            R.require(len(native) < 241 and len(line) < 2048,
                      "REVERIFY_CANDIDATE_ROW_BOUND_INVALID")
            row = json.loads(line)
            R.require(type(row) is dict and set(row) == FIELDS
                      and row["symbol"] == code,
                      "REVERIFY_CANDIDATE_SCHEMA_INVALID")
            bar = N.make_bar(row["datetime_cn"], row)
            R.require((bar["volume"] > 0) == (bar["amount"] > 0),
                      "REVERIFY_CANDIDATE_TURNOVER_UNPAIRED")
            native.append(bar)
    R.require(len(native) == 241
              and A.classify(native, R.DAY)["grid_status"] ==
                  "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED",
              "REVERIFY_CANDIDATE_241_GRID_INVALID")
    if reader is None:
        try:
            from xtquant import xtdata
            reader = xtdata
        except Exception as exc:
            raise ValueError("REVERIFY_QMT_LOCAL_SDK_UNAVAILABLE") from exc
    local_grid, local_rows = R._explicit_local_clock(root, code, reader)
    R.require(local_grid["grid_status"] ==
              "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED",
              "REVERIFY_PHYSICAL_LOCAL_NOT_241")
    R.require(len(local_rows) == len(native) and all(
        n["ts"] == l["ts"] and all(math.isclose(
            float(n[field]), float(l[field]), rel_tol=1e-8,
            abs_tol=0.001 if field == "amount" else 1e-6)
            for field in N.FIELDS)
        for n, l in zip(native, local_rows)),
        "REVERIFY_CANDIDATE_VS_QMT_VALUES_CHANGED")
    after = N.fingerprint(source)
    R.require(before == after and after["sha256"] == after_sha
              and R.sha_file(backup) == before_sha
              and R.sha_file(candidate) == candidate_sha,
              "REVERIFY_SOURCE_OR_EVIDENCE_CHANGED_DURING_READ")
    report = {
        "format": FORMAT, "status": "NOV13_PRIVATE_REFETCH_EVIDENCE_REVERIFIED",
        "stock": code, "date": R.DAY.isoformat(),
        "original_dat_preimage_sha256": before_sha,
        "post_refetch_dat_sha256": after_sha,
        "private_candidate_sha256": candidate_sha,
        "native_241_bar_count": len(native),
        "physical_DAT_241_clock_verified": True,
        "all_241_private_candidate_vs_local_DAT_OHLCVA_verified": True,
        "source_is_same_QMT_not_independent_official_day": True,
        "independent_official_day_verified": False,
        "purchased_241_semantics_verified": False,
        "QMT_history_download_called": False,
        "market_files_written": False,
        "legacy_month_replacement_authorized": False,
    }
    emit("QMT_NOV13_REFETCH_TRIPLE_SHA_REVERIFY=" +
         json.dumps(report, sort_keys=True))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=R.ROOT)
    ap.add_argument("--code", required=True)
    ap.add_argument("--before-sha", required=True)
    ap.add_argument("--after-sha", required=True)
    ap.add_argument("--candidate-sha", required=True)
    args = ap.parse_args(argv)
    try:
        verify(args.data_dir, args.work, args.code,
               before_sha=args.before_sha,
               after_sha=args.after_sha,
               candidate_sha=args.candidate_sha)
        return 0
    except Exception as exc:
        safe = {
            "REVERIFY_SHA_ARGUMENT_INVALID",
            "REVERIFY_SOURCE_SHA_DID_NOT_CHANGE",
            "REVERIFY_SOURCE_SHA_NOT_PINNED",
            "REVERIFY_ORIGINAL_BACKUP_SHA_INVALID",
            "REVERIFY_PRIVATE_CANDIDATE_SHA_INVALID",
            "REVERIFY_CANDIDATE_ROW_BOUND_INVALID",
            "REVERIFY_CANDIDATE_SCHEMA_INVALID",
            "REVERIFY_CANDIDATE_TURNOVER_UNPAIRED",
            "REVERIFY_CANDIDATE_241_GRID_INVALID",
            "REVERIFY_QMT_LOCAL_SDK_UNAVAILABLE",
            "REVERIFY_PHYSICAL_LOCAL_NOT_241",
            "REVERIFY_CANDIDATE_VS_QMT_VALUES_CHANGED",
            "REVERIFY_SOURCE_OR_EVIDENCE_CHANGED_DURING_READ",
        }
        error = str(exc)
        print(json.dumps({
            "status": "QMT_NOV13_REFETCH_EVIDENCE_REVIEW_REQUIRED",
            "failure_code": error if type(exc) is ValueError and error in safe
                            else "REVERIFY_UNKNOWN_REVIEW_REQUIRED",
            "exception_type": type(exc).__name__,
            "QMT_history_download_called": False,
            "market_files_written": False,
            "legacy_month_replacement_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
