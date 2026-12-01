#!/usr/bin/env python3
"""Build ONE complete Nov-2026 paid-241 candidate in existing QMT PRIVATE work.

Formal D:/stock/AllCycleAStockData/1min/2026-11.parquet and all H5,
higher cycles and scheduler are NEVER modified by this tool. It consumes:
 - the SHA-pinned 241 QMT bridge for Nov 02-12 (not the legacy 240 month);
 - actual receipt-and-SHA-verified paid-calibrated QMT overlay for Nov 13-26.

The selection is strict: original paid physical 240 ledger stockdays must
equal the exact union of those two DISJOINT preferred 241 sources. No 240
source is ever copied into the candidate. All eight fields and exact 241
time labels are verified. One temporary preflight file is written and sealed
under ParquetLiveSync/work/qmt_backtest_bulk/repair_241_month only.

This is a staging artifact, not a second production database. Even with
100% bars, independent official DAY semantics / higher-cycle checks and
atomic old-file backup+rollback are separate explicit gates.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import json
import os
import shutil

import paid241_repair_inventory_readonly as I

FORMAT = "paid241_nov_canonical_private_candidate_v1"
MONTH = "2026-11"
CUT = "2026-11-13"
EXPECTED_STOCKDAYS = 99098
EXPECTED_ROWS = EXPECTED_STOCKDAYS * 241


def split_sources(expected, bridge, overlay):
    """Pure fail-closed 11/02-12 bridge + 11/13+ calibrated overlay plan."""
    I.require(isinstance(expected, set) and expected and
              all(isinstance(k, tuple) and len(k) == 2 and k[0][:7] == MONTH
                  and k[1][:2] in ("SH", "SZ") and len(k[1]) == 8
                  for k in expected), "NOV_CANDIDATE_EXPECTED_STOCKDAYS_INVALID")
    early = {k for k in expected if k[0] < CUT}
    late = expected - early
    chosen_bridge = early & bridge
    chosen_overlay = late & overlay
    I.require(chosen_bridge == early, "NOV_CANDIDATE_EARLY_BRIDGE_MISSING")
    I.require(chosen_overlay == late, "NOV_CANDIDATE_LATE_OVERLAY_MISSING")
    I.require(not (chosen_bridge & chosen_overlay)
              and len(chosen_bridge) + len(chosen_overlay) == len(expected),
              "NOV_CANDIDATE_STOCKDAY_SOURCE_CONFLICT")
    return chosen_bridge, chosen_overlay


def provenance(root, workspace, stage, work):
    """Pin old market SHA, both 241 sources, all overlay private shard grids."""
    import local_layout as L
    import market_month_storage as S
    import qmt_backtest_bulk_private as Q
    root, workspace, stage = map(Path, (root, workspace, stage))
    work = Q.check_work(work)
    old, sha = I.old_month(root, workspace, MONTH)
    I.require(len(old) == EXPECTED_STOCKDAYS and
              sha == "2a04ebf7ab69002834ba48a20208d4db1c8c247caf2f6b4a40808565a6990c82",
              "NOV_CANDIDATE_REAL_OLD_240_MONTH_SHA_OR_CARDINALITY_DRIFT")
    bridge, identity = I.pinned_bridge_sources(root, stage)
    overlays, receipt_count = I.verified_overlay_sources(root, work)
    early, late = split_sources(old, bridge, overlays)
    return {"root": root, "workspace": workspace, "stage": stage, "work": work,
            "old_keys": old, "early": early, "late": late,
            "old_sha": sha, "bridge_identity": identity,
            "verified_overlay_receipts": receipt_count}


def public_plan(doc):
    return {"format": FORMAT, "month": MONTH,
            "nov_last_day_in_old_240_source": max(d for d, _ in doc["old_keys"]),
            "nov_27_and_nov_30_not_yet_claimed_or_included": True,
            "source_early_bridge_stockdays": len(doc["early"]),
            "source_late_overlay_stockdays": len(doc["late"]),
            "total_exact_241_stockdays": len(doc["old_keys"]),
            "expected_rows": EXPECTED_ROWS,
            "old_240_physical_sha256": doc["old_sha"],
            "pinned_bridge_identity_sha256": doc["bridge_identity"],
            "verified_overlay_receipts": doc["verified_overlay_receipts"],
            "target_kind": "EXISTING_QMT_WORK_PRIVATE_CANDIDATE_ONLY",
            "source_values_match_official_day_verified": False,
            "can_replace_formal_parquet": False,
            "market_files_written": False, "market_task_changed": False,
            "status": "NOV_PAID241_PRIVATE_CANDIDATE_PLAN"}


def _index_overlay(work, late):
    """Index only signed later Nov stockdays, without loading whole tables."""
    import qmt_backtest_calibrated_overlay as O
    import local_layout as L
    folder = work / "overlay" / "1min"
    I.require(folder.is_dir() and not folder.is_symlink(),
              "NOV_CANDIDATE_OVERLAY_FOLDER_MISSING")
    index = {}
    for receipt_path in folder.glob("*.receipt.json"):
        receipt = O._load(receipt_path)
        if receipt.get("format") != O.FORMAT or not receipt.get("accepted_days"):
            continue
        symbol = L.normal_symbol(receipt.get("stock"))
        for day in receipt["accepted_days"]:
            key = (day, symbol)
            if key not in late:
                continue
            I.require(key not in index,
                      "NOV_CANDIDATE_OVERLAPPING_LATE_OVERLAY_RECEIPTS")
            index[key] = (receipt_path, receipt)
    I.require(set(index) == late, "NOV_CANDIDATE_LATE_RECEIPT_MISSING")
    return index


def _read_overlay_stockday(path, receipt, symbol, day, *, cal_sha):
    """Verify every selected file SHA and 241 grid before contributing rows."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    import local_layout as L
    import qmt_backtest_bulk_private as Q
    import qmt_backtest_calibrated_overlay as O
    from qmt_1m_pipeline import PRIVATE_SCHEMA
    I.require(path.is_file() and not path.is_symlink()
              and receipt.get("status") == "CALIBRATED_ANCHOR_CATEGORY_ONLY"
              and receipt.get("calibration_sha256") == cal_sha
              and receipt.get("native_0930_preserved") is True
              and receipt.get("volume_factor") == 100.0
              and receipt.get("amount_factor") == 1.0
              and receipt.get("stock") == symbol[2:] + "." + symbol[:2]
              and day in receipt.get("accepted_days", ())
              and receipt.get("market_files_written") is False
              and receipt.get("rows") == 241 * len(receipt["accepted_days"])
              and Q.sha_file(path) == receipt.get("sha256"),
              "NOV_CANDIDATE_OVERLAY_SHA_OR_PAID_GATE_DRIFT")
    reader = pq.ParquetFile(path)
    try:
        I.require(reader.schema_arrow == PRIVATE_SCHEMA
                  and reader.metadata.num_rows == receipt["rows"],
                  "NOV_CANDIDATE_OVERLAY_SCHEMA_OR_ROWCOUNT_DRIFT")
        # Bound per-stock QMT shards; never load an entire market month.
        I.require(receipt["rows"] <= 241 * 62,
                  "NOV_CANDIDATE_OVERLAY_STOCK_SHARD_TOO_LARGE")
        all_rows = reader.read().to_pylist()
    finally:
        reader.close()
    I.require(Q.sha_file(path) == receipt["sha256"],
              "NOV_CANDIDATE_OVERLAY_SHA_CHANGED_DURING_READ")
    chosen = [r for r in all_rows if
              L.market_ts_day(r["ts"]).isoformat() == day]
    I.require(len(chosen) == 241 and all(
              L.normal_symbol(r["symbol"]) == symbol for r in chosen),
              "NOV_CANDIDATE_SELECTED_LATE_STOCKDAY_INCOMPLETE")
    chosen.sort(key=lambda x: x["ts"])
    keys = I.stockday_counts_from_rows(
        ((r["ts"], r["symbol"]) for r in chosen), MONTH, old=False)
    I.require(keys == {(day, symbol)},
              "NOV_CANDIDATE_SELECTED_LATE_DAY_241_GRID_INVALID")
    return pa.Table.from_pylist(chosen, schema=PRIVATE_SCHEMA)


