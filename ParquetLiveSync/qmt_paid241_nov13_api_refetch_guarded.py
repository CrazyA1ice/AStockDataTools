#!/usr/bin/env python3
"""Bounded Nov 13 QMT API history refetch into a SHA-pinned PRIVATE candidate.

CAUTION: xtdata.download_history_data writes the QMT terminal's own cache.
It has no documented data_dir argument. This script backs up each original
source .DAT BEFORE the API call, but DOES NOT promise the QMT cache is
untouched, and does not automatically restore it while a terminal is live.
Never touches any market Parquet/H5, purchased data or updater ledger.

By default --download is FALSE (only guarded inventory/preflight). To
actually re-fetch the user must explicitly request --download and
--allow-qmt-cache-mutation. No tick source, no fabricated 09:30.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil

import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N
import qmt_1m_probe as Q


FORMAT = "qmt_nov13_bounded_api_241_refetch_private_candidate_v1"
DAY = date(2026, 11, 13)
SPECIAL = ("000972.SZ", "002623.SZ", "300237.SZ",
           "601326.SH", "688053.SH", "688827.SH")
ALLOWED = tuple(sorted(set(A.ANCHORS + SPECIAL)))
MAX_CODES = 3
MAX_BACKUP_BYTES = 128 * 1024 * 1024
CODE = re.compile(r"^([0-9]{6})\.(SH|SZ)$")
ROOT = Path(__file__).resolve().parent / "work" / "qmt_paid241_nov13_api_refetch"


def require(condition, error):
    if not condition:
        raise ValueError(error)


def sha_file(path):
    with Path(path).open("rb") as f:
        sha = hashlib.sha256()
        for part in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(part)
        return sha.hexdigest()


def _no_symlink_parents(path):
    path = Path(path).absolute()
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ValueError("REFETCH_PATH_LINKED")


def validate(root, work, codes, download, allow_cache_mutation,
             *, allowlist=ALLOWED):
    root, work = Path(root), Path(work)
    require(root.is_dir() and not root.is_symlink(),
            "REFETCH_QMT_ROOT_INVALID")
    _no_symlink_parents(root)
    # The default public CLI is always the original 9-symbol safety list.
    # A separately SHA-authenticated legacy-ledger coordinator may pass a
    # verified per-stock allowlist for a single 3-stock batch. This alone
    # does not enable a download: download + cache opt-in still required.
    require(type(allowlist) is tuple and len(allowlist) <= 6000
            and len(set(allowlist)) == len(allowlist)
            and all(type(c) is str and CODE.fullmatch(c) for c in allowlist),
            "REFETCH_ALLOWLIST_INVALID")
    require(type(codes) is tuple and 1 <= len(codes) <= MAX_CODES
            and len(set(codes)) == len(codes)
            and all(type(c) is str and c in allowlist and CODE.fullmatch(c)
                    for c in codes), "REFETCH_CODES_NOT_ALLOWLISTED")
    require(type(download) is bool and type(allow_cache_mutation) is bool,
            "REFETCH_FLAG_INVALID")
    if download:
        require(allow_cache_mutation, "REFETCH_CACHE_MUTATION_NOT_AUTHORIZED")
    _no_symlink_parents(work)
    require(root.resolve() != work.resolve()
            and root.resolve() not in work.resolve().parents
            and work.resolve() not in root.resolve().parents,
            "REFETCH_WORKSPACE_INSIDE_DATADIR")
    require(not work.exists() or work.is_dir(), "REFETCH_WORKSPACE_INVALID")
    return root, work


def source_path(root, code):
    # SH/SZ flat 1m DAT only, code is already bounded and validated.
    number, market = code.split(".")
    folder = Path(root) / market / "60"
    require(folder.is_dir() and not folder.is_symlink(),
            "REFETCH_ONE_MIN_FOLDER_INVALID")
    paths = (folder / (number + ".DAT"), folder / (code + ".DAT"))
    present = [p for p in paths if p.exists() or p.is_symlink()]
    require(len(present) == 1, "REFETCH_SOURCE_DAT_MISSING_OR_AMBIGUOUS")
    path = present[0]
    require(path.is_file() and not path.is_symlink(),
            "REFETCH_SOURCE_DAT_INVALID")
    return path


def preflight(root, codes):
    """Obtain each DAT pre-image identity BEFORE any SDK history mutation."""
    out = {}
    for code in codes:
        p = source_path(root, code)
        evidence = N.fingerprint(p)
        require(evidence["bytes"] <= MAX_BACKUP_BYTES,
                "REFETCH_SOURCE_TOO_LARGE")
        out[code] = {"path": p, "fingerprint": evidence}
    return out


def snapshot_original(code, entry, work):
    """Exclusive create; SHA verify snapshot and original again."""
    folder = Path(work) / code.replace(".", "_")
    _no_symlink_parents(folder)
    folder.mkdir(parents=True, exist_ok=True)
    # The first history download can replace the DAT and therefore change
    # its SHA. A second run must NOT treat that new SHA as a fresh original
    # and silently create another backup/download cycle. Any artifact in the
    # stock-specific preimage folder requires explicit human review.
    require(not any(folder.iterdir()), "REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED")
    dest = folder / ("preimage-" + entry["fingerprint"]["sha256"] + ".DAT")
    _no_symlink_parents(dest)
    require(not dest.exists(), "REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED")
    source = entry["path"]
    with source.open("rb") as input_stream, dest.open("xb") as output:
        shutil.copyfileobj(input_stream, output, length=1024*1024)
        output.flush()
        os.fsync(output.fileno())
    require(sha_file(dest) == entry["fingerprint"]["sha256"]
            and N.fingerprint(source) == entry["fingerprint"],
            "REFETCH_BACKUP_OR_SOURCE_SHA_CHANGED")
    return dest


def _explicit_local_clock(root, code, sdk):
    data = sdk.get_local_data(
        field_list=list(N.FIELDS)+["time"], stock_list=[code],
        period="1m", start_time="20261113000000",
        end_time="20261113235959", count=-1,
        dividend_type="none", fill_data=False, data_dir=str(root))
    rows, shape = N.normalize(data, code)
    require(shape in ("XT_FIELD_BY_STOCK_TIMES", "XT_STOCK_FRAME"),
            "REFETCH_LOCAL_AFTER_SDK_UNSUPPORTED")
    return A.classify(rows, DAY), rows


def api_response_to_rows(result, code):
    require(type(result) is dict and code in result,
            "REFETCH_API_STOCK_MISSING")
    bars = Q.normalize_frame(result[code], code, DAY, DAY)
    data = [{
        "ts": int(datetime.fromisoformat(item["datetime_cn"]).timestamp()*1000),
        **{field: float(item[field]) for field in N.FIELDS}}
        for item in bars]
    require(len(data) <= 241, "REFETCH_API_UNEXPECTED_BAR_COUNT")
    return bars, A.classify(data, DAY)


def run(root, work, codes=A.ANCHORS, *, download=False,
        allow_cache_mutation=False, allowlist=ALLOWED,
        expected_source_shas=None, xtdata=None, emit=print):
    """Only 2026-11-13; re-download changes QMT cache, NOT market storage."""
    root, work = validate(root, work, codes, download, allow_cache_mutation,
                          allowlist=allowlist)
    baseline = preflight(root, codes)
    if expected_source_shas is not None:
        require(type(expected_source_shas) is dict
                and set(expected_source_shas) == set(codes)
                and all(type(value) is str and len(value) == 64
                        and all(ch in "0123456789abcdef" for ch in value)
                        for value in expected_source_shas.values()),
                "REFETCH_EXPECTED_SOURCE_SHAS_INVALID")
        require(all(baseline[code]["fingerprint"]["sha256"] ==
                    expected_source_shas[code] for code in codes),
                "REFETCH_DAT_CHANGED_SINCE_LEDGER_PLAN")
    if not download:
        summary = {"format": FORMAT, "status": "REFETCH_PREFLIGHT_ONLY",
                   "codes": list(codes), "date": DAY.isoformat(),
                   "QMT_download_called": False, "qmt_cache_may_be_modified": False,
                   "market_files_written": False,
                   "purchased_241_semantics_verified": False,
                   "legacy_month_replacement_authorized": False}
        emit("QMT_NOV13_API_REFETCH_SUMMARY=" + json.dumps(summary, sort_keys=True))
        return summary
    if xtdata is None:
        try:
            from xtquant import xtdata as module
            xtdata = module
        except Exception as exc:
            raise ValueError("REFETCH_XTQUANT_IMPORT_UNAVAILABLE") from exc
    # All snapshots created before the FIRST download. A mismatch aborts.
    saved = {}
    for code in codes:
        saved[code] = snapshot_original(code, baseline[code], work)
    outcomes = []
    for code in codes:
        original = baseline[code]["fingerprint"]
        source = baseline[code]["path"]
        # No second call after a mutated QMT DAT from an earlier interrupted
        # attempt. Never silently overwrite an existing backup/pre-image.
        require(N.fingerprint(source) == original,
                "REFETCH_SOURCE_CHANGED_BEFORE_API")
        before_grid, _before_rows = _explicit_local_clock(root, code, xtdata)
        require(N.fingerprint(source) == original,
                "REFETCH_SOURCE_CHANGED_BEFORE_API")
        if before_grid["grid_status"] == "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED":
            outcomes.append({
                "stock": code, "date": DAY.isoformat(),
                "status": "ALREADY_LOCAL_EXACT_241_NO_DOWNLOAD",
                "before_dat_sha256": original["sha256"],
                "after_dat_sha256": original["sha256"],
                "qmt_dat_changed_by_api": False, "QMT_download_called": False,
                "api_bars": None,
                "post_download_explicit_dat_bars": before_grid["bars"],
                "post_download_explicit_dat_grid_status": before_grid["grid_status"],
                "candidate_private_sha256": None,
                "candidate_is_private_and_uncertified": True,
                "official_day_ohlcva_verified": False,
                "purchased_241_semantics_verified": False,
            })
            emit("QMT_NOV13_API_REFETCH_STOCK=" +
                 json.dumps(outcomes[-1], sort_keys=True))
            continue
        # Official xtdata API: no data_dir kwarg, writes terminal-managed DAT.
        # incrementally=False to request history, not only the last suffix.
        # Some client variants reject this flag; then FAIL CLOSED.
        xtdata.download_history_data(
            code, period="1m", start_time="20261113",
            end_time="20261113", incrementally=False)
        response = xtdata.get_market_data_ex(
            field_list=list(N.FIELDS), stock_list=[code], period="1m",
            start_time="20261113", end_time="20261113", count=-1,
            dividend_type="none", fill_data=False)
        rows, grid = api_response_to_rows(response, code)
        after = N.fingerprint(source)
        # The API could return 241 bars from some cache independent from
        # our explicitly inspected DAT directory. Treat this as provisional,
        # not as proof that the physical local DAT is now 241.
        local_grid, physical_rows = _explicit_local_clock(root, code, xtdata)
        require(N.fingerprint(source) == after,
                "REFETCH_SOURCE_CHANGED_DURING_POST_READ")
        require(original != after
                or local_grid["grid_status"] !=
                    "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED",
                "REFETCH_GRID_CHANGED_WITHOUT_DAT_PROVENANCE")
        exact = (grid["grid_status"] ==
                 "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED"
                 and local_grid["grid_status"] ==
                 "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED")
        candidate = None
        two_api_values_consistent = False
        if exact:
            # Two independently requested SDK return paths must agree on
            # every original 241 bar and all six raw values. Two QMT
            # endpoints do NOT count as independent vendor evidence.
            api_rows = [{
                "ts": int(datetime.fromisoformat(row["datetime_cn"]).timestamp()*1000),
                **{field: float(row[field]) for field in N.FIELDS}}
                for row in rows]
            two_api_values_consistent = (
                len(api_rows) == len(physical_rows) == 241
                and all(
                    a["ts"] == b["ts"] and all(
                        math.isclose(float(a[field]), float(b[field]),
                                     rel_tol=1e-8,
                                     abs_tol=0.001 if field == "amount" else 1e-6)
                        for field in N.FIELDS)
                    for a, b in zip(api_rows, physical_rows))
            )
            if two_api_values_consistent:
                # Original API rows only, no interpolation and no main DB.
                candidate = Q.write_private(work / "candidates", code, rows, DAY, DAY)
        outcomes.append({
            "stock": code, "date": DAY.isoformat(),
            "before_dat_sha256": original["sha256"],
            "after_dat_sha256": after["sha256"],
            "qmt_dat_changed_by_api": original != after,
            "backup_preimage_sha256": sha_file(saved[code]),
            "before_explicit_dat_grid_status": before_grid["grid_status"],
            "QMT_download_called": True,
            "api_bars": grid["bars"],
            "api_grid_status": grid["grid_status"],
            "post_download_explicit_dat_bars": local_grid["bars"],
            "post_download_explicit_dat_grid_status": local_grid["grid_status"],
            "two_qmt_api_paths_all_241_values_consistent": two_api_values_consistent,
            "candidate_private_sha256": candidate["sha256"] if candidate else None,
            "candidate_is_private_and_uncertified": True,
            "official_day_ohlcva_verified": False,
            "purchased_241_semantics_verified": False,
        })
        emit("QMT_NOV13_API_REFETCH_STOCK=" + json.dumps(
            outcomes[-1], ensure_ascii=False, sort_keys=True))
    summary = {
        "format": FORMAT, "status": "BOUNDED_QMT_API_REFETCH_PRIVATE_ONLY",
        "date": DAY.isoformat(), "requested_codes": list(codes),
        "completed_codes": len(outcomes), "codes_with_exact_241_post_refetch":
            sum(item["candidate_private_sha256"] is not None for item in outcomes),
        "results": outcomes,
        "QMT_download_called": any(r["QMT_download_called"] for r in outcomes),
        "qmt_cache_may_be_modified": True,
        "other_QMT_cache_files_not_audited": True,
        "original_dat_preimages_saved_in_private_workspace": True,
        "market_files_written": False,
        "purchased_241_semantics_verified": False,
        "legacy_month_replacement_authorized": False,
    }
    emit("QMT_NOV13_API_REFETCH_SUMMARY=" +
         json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=ROOT)
    ap.add_argument("--codes", default=",".join(A.ANCHORS),
                    help="1..3 from 3 anchors plus six verified Nov13 anomalies")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--allow-qmt-cache-mutation", action="store_true",
                    help="Acknowledges history download may modify QMT client DAT")
    args = ap.parse_args(argv)
    codes = tuple(args.codes.split(","))
    try:
        run(args.data_dir, args.work, codes, download=args.download,
            allow_cache_mutation=args.allow_qmt_cache_mutation)
        return 0
    except Exception as exc:
        safe = {
            "REFETCH_PATH_LINKED", "REFETCH_QMT_ROOT_INVALID",
            "REFETCH_CODES_NOT_ALLOWLISTED", "REFETCH_ALLOWLIST_INVALID",
            "REFETCH_FLAG_INVALID",
            "REFETCH_CACHE_MUTATION_NOT_AUTHORIZED",
            "REFETCH_WORKSPACE_INSIDE_DATADIR",
            "REFETCH_WORKSPACE_INVALID", "REFETCH_ONE_MIN_FOLDER_INVALID",
            "REFETCH_SOURCE_DAT_MISSING_OR_AMBIGUOUS",
            "REFETCH_SOURCE_DAT_INVALID", "REFETCH_SOURCE_TOO_LARGE",
            "REFETCH_BACKUP_EXISTS_REVIEW_REQUIRED",
            "REFETCH_BACKUP_OR_SOURCE_SHA_CHANGED",
            "REFETCH_XTQUANT_IMPORT_UNAVAILABLE",
            "REFETCH_SOURCE_CHANGED_BEFORE_API",
            "REFETCH_API_STOCK_MISSING", "REFETCH_API_UNEXPECTED_BAR_COUNT",
            "REFETCH_LOCAL_AFTER_SDK_UNSUPPORTED",
            "REFETCH_SOURCE_CHANGED_DURING_POST_READ",
            "REFETCH_GRID_CHANGED_WITHOUT_DAT_PROVENANCE",
            "REFETCH_EXPECTED_SOURCE_SHAS_INVALID",
            "REFETCH_DAT_CHANGED_SINCE_LEDGER_PLAN",
        }
        value = str(exc)
        print(json.dumps({
            "status": "QMT_NOV13_REFETCH_REVIEW_REQUIRED",
            "failure_code": value if type(exc) is ValueError and value in safe
                            else "REFETCH_UNKNOWN_ERROR_REVIEW_REQUIRED",
            "exception_type": type(exc).__name__,
            "QMT_cache_may_have_been_modified": args.download,
            "market_files_written": False,
            "legacy_month_replacement_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
