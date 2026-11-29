#!/usr/bin/env python3
"""Three-stock, 8-date QMT native 241 vs legacy 240 *diagnostic* comparison.

The only source comparison is QMT 241 folded IN MEMORY to legacy 240
end-of-minute labels. No prices are printed, no source is written, and a
match does NOT independently prove the official DAY or purchased semantics.
Does not run QMT download, subscribe, or parse tick files.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
import math
from pathlib import Path

import pyarrow.parquet as pq

import census_paid241_nov_native_dat_readonly as C
import local_layout as L
import market_month_storage as S
import probe_paid241_nov_missing_native_cache_readonly as A
import qmt_local_dat_241_native_readonly as N
import reconcile_paid241_native_dat_legacy_stockdays_readonly as R


FORMAT = "astock_nov_8date_three_anchor_native241_vs_legacy240_values_readonly_v1"
DAYS = A.DAYS[1:]
ANCHORS = A.ANCHORS
PRICE_ABS = 0.005
VOLUME_ABS = 0.000001
AMOUNT_ABS = 0.001
RTOL = 1e-8
TOLS = {"open": PRICE_ABS, "high": PRICE_ABS, "low": PRICE_ABS,
        "close": PRICE_ABS, "volume": VOLUME_ABS, "amount": AMOUNT_ABS}
FULL_240 = sorted(A.P.GRID)[1:]
# Pure ratio hypotheses; no transformation is ever applied to source files.
VOLUME_FACTORS = (0.0001, 0.001, 0.01, 0.1, 1., 10., 100., 1000., 10000.)
VOLUME_FACTOR_REL_TOL = 0.002
VOLUME_FACTOR_MIN_PAIRS = 100
VOLUME_FACTOR_MIN_FIT = 0.96
VOLUME_FACTOR_MIN_SEPARATION = 0.15


def _assert(condition, why):
    if not condition:
        raise ValueError(why)


def _read_legacy_anchors(workspace, day, source_sha):
    """Read original one-day Parquet in bounded batches; retain 3x240 rows."""
    base = Path(workspace) / "daily"
    path = base / (day + ".parquet")
    receipt_path = base / (day + ".json")
    _assert(base.is_dir() and not base.is_symlink()
            and path.is_file() and not path.is_symlink()
            and receipt_path.is_file() and not receipt_path.is_symlink(),
            "VALUE_PILOT_LEGACY_DAY_MISSING_OR_LINKED")
    receipt = S._json(receipt_path)
    _assert(receipt.get("format") == "one_command_qmt_market_update_v1"
            and receipt.get("date") == day
            and receipt.get("sha256") == source_sha
            and receipt.get("minute_grid_contract") is None
            and type(receipt.get("rows")) is int and receipt["rows"] > 0
            and type(receipt.get("stock_days_accepted")) is int
            and receipt["rows"] == receipt["stock_days_accepted"]*240,
            "VALUE_PILOT_LEGACY_DAY_RECEIPT_INVALID")
    _assert(L.hash_file(path) == source_sha,
            "VALUE_PILOT_LEGACY_DAY_SHA_CHANGED")
    collected = {code: [] for code in ANCHORS}
    allowed = set(collected)
    pf = pq.ParquetFile(path)
    try:
        _assert(pf.schema_arrow == S.SCHEMA
                and pf.metadata.num_rows == receipt["rows"],
                "VALUE_PILOT_LEGACY_DAY_FOOTER_INVALID")
        for batch in pf.iter_batches(
                columns=["ts", "symbol", *N.FIELDS],
                batch_size=65536, use_threads=False):
            fields = batch.to_pydict()
            for i, raw_code in enumerate(fields["symbol"]):
                if not isinstance(raw_code, str):
                    continue
                symbol = L.normal_symbol(raw_code)
                if len(symbol) != 8 or symbol[:2] not in ("SH", "SZ"):
                    continue
                code = symbol[2:] + "." + symbol[:2]
                if code not in allowed:
                    continue
                ts = fields["ts"][i]
                _assert(type(ts) is int, "VALUE_PILOT_LEGACY_ANCHOR_TS_INVALID")
                row = {"ts": ts}
                for name in N.FIELDS:
                    raw = fields[name][i]
                    _assert(raw is not None and math.isfinite(float(raw)),
                            "VALUE_PILOT_LEGACY_ANCHOR_VALUE_INVALID")
                    row[name] = float(raw)
                collected[code].append(row)
    finally:
        pf.close()
    _assert(L.hash_file(path) == source_sha,
            "VALUE_PILOT_LEGACY_DAY_SHA_CHANGED")
    for code, rows in collected.items():
        if not rows:
            continue
        rows.sort(key=lambda x: x["ts"])
        dates = [datetime.fromtimestamp(r["ts"]/1000, N.CN) for r in rows]
        _assert(all(d.date().isoformat() == day and
                    d.second == 0 and d.microsecond == 0 for d in dates),
                "VALUE_PILOT_LEGACY_DAY_TIME_INVALID")
        _assert(len(set(r["ts"] for r in rows)) == len(rows),
                "VALUE_PILOT_LEGACY_DUPLICATE_MINUTE")
    return collected


def _native_for_anchors(datadir, *, reader=None):
    """One bounded xtdata call per original reference anchor, guarded by SHA."""
    root = Path(datadir)
    _assert(root.is_dir() and not root.is_symlink(),
            "VALUE_PILOT_DAT_ROOT_INVALID")
    if reader is None:
        try:
            from xtquant import xtdata
            reader = xtdata.get_local_data
        except Exception as exc:
            raise ValueError("VALUE_PILOT_XTQUANT_IMPORT_FAILED") from exc
    output = {}
    for code in ANCHORS:
        path = A.source_path(root, code)
        if not path.is_file() or path.is_symlink():
            output[code] = None
            continue
        before = N.fingerprint(path)
        try:
            try:
                result = reader(field_list=list(N.FIELDS)+["time"],
                                stock_list=[code], period="1m",
                                start_time="20261116000000",
                                end_time="20261125235959", count=-1,
                                dividend_type="none", fill_data=False,
                                data_dir=str(root))
                rows, mode = N.normalize(result, code)
            except Exception:
                rows, mode = None, "SDK_SCHEMA_UNAVAILABLE"
            if mode not in ("XT_FIELD_BY_STOCK_TIMES", "XT_STOCK_FRAME"):
                output[code] = None
            else:
                if any(datetime.fromtimestamp(row["ts"]/1000, N.CN).date()
                       not in DAYS for row in rows):
                    raise ValueError("VALUE_PILOT_QMT_OUT_OF_DATE_WINDOW")
                if any((r["volume"] > 0) != (r["amount"] > 0)
                       for r in rows):
                    raise ValueError("VALUE_PILOT_QMT_TURNOVER_UNPAIRED")
                output[code] = rows
        finally:
            after = N.fingerprint(path)
            if before != after:
                raise ValueError("VALUE_PILOT_DAT_CHANGED_DURING_READ")
    return output


def diagnose_volume_factor(folded, legacy):
    """Evidence: legacy_240_volume approximately native_241_folded_volume*factor.

    Only counts and one whitelisted hypothesis factor are disclosed. We do
    not infer units from field names or call any price/market API here.
    """
    if len(folded) != len(legacy) or len(folded) != 240:
        raise ValueError("VALUE_PILOT_FACTOR_ROW_COUNT_INVALID")
    paired = []
    zeros_unpaired = 0
    for left, right in zip(folded, legacy):
        qmt, old = float(left["volume"]), float(right["volume"])
        if not (math.isfinite(qmt) and math.isfinite(old)
                and qmt >= 0 and old >= 0):
            raise ValueError("VALUE_PILOT_FACTOR_INVALID_VOLUME")
        if (qmt > 0) != (old > 0):
            zeros_unpaired += 1
        elif qmt > 0:
            paired.append((qmt, old))
    base = {"direction": "legacy_240_volume_equals_folded_native_volume_times_factor",
            "positive_pairs": len(paired),
            "unpaired_zero_minute_count": zeros_unpaired,
            "ratio_hypothesis_not_source_certification": True}
    if len(paired) < VOLUME_FACTOR_MIN_PAIRS or zeros_unpaired:
        return {**base, "status": "INSUFFICIENT_OR_ZERO_PATTERN_DISAGREEMENT",
                "candidate_factor": None}
    ranked = []
    for factor in VOLUME_FACTORS:
        hits = sum(math.isclose(old, qmt * factor,
                                rel_tol=VOLUME_FACTOR_REL_TOL,
                                abs_tol=VOLUME_ABS)
                   for qmt, old in paired)
        ranked.append((hits, factor))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    best, second = ranked[0], ranked[1]
    fit = best[0] / len(paired)
    other = second[0] / len(paired)
    if fit < VOLUME_FACTOR_MIN_FIT or fit-other < VOLUME_FACTOR_MIN_SEPARATION:
        return {**base, "status": "RATIO_UNRESOLVED_OR_NOT_SINGLE_FACTOR",
                "candidate_factor": None,
                "best_fit_count": best[0], "runner_up_fit_count": second[0]}
    return {**base, "status": "HIGH_FIT_WHITELISTED_RATIO_DIAGNOSTIC_ONLY",
            "candidate_factor": best[1], "best_fit_count": best[0],
            "runner_up_fit_count": second[0],
            "scaled_mismatched_240_minute_count": sum(
                not math.isclose(float(a["volume"]) * best[1],
                                 float(b["volume"]), rel_tol=VOLUME_FACTOR_REL_TOL,
                                 abs_tol=VOLUME_ABS)
                for a, b in zip(folded, legacy))}


def compare_day(native, legacy, day, code):
    """Never grant certification; report per-field mismatch BAR counts only."""
    if not legacy:
        return {"status": "LEGACY_ANCHOR_NOT_ACCEPTED"}
    if len(legacy) != 240:
        return {"status": "LEGACY_ANCHOR_NOT_240"}
    old_clock = [(datetime.fromtimestamp(r["ts"]/1000, N.CN).hour,
                  datetime.fromtimestamp(r["ts"]/1000, N.CN).minute)
                 for r in legacy]
    if old_clock != FULL_240:
        return {"status": "LEGACY_240_LABEL_GRID_DIFFERENT_NOT_COMPARED"}
    if native is None:
        return {"status": "QMT_NATIVE_DAT_OR_SDK_UNAVAILABLE"}
    grid = A.classify(native, day)
    if grid["grid_status"] != "NATIVE_LOCAL_EXACT_241_DATE_GRID_UNCALIBRATED":
        return {"status": "QMT_NATIVE_NOT_EXACT_241"}
    selected = [r for r in native
                if datetime.fromtimestamp(r["ts"]/1000, N.CN).date() == day]
    input_rows = [{"ts": r["ts"], "symbol": L.normal_symbol(code),
                   **{name: r[name] for name in N.FIELDS}}
                  for r in selected]
    try:
        folded, fold_kind = S._fold_241_day(input_rows, 0, "2026-11")
    except (ValueError, TypeError, ArithmeticError):
        return {"status": "NATIVE_241_IN_MEMORY_FOLD_REVIEW_REQUIRED"}
    if [x["ts"] for x in folded] != [x["ts"] for x in legacy]:
        return {"status": "FOLDED_240_TIMESTAMPS_DIFFER"}
    mismatched = {
        name: sum(not math.isclose(float(a[name]), float(b[name]),
                                   rel_tol=RTOL, abs_tol=TOLS[name])
                  for a, b in zip(folded, legacy))
        for name in N.FIELDS
    }
    status = ("FOLDED_241_VS_LEGACY_240_WITHIN_PILOT_TOLERANCE"
              if not any(mismatched.values())
              else "FOLDED_241_VS_LEGACY_240_VALUES_DIFFER")
    return {
        "status": status,
        "fold_kind": fold_kind,
        "legacy_240_bar_count": len(legacy),
        "native_241_bar_count": len(selected),
        "per_field_mismatched_minute_bars": mismatched,
        "volume_scale_probe": diagnose_volume_factor(folded, legacy),
        "independent_official_day_verified": False,
        "purchased_price_or_amount_scaling_verified": False,
    }


def run(root, workspace, datadir, *, reader=None, emit=print):
    """Anchor-only diagnostic; nothing in this output permits migration."""
    old, ids, target = R._load_ledger(root, workspace)
    days = {}
    for day in DAYS:
        daystr = day.isoformat()
        days[daystr] = _read_legacy_anchors(workspace, daystr, ids[daystr])
    _assert(L.hash_file(target) == old["sha256"],
            "VALUE_PILOT_OLD_MONTH_SHA_CHANGED")
    native = _native_for_anchors(datadir, reader=reader)
    by_day = {}
    by_status = Counter()
    for day in DAYS:
        key = day.isoformat()
        stocks = {}
        for code in ANCHORS:
            result = compare_day(native[code], days[key][code], day, code)
            stocks[code] = result
            by_status[result["status"]] += 1
        by_day[key] = stocks
    # Source status cannot change after reading original 240 snapshots.
    R.verify_legacy_snapshot_unchanged(root, workspace, old["sha256"])
    report = {
        "format": FORMAT, "status": "ANCHOR_FOLDED_NATIVE_VS_LEGACY_DIAGNOSTIC_ONLY",
        "stocks": list(ANCHORS), "dates": list(by_day),
        "stock_day_diagnostic_counts": dict(sorted(by_status.items())),
        "per_date": by_day,
        "old_240_ledger_and_daily_sha_verified": True,
        "native_DAT_pre_post_sha_verified_for_read_sources": True,
        "qmt_history_download_called": False,
        "market_files_written": False,
        "official_day_source_verified": False,
        "independent_purchased_241_calibration_verified": False,
        "full_legacy_stockdays_value_certified": False,
        "migration_apply_authorized": False,
    }
    emit("QMT_PAID241_NOV_NATIVE_LEGACY_VALUES_DIAGNOSTIC=" +
         json.dumps(report, sort_keys=True))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--workspace", required=True, type=Path)
    ap.add_argument("--data-dir", required=True, type=Path)
    args = ap.parse_args(argv)
    try:
        run(args.root, args.workspace, args.data_dir)
        return 0
    except Exception as exc:
        safe = {
            "VALUE_PILOT_LEGACY_DAY_MISSING_OR_LINKED",
            "VALUE_PILOT_LEGACY_DAY_RECEIPT_INVALID",
            "VALUE_PILOT_LEGACY_DAY_SHA_CHANGED",
            "VALUE_PILOT_LEGACY_DAY_FOOTER_INVALID",
            "VALUE_PILOT_LEGACY_ANCHOR_TS_INVALID",
            "VALUE_PILOT_LEGACY_ANCHOR_VALUE_INVALID",
            "VALUE_PILOT_LEGACY_DAY_TIME_INVALID",
            "VALUE_PILOT_LEGACY_DUPLICATE_MINUTE",
            "VALUE_PILOT_DAT_ROOT_INVALID",
            "VALUE_PILOT_XTQUANT_IMPORT_FAILED",
            "VALUE_PILOT_QMT_OUT_OF_DATE_WINDOW",
            "VALUE_PILOT_QMT_TURNOVER_UNPAIRED",
            "VALUE_PILOT_DAT_CHANGED_DURING_READ",
            "VALUE_PILOT_OLD_MONTH_SHA_CHANGED",
        }
        value = str(exc)
        print(json.dumps({
            "status": "VALUE_PILOT_READONLY_REVIEW_REQUIRED",
            "failure_code": value if type(exc) is ValueError and value in safe
                            else "VALUE_PILOT_UNKNOWN_REVIEW_REQUIRED",
            "exception_type": type(exc).__name__,
            "market_files_written": False,
            "migration_apply_authorized": False,
        }, sort_keys=True))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