def _bridge_indices(receipt, early):
    """One or more authenticated bridge row groups per stock in O(groups)."""
    selected_symbols = {symbol for _, symbol in early}
    index = defaultdict(list)
    for i, item in enumerate(receipt["groups"]):
        symbol = item["symbol"]
        I.require(type(symbol) is str and len(symbol) == 8,
                  "NOV_CANDIDATE_PINNED_GROUP_SYMBOL_INVALID")
        if symbol in selected_symbols:
            index[symbol].append((i, item))
    return index


def validate_stock_ohlcva(table):
    """Arrow-vectorized geometry check, including real nonzero amount/volume pairing."""
    import pyarrow.compute as pc
    I.require(table.schema.names ==
              ["ts", "symbol", "open", "high", "low", "close",
               "volume", "amount"], "NOV_CANDIDATE_BAD_FIELD_ORDER")
    for field in ("open", "high", "low", "close", "volume", "amount"):
        I.require(pc.all(pc.is_finite(table[field])).as_py() is True,
                  "NOV_CANDIDATE_NONFINITE_OHLCVA")
    for field in ("open", "high", "low", "close"):
        I.require(pc.all(pc.greater(table[field], 0.)).as_py() is True,
                  "NOV_CANDIDATE_NONPOSITIVE_PRICE")
    high = pc.max_element_wise(table["open"], table["close"])
    low = pc.min_element_wise(table["open"], table["close"])
    I.require(pc.all(pc.greater_equal(table["high"], high)).as_py() is True
              and pc.all(pc.less_equal(table["low"], low)).as_py() is True
              and pc.all(pc.greater_equal(table["volume"], 0.)).as_py() is True
              and pc.all(pc.greater_equal(table["amount"], 0.)).as_py() is True
              and pc.all(pc.equal(pc.greater(table["volume"], 0.),
                                  pc.greater(table["amount"], 0.))).as_py()
                     is True, "NOV_CANDIDATE_OHLCVA_GEOMETRY_OR_PAIR_INVALID")


def _build(doc, candidate, cal_sha, emit=print):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import market_month_storage as S
    import local_layout as L
    import qmt_1m_private_month_bridge as B
    import qmt_backtest_bulk_private as Q
    import qmt_backtest_calibrated_overlay as O

    source = doc["stage"] / B.TARGET / (MONTH + ".parquet")
    sealed = B._json(source.with_suffix(".receipt.json"))
    I.require(sealed["identity_sha256"] == doc["bridge_identity"]
              and sealed["sha256"] ==
                  "d942d8036841fe6053ec49fbdf66d2229bcd07303b5a2de7f08aa5a0c509abc0",
              "NOV_CANDIDATE_PINNED_BRIDGE_CHANGED")
    overlay_index = _index_overlay(doc["work"], doc["late"])
    by_symbol = defaultdict(list)
    for day, symbol in doc["old_keys"]:
        by_symbol[symbol].append(day)
    early_by_symbol = defaultdict(set)
    for day, symbol in doc["early"]:
        early_by_symbol[symbol].add(day)
    bridge_groups = _bridge_indices(sealed, doc["early"])
    rows_written = 0
    stockdays_written = 0
    writer = pq.ParquetWriter(candidate, S.SCHEMA, compression="zstd")
    try:
        with pq.ParquetFile(source) as bridge_reader:
            I.require(bridge_reader.schema_arrow == S.SCHEMA
                      and bridge_reader.num_row_groups == len(sealed["groups"]),
                      "NOV_CANDIDATE_BRIDGE_FOOTER_CHANGED")
            for count, symbol in enumerate(sorted(by_symbol), 1):
                tables = []
                selected_early = set()
                for group_index, group in bridge_groups.get(symbol, []):
                    t = bridge_reader.read_row_group(group_index)
                    I.require(t.schema == S.SCHEMA and
                              t.num_rows == group["rows"] and
                              B._arrow_digest(t) == group["arrow_sha256"],
                              "NOV_CANDIDATE_BRIDGE_GROUP_SHA_DRIFT")
                    keys = I.stockday_counts_from_rows(
                        zip(t["ts"].to_pylist(), t["symbol"].to_pylist()),
                        MONTH, old=False)
                    I.require(all(k[1] == symbol for k in keys)
                              and set(k[0] for k in keys) <=
                                  early_by_symbol[symbol],
                              "NOV_CANDIDATE_BRIDGE_UNEXPECTED_DAY")
                    I.require(not (set(k[0] for k in keys) & selected_early),
                              "NOV_CANDIDATE_BRIDGE_DUPLICATE_DAY")
                    selected_early.update(k[0] for k in keys)
                    tables.append(t)
                I.require(selected_early == early_by_symbol[symbol],
                          "NOV_CANDIDATE_BRIDGE_MISSING_EARLY_DAYS")
                for day in sorted(d for d in by_symbol[symbol] if d >= CUT):
                    receipt_path, receipt = overlay_index[(day, symbol)]
                    src = receipt_path.with_name(
                        receipt_path.name.replace(".receipt.json", ".parquet"))
                    tables.append(_read_overlay_stockday(
                        src, receipt, symbol, day, cal_sha=cal_sha))
                I.require(tables, "NOV_CANDIDATE_EMPTY_STOCK_SOURCE")
                t = pa.concat_tables(tables).combine_chunks()
                I.require(t.schema == S.SCHEMA
                          and t.num_rows == len(by_symbol[symbol]) * 241,
                          "NOV_CANDIDATE_STOCK_ROWS_NOT_COMPLETE")
                # The bridge and all target private overlay receipt data must
                # form every old stockday exactly once, with no 240 fallback.
                actual = I.stockday_counts_from_rows(
                    zip(t["ts"].to_pylist(), t["symbol"].to_pylist()),
                    MONTH, old=False)
                I.require(actual == {(d, symbol) for d in by_symbol[symbol]},
                          "NOV_CANDIDATE_STOCKDAY_EXACT_SET_MISMATCH")
                validate_stock_ohlcva(t)
                writer.write_table(t, row_group_size=min(t.num_rows,8192))
                rows_written += t.num_rows
                stockdays_written += len(by_symbol[symbol])
                if count % 500 == 0:
                    emit(f"NOV_CANDIDATE_BUILD_PROGRESS stocks={count}/{len(by_symbol)} stockdays={stockdays_written}")
    finally:
        writer.close()
    I.require(rows_written == EXPECTED_ROWS
              and stockdays_written == EXPECTED_STOCKDAYS,
              "NOV_CANDIDATE_TOTAL_ROWS_NOT_COMPLETE")
    S._verify_writer(candidate, EXPECTED_ROWS)
    verified = S._verify_paid_241_physical_month(candidate, MONTH)
    I.require(verified == EXPECTED_STOCKDAYS,
              "NOV_CANDIDATE_FINAL_241_PHYSICAL_INVALID")
    I.require(L.hash_file(S.target_path(doc["root"],MONTH)) == doc["old_sha"],
              "NOV_CANDIDATE_LEGACY_240_CHANGED_DURING_BUILD")
    return {"rows": rows_written, "stockdays": stockdays_written,
            "sha256": L.hash_file(candidate)}


def run(root, workspace, stage, bulk_work, *, action="plan", emit=print):
    import qmt_backtest_bulk_private as Q
    import qmt_backtest_calibrated_overlay as O
    import local_layout as L
    import market_month_storage as S
    I.require(action in ("plan", "build-private"),
              "NOV_CANDIDATE_ACTION_INVALID")
    doc = provenance(root, workspace, stage, bulk_work)
    summary = public_plan(doc)
    if action == "plan":
        return summary
    _, cal_sha = O.load_cal(root, doc["work"])
    dest = doc["work"] / "repair_241_month"
    I.require(not dest.is_symlink() and not doc["work"].is_symlink(),
              "NOV_CANDIDATE_OUTPUT_DIR_REDIRECTED")
    dest.mkdir(parents=True, exist_ok=True)
    candidate = dest / (MONTH+".parquet")
    receipt = dest / (MONTH+".receipt.json")
    scratch = dest / (MONTH+".parquet.part")
    I.require(not candidate.is_symlink() and not receipt.is_symlink()
              and not scratch.is_symlink(), "NOV_CANDIDATE_OUTPUT_SYMLINK")
    I.require(not scratch.exists(), "NOV_CANDIDATE_STALE_PART_REQUIRES_REVIEW")
    if candidate.exists() or receipt.exists():
        I.require(candidate.is_file() and receipt.is_file(),
                  "NOV_CANDIDATE_PAIR_INCOMPLETE_NO_OVERWRITE")
        old = json.loads(receipt.read_bytes())
        I.require(old.get("format") == FORMAT
                  and old.get("old_240_physical_sha256") == doc["old_sha"]
                  and old.get("source_bridge_identity_sha256")
                      == doc["bridge_identity"]
                  and old.get("rows") == EXPECTED_ROWS
                  and old.get("source_calibration_sha256") == cal_sha
                  and L.hash_file(candidate) == old.get("sha256")
                  and S._verify_paid_241_physical_month(candidate,MONTH)
                      == EXPECTED_STOCKDAYS,
                  "NOV_CANDIDATE_PRIOR_PRIVATE_FILE_DRIFT")
        return {**summary, "status": "NOV_CANDIDATE_ALREADY_SHA_VERIFIED",
                "candidate_private_sha256": old["sha256"],
                "private_candidate_written": False}
    # Avoid leaving a partial private multi-GB candidate when the drive is full.
    old_bytes = S.target_path(doc["root"],MONTH).stat().st_size
    I.require(shutil.disk_usage(dest).free >= max(old_bytes * 2, 128*1024*1024),
              "NOV_CANDIDATE_INSUFFICIENT_PRIVATE_DISK_FREE")
    output = _build(doc, scratch, cal_sha, emit=emit)
    I.require(not candidate.exists() and not receipt.exists(),
              "NOV_CANDIDATE_CONCURRENT_BUILDER_EXISTS")
    # This rename is ONLY within the project-private candidate workspace;
    # the formal purchased file is not touched.
    os.rename(scratch, candidate)
    payload = {
        **summary, "status": "NOV_PAID241_EXISTING_STOCKDAYS_PRIVATE_SEALED",
        "source_calibration_sha256": cal_sha,
        "source_bridge_identity_sha256": doc["bridge_identity"],
        "old_240_physical_sha256": doc["old_sha"],
        "sha256": output["sha256"], "rows": output["rows"],
        "stockdays": output["stockdays"],
        "private_candidate_written": True,
        "formal_parquet_replacement_authorized": False,
        "formal_parquet_written": False,
        "h5_written": False,
        "market_task_changed": False,
    }
    with receipt.open("xb") as out:
        from qmt_1m_pipeline import canonical
        out.write(canonical(payload))
        out.flush()
        os.fsync(out.fileno())
    return {**summary,
            "status": "NOV_PAID241_EXISTING_STOCKDAYS_PRIVATE_SEALED",
            "private_candidate_written": True,
            "candidate_private_sha256": output["sha256"],
            "private_candidate_rows": output["rows"],
            "formal_parquet_written": False}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--stage", type=Path, required=True)
    ap.add_argument("--bulk-work", type=Path, required=True)
    ap.add_argument("--action", choices=("plan","build-private"), default="plan")
    args = ap.parse_args(argv)
    try:
        result = run(args.root,args.workspace,args.stage,args.bulk_work,
                     action=args.action)
        print("NOV_PAID241_CANDIDATE=" +
              json.dumps(result,ensure_ascii=False,sort_keys=True),flush=True)
        return 0
    except Exception as exc:
        print("NOV_PAID241_CANDIDATE_STOP=" +
              json.dumps({"reason":type(exc).__name__+": "+str(exc)[:220],
                          "formal_parquet_written":False,
                          "market_task_changed":False},
                         ensure_ascii=False,sort_keys=True),flush=True)
        return 3


if __name__=="__main__":
    raise SystemExit(main())
