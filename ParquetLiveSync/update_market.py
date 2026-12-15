#!/usr/bin/env python3
"""One-command QMT → original canonical eight-period Parquet daily updater.

First run on a fresh v2 store: attach verified 241 native QMT sources,
while any existing 240 minute month remains blocked for reviewed migration.
Subsequent runs: fetch only not-yet-committed trading days using official
TDX DAY + QMT 1m, sampled eltdx/Tencent checks, and append atomically.
Calibrated minute rollups and closed WEEK/MONTH are coordinated by
market_all_cycles.py; never replay the entire original historical archive.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date, datetime, timedelta
import itertools
import json
import math
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

import live_sync as LIVE
import local_layout as L
import qmt_1m_pipeline as P
import qmt_1m_private_month_bridge as B
import market_month_storage as S
import market_source_adapters as X
from qmt_1m_probe import FIELDS, normalize_code

FORMAT = "one_command_qmt_market_update_v1"
# Actual 2026-11-27 QMT/TDX DAY overlap: 357 full native BJ stockdays,
# 322 first-failure volume discrepancies; 12 logged samples show native lots
# versus TDX local shares. Legacy Oct same-minute ×1 is NOT a shares proof.
BJ_DAILY_GATE = {"offset_ms":0,"volume_factor":100.0,"amount_factor":1.0}
BJ_DAILY_UNIT_EVIDENCE = "2026-11-27_QMT_TDX_DAY_NATIVE_LOTS_TO_LOCAL_SHARES"
BOOTSTRAP_START = date(2026, 10, 14)
BOOTSTRAP_END = date(2026, 11, 12)
BASELINE_OCT_DAYS = ["2026-10-08", "2026-10-09",
                     "2026-10-12", "2026-10-13"]
CONFIG_PATH = Path(__file__).resolve().parent / "market_sources.json"


def config_file(path=CONFIG_PATH):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if (raw.get("format") != FORMAT or raw.get("primary") != "qmt"
            or not isinstance(raw.get("minute_cross_checks"), dict)
            or not isinstance(raw.get("max_failure_fraction"), (int, float))
            or not 0 <= raw["max_failure_fraction"] <= .10):
        raise ValueError("Unknown market source config or unsafe primary policy")
    providers = raw["minute_cross_checks"]
    # Legacy user-owned local JSON may still list the retired pytdx
    # adapter. Migrate in memory, never write or overwrite their file.
    if "pytdx" in providers:
        providers.pop("pytdx")
        if "tencent" not in providers:
            bundled = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            providers["tencent"] = bundled["minute_cross_checks"]["tencent"]
    # Installed only after the 60/60 native-cache parity pilot. An explicit
    # local value of 1 restores the original stock-by-stock read route.
    raw["native_cache_batch_size"]=cache_batch_size(raw,default=20)
    return raw


def bootstrap(root, *, apply=True, progress=print, stage=B.P.BASE / "20261014_20261112"):
    """Initialize canonical 2026-10/11 once; no rewriting existing asof baseline."""
    state = S.recover_intent(root)
    completed = all(
        any(str(src).startswith("BOOTSTRAP:") for src in
            state["periods"]["1min"].get(month, {}).get("sources", []))
        for month in B.MONTHS
    )
    if any(
            state["periods"]["1min"].get(m) is not None
            and not S.accepted_historical_contract(m,state["periods"]["1min"][m])
            for m in B.MONTHS):
        # Check BOTH existing months before writing EITHER month. A partial
        # bootstrap must never create a new 241 October month and then fail
        # on an already-present 240 November month.
        raise ValueError("EXISTING_240_MONTH_REQUIRES_EXPLICIT_241_MIGRATION")
    if (completed and state.get("qmt_calibration_sha256")
            and state.get("original_day_bootstrap_attempted")):
        # The current November file can evolve daily. Ledger + transaction
        # checks protect each append; NEVER rescan 5403 historical receipts
        # when bootstrap is already committed.
        progress("MARKET_BOOTSTRAP_ALREADY_INSTALLED_SKIP_HISTORY")
        return [{"status": "ALREADY_BOOTSTRAPPED", "months": list(B.MONTHS)}]
    # Never bootstrap/append to the immutable mixed-grid October month.
    if any(info.get("minute_grid_contract")==S.PAID_241_OCT_EXCEPTION_CONTRACT
           for info in state["periods"]["1min"].values()):
        raise ValueError("MIGRATED_OCTOBER_REQUIRES_COMPLETED_BOOTSTRAP_LEDGER")
    plan = B.resolve(root, stage, progress=progress)
    if (sum(len(codes) for codes in plan["expected"].values()) != 114749
            or plan["original"] + plan["recovered"] + plan["opening"] != 114739
            or len(plan["gaps"]) != 10):
        raise ValueError("Legacy October/November bootstrapping source count changed")
    expected_sha = {"2026-10": "ec6c8bb53f15ab885b122e0a15b43d39c41169ddfbf4cc4066561202c43753e0",
                    "2026-11": "d942d8036841fe6053ec49fbdf66d2229bcd07303b5a2de7f08aa5a0c509abc0"}
    for month, sha in expected_sha.items():
        f = Path(stage) / B.TARGET / (month + ".parquet")
        if f.is_symlink() or not f.is_file() or L.hash_file(f) != sha:
            raise ValueError("Real Windows SHA-verified private monthly source changed " + month)
        receipt = B._json(f.with_suffix(".receipt.json"))
        if (receipt.get("format") != B.FORMAT
                or receipt.get("status") != "PRIVATE_MONTH_ONLY"
                or receipt.get("identity_sha256") != plan["identity_sha256"]
                or receipt.get("month_coverage") != plan["months"][month]
                or receipt.get("rows") != plan["months"][month]["minute_rows_expected_from_accepted"]
                or receipt.get("market_modified") is not False
                or receipt.get("production_merge_authorized") is not False):
            raise ValueError("QMT private month source identity or row-count receipt changed")
        physical = pq.ParquetFile(f)
        try:
            if (physical.schema_arrow != P.PRIVATE_SCHEMA
                    or physical.metadata.num_rows != receipt["rows"]
                    or physical.num_row_groups != len(receipt["groups"])):
                raise ValueError("QMT private monthly footer does not match accepted receipt")
        finally:
            physical.close()
        # A single streamed read in S.private_oct_nov_batches independently
        # checks every row group's logical SHA. Avoid reading 27m rows twice.
    if apply and state.get("qmt_calibration_sha256") not in (
            None, plan["plan"]["calibration_sha256"]):
        raise ValueError("Existing updater calibration SHA differs from sealed bootstrap")
    results = []
    for month in B.MONTHS:
        dates = sorted(d.isoformat() for d in plan["expected"] if str(d).startswith(month))
        if month == "2026-10":
            dates = sorted(set(dates) | set(BASELINE_OCT_DAYS))
        source_id = "BOOTSTRAP:" + plan["identity_sha256"] + ":" + month
        old = state["periods"]["1min"].get(month)
        if old is not None and (
                old.get("minute_grid_contract") != S.PAID_241_CONTRACT):
            raise ValueError("EXISTING_240_MONTH_REQUIRES_EXPLICIT_241_MIGRATION")
        if old is not None and source_id in old["sources"]:
            results.append({"month": month, "status": "ALREADY_INSTALLED",
                            "rows": old["rows"], "sha256": old["sha256"]})
            continue
        progress("MARKET_BOOTSTRAP_READY=" + json.dumps(
            {"month": month, "trading_dates": dates,
             "qmt_source_stockdays": plan["months"][month]["stock_days_accepted"],
             "historical_original_included": month == "2026-10",
             "write": apply}, sort_keys=True))
        if not apply:
            results.append({"month": month, "status": "DRY_RUN", "trading_dates": dates})
            continue
        if month == "2026-10":
            streams = itertools.chain(
                S.legacy_october_batches(root),
                S.private_oct_nov_batches(month, stage=stage, plan=plan))
        else:
            streams = S.private_oct_nov_batches(month, stage=stage, plan=plan)
        result = S.install_month(root, month, streams, source_id=source_id,
                                 days=dates, state=state, progress=progress,
                                 minute_contract=S.PAID_241_CONTRACT)
        results.append(result)
        state = S.state_for(root)
    if apply and state.get("qmt_calibration_sha256") is None:
        state["qmt_calibration_sha256"] = plan["plan"]["calibration_sha256"]
        S._save(S.STATE_FILE, state)
    if apply and not state.get("original_day_bootstrap_attempted"):
        # TDX DAY overlays already accepted during the old QMT discovery
        # phase are appended to the physical day months ONLY ONCE.
        # Legacy October DAY purchased-first prefix is handled by the
        # existing LIVE.materialize_day_in_original_layout() implementation.
        day_state = LIVE.read_state()
        payload = LIVE.baseline()
        completed_days = []
        unavailable = []
        for day in sorted(plan["expected"]):
            label = day.isoformat()
            if label in day_state.get("days", {}):
                LIVE.materialize_day_in_original_layout(
                    root, day, day_state, payload, progress)
                completed_days.append(label)
            else:
                unavailable.append(label)
        if unavailable:
            progress("MARKET_BOOTSTRAP_OFFICIAL_DAY_NOT_IN_ACCEPTED_OVERLAYS=" +
                     json.dumps(unavailable, ensure_ascii=False))
        state["original_day_bootstrap_attempted"] = True
        state["original_day_bootstrap_complete"] = not unavailable
        state["pending_original_day_dates"] = unavailable
        S._save(S.STATE_FILE, state)
        progress("MARKET_BOOTSTRAP_DAY_MATERIALIZED=" +
                 json.dumps({"accepted_overlay_days": len(completed_days),
                             "unavailable_overlay_dates": unavailable}, sort_keys=True))
    return results


def _reference_for_day(root, day):
    state = LIVE.read_state()
    entry = state.get("days", {}).get(day.isoformat())
    if not entry:
        return {}
    path = LIVE.checked_path(LIVE.WORK, entry["file"])
    if L.hash_file(path) != entry["sha256"]:
        raise ValueError("Official DAY accepted daily source SHA changed")
    t = pq.read_table(path, columns=list(L.COLS))
    L.validate_schema(t.schema)
    out = {}
    for bar in t.to_pylist():
        code = L.normal_symbol(bar["symbol"])
        if (code[:2] not in ("SH", "SZ", "BJ") or len(code) != 8
                or code[2:].isdigit() is False):
            continue
        if code in out:
            raise ValueError("Official DAY duplicates same security")
        if float(bar["volume"]) <= 0 or float(bar["amount"]) <= 0:
            continue
        out[code] = bar
    return out


def quote_only_bucket_advisories(rows):
    """Count zero-volume price extrema in mixed-trade higher-minute buckets.

    This is NOT a rejection gate: quotes carried forward from an earlier
    interval can lie outside trades executed inside a later 5m bucket.
    Neither fabricate corrected prices nor assert those quotes are trades.
    An independent official DAY envelope violation remains a hard error.
    """
    if len(rows) != 241:
        raise ValueError("QMT quote advisory needs exact paid 241-minute day")
    counts = {}
    price_epsilon = .005
    for session_no, session in enumerate((rows[:121], rows[121:])):
        for width in (5, 15, 30, 60):
            key = str(width) + "min"
            for start in range(0, 120, width):
                # A separate 09:30 bar belongs exactly once to the
                # first higher-minute bucket; physical 1m remains 241.
                begin = start + (1 if session_no == 0 and start else 0)
                end = start + width + (1 if session_no == 0 else 0)
                bucket = session[begin:end]
                traded = [r for r in bucket if float(r["volume"]) > 0]
                untraded = [r for r in bucket if float(r["volume"]) == 0]
                if not traded or not untraded:
                    continue
                ceiling = max(float(r["high"]) for r in traded)
                floor = min(float(r["low"]) for r in traded)
                if any(float(r["high"]) > ceiling + price_epsilon
                       or float(r["low"]) < floor - price_epsilon
                       for r in untraded):
                    counts[key] = counts.get(key, 0) + 1
    return counts


def verify_materialized_ohlc(rows, expected, *, first_traded_open=False):
    """Verify materialized OHLCVA against official DAY, without price edits.

    Zero-volume intrabucket quote differences are advisory only. A quote
    outside the independent DAY envelope remains a hard rejection.
    """
    if len(rows) != 241:
        raise ValueError("QMT materialized stock-day must preserve exactly 241 minutes")
    for r in rows:
        if any(not math.isfinite(float(r[k])) or float(r[k]) <= 0
               for k in ("open", "high", "low", "close")):
            raise ValueError("QMT materialized minute has nonpositive/nonfinite price")
        if (float(r["high"]) < max(float(r["open"]), float(r["close"]))
                or float(r["low"]) > min(float(r["open"]), float(r["close"]))):
            raise ValueError("QMT materialized minute has impossible OHLC")
    for bar in rows:
        v, a = float(bar["volume"]), float(bar["amount"])
        if not (math.isfinite(v) and math.isfinite(a)
                and v >= 0 and a >= 0 and (v > 0) == (a > 0)):
            raise ValueError("QMT traded minute invalid volume/amount pair")
    traded = [r for r in rows if r["volume"] > 0]
    if not traded:
        raise ValueError("QMT day contains no genuine trading minutes")
    # Validate precisely the bars that will be persisted and aggregated.
    # The final zero-volume 15:00 bar may carry the official closing price;
    # the last *traded* close is not necessarily the exchange closing price.
    opening = rows[0]["open"]
    if first_traded_open:
        # Only the opening comparison changes. Preserve the physical price
        # envelope, official terminal close, turnover and every original bar.
        if (rows[0]["volume"] != 0 or rows[0]["amount"] != 0
                or not math.isclose(float(traded[0]["open"]), float(expected["open"]),
                                    rel_tol=0, abs_tol=.005)):
            raise ValueError("QMT zero-turnover opening lacks official DAY confirmation")
        opening = traded[0]["open"]
    ohlc = {"open": opening,
            "high": max(r["high"] for r in rows),
            "low": min(r["low"] for r in rows),
            "close": rows[-1]["close"]}
    # Validate the physical price envelope BEFORE the tolerant OHLC fit:
    # a quote-only extreme can violate both daily open and daily high.
    # Report the invariant that makes the persisted bars unsafe, rather
    # than allowing the first tolerant-field error to mask the cause.
    # Half a cent accommodates IEEE floating point, not a real tick.
    price_epsilon = .005
    if (float(ohlc["high"]) > float(expected["high"]) + price_epsilon
            or float(ohlc["low"]) < float(expected["low"]) - price_epsilon):
        raise ValueError("QMT materialized minute extrema exceed official DAY envelope")
    for name, value in ohlc.items():
        if not math.isclose(float(value), float(expected[name]),
                            rel_tol=.006, abs_tol=.04):
            raise ValueError("Independent official DAY materialized OHLC discrepancy: " + name)
    # When a zero-volume terminal close differs from the last traded
    # close, accept it only with *cent-precision* official DAY evidence.
    if (rows[-1]["volume"] == 0
            and abs(float(rows[-1]["close"]) - float(traded[-1]["close"])) > price_epsilon
            and not math.isclose(float(rows[-1]["close"]),
                                 float(expected["close"]), rel_tol=0,
                                 abs_tol=price_epsilon)):
        raise ValueError("QMT zero-volume terminal close lacks official DAY confirmation")
    # Intrabucket quote/trade differences are recorded as advisories, not
    # hard failures. Only independent DAY / OHLCVA violations reject admission.
    for name in ("volume", "amount"):
        total = sum(float(r[name]) for r in rows)
        reference = float(expected[name])
        if not math.isclose(total, reference, rel_tol=.03,
                            abs_tol=200 if name == "volume" else 1000):
            raise ValueError("Independent official DAY " + name + " discrepancy")



def normal_qmt_day(raw, code, day, expected, calibration, *, bj_gate=None,
                   allow_zero_turnover_quote_only=False, day_advisory=None):
    """Calibrate one native 241-row QMT day to the purchased 241-row grid.

    The 09:30 source row is persisted separately, never merged into 09:31.
    Legacy 240 projections remain available ONLY for in-memory provider/
    higher-period comparison. No additional opening price is fabricated.
    """
    if len(raw) != 241:
        raise ValueError("PAID_241_REQUIRES_COMPLETE_NATIVE_QMT_241")
    clock = [datetime.fromisoformat(r["datetime_cn"]).astimezone(L.UTC8)
             for r in raw]
    if any(stamp.date() != day for stamp in clock):
        raise ValueError("QMT native minute outside requested date")
    if [(stamp.hour, stamp.minute) for stamp in clock] != sorted(P.GRID):
        raise ValueError("PAID_241_NATIVE_SOURCE_GRID_MISMATCH")
    if L.normal_symbol(code).startswith("BJ"):
        if bj_gate is None or bj_gate != BJ_DAILY_GATE:
            raise ValueError("BJ_DAILY_REQUIRES_INDEPENDENT_CALIBRATION")
        gate=bj_gate
    else:
        gate = B._calibration(calibration, code)
    # The old clock-offset fitting concerned TDX's 240 END-minute view;
    # a shifted 09:30 may no longer align with original paid 09:30.
    if gate["offset_ms"] != 0:
        raise ValueError("PAID_241_NATIVE_TIMESTAMP_OFFSET_NOT_PROVEN")
    records = pa.Table.from_pylist([
        {"ts": P.stamp_ms(row["datetime_cn"]),
         "symbol": L.normal_symbol(code),
         **{field: float(row[field]) for field in FIELDS}}
        for row in raw], schema=P.PRIVATE_SCHEMA)
    calibrated = B.calibrate_table(records, gate, day.strftime("%Y-%m"))
    accepted, accepted_days = S.adapt_native_241_private(
        calibrated, gate["offset_ms"], day.strftime("%Y-%m"))
    if accepted_days != 1 or accepted.num_rows != 241:
        raise ValueError("PAID_241_SOURCE_ADMISSION_ROW_COUNT_CHANGED")
    L.checked_records(accepted, target_year=day.year, target_month=day.month)
    clock_after = [datetime.fromtimestamp(int(stamp) / 1000, L.UTC8)
                   for stamp in accepted["ts"].to_pylist()]
    if [(stamp.hour, stamp.minute) for stamp in clock_after] != sorted(P.GRID):
        raise ValueError("PAID_241_PURCHASED_MINUTE_LABEL_MISMATCH")
    materialized=accepted.to_pylist()
    try:
        verify_materialized_ohlc(materialized, expected)
    except ValueError as exc:
        if not allow_zero_turnover_quote_only or str(exc) not in (
                "Independent official DAY materialized OHLC discrepancy: open",
                "QMT materialized minute extrema exceed official DAY envelope"):
            raise
        first_trade = next((r for r in materialized if r["volume"] > 0 and r["amount"] > 0), None)
        if (str(exc) == "Independent official DAY materialized OHLC discrepancy: open"
                and materialized[0]["volume"] == materialized[0]["amount"] == 0
                and first_trade is not None
                and math.isclose(float(first_trade["open"]), float(expected["open"]),
                                 rel_tol=0, abs_tol=.005)):
            # Do not use traded-only close here: the final no-turnover bar
            # can carry the official close, independently checked below.
            # Any remaining hard error propagates; no fallback bypass.
            verify_materialized_ohlc(materialized, expected, first_traded_open=True)
            classification = "ZERO_TURNOVER_OPEN_WITH_OFFICIAL_TERMINAL_CLOSE"
        else:
            # Historical exception behavior stays unchanged.
            from reconcile_paid241_nov_day_exceptions import exception_detail
            detail=exception_detail(materialized,expected,str(exc))
            if detail["classification"]!="ZERO_TURNOVER_QUOTE_ONLY":
                raise
            classification = detail["classification"]
        if day_advisory is not None:
            day_advisory.append({"symbol":L.normal_symbol(code),"reason":str(exc),
                                 "classification":classification})
    return accepted

def fetch_one(xtdata, code, day):
    """Only one missing day per code, not a repeated 90-day/history scan."""
    # Prefer existing full native QMT cache (including bulk-recovered history).
    from qmt_backtest_bulk_private import read_qmt
    from qmt_1m_probe import normalize_frame
    try:
        frame=read_qmt(xtdata,[code],"1m",day,day).get(code)
        rows=normalize_frame(frame,code,day,day)
        P.validate_full_days(rows,[day],code)
        return rows
    except (ValueError,KeyError,TypeError):
        return P.fetch_qmt(xtdata, code, day, day)


def _native_cache_day(xtdata, code, day):
    from qmt_backtest_bulk_private import read_qmt
    from qmt_1m_probe import normalize_frame
    frame=read_qmt(xtdata,[code],"1m",day,day).get(code)
    rows=normalize_frame(frame,code,day,day)
    P.validate_full_days(rows,[day],code)
    return rows


def cache_batch_size(config,*,default=1):
    size=config.get("native_cache_batch_size",default)
    if type(size) is not int or size not in (1,20):
        raise ValueError("MARKET_NATIVE_CACHE_BATCH_SIZE_MUST_BE_1_OR_20")
    return size


def sh_sz_cached_days(xtdata,symbols,day,stats,*,batch_size=20):
    """Yield in exact original symbol order; hold at most one batch in memory.

    Every returned raw stock-day passes the existing normalization and full
    native-grid check. Missing/bad responses fall back to the original
    fetch_one route, never to fabricated bars or a new bulk-download policy.
    """
    from qmt_backtest_bulk_private import read_qmt
    from qmt_1m_probe import normalize_frame
    if batch_size!=20 or symbols!=sorted(set(symbols)) or any(
            len(s)!=8 or s[:2] not in ("SH","SZ") or not s[2:].isdigit() for s in symbols):
        raise ValueError("MARKET_NATIVE_CACHE_BATCH_SCOPE")
    recoverable=(ValueError,RuntimeError,TypeError,KeyError,OSError)
    for i in range(0,len(symbols),batch_size):
        group=symbols[i:i+batch_size]
        codes=[normalize_code(s) for s in group]
        start=time.perf_counter();stats["requests"]+=1
        try:
            frames=read_qmt(xtdata,codes,"1m",day,day)
            if type(frames) is not dict or not set(frames)<=set(codes):
                raise ValueError("MARKET_NATIVE_CACHE_BATCH_RESPONSE_SCOPE")
        except recoverable:
            frames={};stats["failed_requests"]+=1
        finally:
            stats["read_seconds"]+=time.perf_counter()-start
        for symbol,code in zip(group,codes):
            start=time.perf_counter()
            try:
                raw=normalize_frame(frames.get(code),code,day,day)
                P.validate_full_days(raw,[day],code)
                if len(raw)!=241:raise ValueError("MARKET_NATIVE_CACHE_BATCH_GRID")
            except recoverable:
                raw=None
            finally:
                stats["normalize_seconds"]+=time.perf_counter()-start
            stats["hits" if raw is not None else "fallbacks"]+=1
            yield symbol,raw


def _bj_daily_candidates(xtdata, day, reference, calibration, bj_gate,
                         max_failure_fraction, advisories, progress):
    """Use the already proven BJ bulk SDK route for missing native stockdays.
    Validate BJ separately before scanning SH/SZ. Full cached data that fail
    the DAY gate are not downloaded again. No guessed unit conversion.
    """
    symbols=sorted(s for s in reference if s.startswith("BJ"))
    ready={}
    missing={}
    bad={}
    details=[]
    downloads=0
    def read(symbol):
        return _native_cache_day(xtdata,symbol[2:]+".BJ",day)
    def admit(symbol,raw):
        try:
            ready[symbol]=normal_qmt_day(raw,symbol[2:]+".BJ",day,
                reference[symbol],calibration,bj_gate=bj_gate,
                allow_zero_turnover_quote_only=True,day_advisory=advisories)
            bad.pop(symbol,None)
        except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
            bad[symbol]=type(exc).__name__+": "+str(exc)[:160]
            if len(details)<12:
                ref=reference[symbol]
                details.append({"symbol":symbol,"reason":bad[symbol],
                    "native_rows":len(raw),
                    "native_volume":math.fsum(float(r["volume"]) for r in raw),
                    "native_amount":math.fsum(float(r["amount"]) for r in raw),
                    "day_volume":float(ref["volume"]),"day_amount":float(ref["amount"])})
    for symbol in symbols:
        try:
            raw=read(symbol)
        except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
            missing[symbol]=type(exc).__name__+": "+str(exc)[:160]
            continue
        admit(symbol,raw)
    progress("MARKET_BJ_CACHE_FIRST="+json.dumps({"day":str(day),
        "expected":len(symbols),"accepted":len(ready),"missing_native":len(missing),
        "complete_native_rejected":len(bad)},sort_keys=True))
    pending=list(missing)
    for i in range(0,len(pending),20):
        group=pending[i:i+20]
        codes=[s[2:]+".BJ" for s in group]
        try:
            downloads+=1
            xtdata.download_history_data2(codes,period="1m",
                start_time=day.strftime("%Y%m%d"),end_time=day.strftime("%Y%m%d"),
                callback=None,incrementally=False)
        except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
            progress("MARKET_BJ_BATCH_DOWNLOAD_REVIEW="+json.dumps(
                {"day":str(day),"stocks":codes,"reason":str(exc)[:180]}))
        for symbol in group:
            try:
                raw=read(symbol)
            except (ValueError,RuntimeError,TypeError,KeyError,OSError) as exc:
                bad[symbol]=type(exc).__name__+": "+str(exc)[:160]
                continue
            admit(symbol,raw)
        progress("MARKET_BJ_BATCH_PROGRESS="+json.dumps({"day":str(day),
            "batch":downloads,"accepted":len(ready),"attempted_missing":i+len(group)}))
    # A delayed last-stock cache result can become visible after later
    # requests. Re-read just unresolved native keys once; no re-download.
    for symbol in pending:
        if symbol not in bad or symbol in ready:
            continue
        try:
            raw=read(symbol)
        except (ValueError,RuntimeError,TypeError,KeyError,OSError):
            continue
        admit(symbol,raw)
    report={"day":str(day),"expected":len(symbols),"accepted":len(ready),
        "rejected":len(bad),"bulk_download_calls":downloads,
        "reason_counts":dict(Counter(bad.values())),
        "examples":[{"symbol":k,"reason":v} for k,v in sorted(bad.items())[:12]],
        "day_comparison_examples":details}
    progress("MARKET_BJ_DAILY_ADMISSION="+json.dumps(report,ensure_ascii=False,sort_keys=True))
    if symbols and (not ready or len(ready)/len(symbols)<1.-max_failure_fraction):
        raise ValueError("BJ_DAILY_COVERAGE_BLOCK:"+json.dumps(report,ensure_ascii=False,sort_keys=True))
    return ready,bad


def verify_daily_symbol_partition(reference, accepted_symbols, quarantined, rows):
    """Exact TDX DAY universe partition, not an inferred exchange-wide list.
    A stock may be explicitly quarantined, never silently dropped or duplicated.
    """
    expected=set(reference)
    accepted=list(accepted_symbols)
    admitted=set(accepted)
    if (not isinstance(quarantined,dict) or len(admitted)!=len(accepted)
            or admitted & set(quarantined)
            or admitted | set(quarantined)!=expected
            or rows!=241*len(admitted)):
        raise ValueError("DAILY_EXPECTED_ACCEPTED_QUARANTINED_KEY_PARTITION_MISMATCH")
    return {"expected":len(expected),"accepted":len(admitted),
            "quarantine":len(quarantined),
            "accepted_symbol_sha256":P.sha_bytes(P.canonical(sorted(admitted))),
            "expected_symbol_sha256":P.sha_bytes(P.canonical(sorted(expected)))}


def stage_day(root, day, reference, calib, sources_config, *,
              reader=None, progress=print,
              workspace=S.STATE_DIR):
    """QMT acquisition with per-stock quarantine; one daily private file."""
    if reader is None:
        from xtquant import xtdata as real_xtdata
        xtdata = real_xtdata
    else:
        xtdata = reader
    folder = Path(workspace) / "daily"
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / (day.isoformat() + ".parquet")
    receipt = folder / (day.isoformat() + ".json")
    if output.is_symlink() or receipt.is_symlink():
        raise ValueError("Linked private daily candidate")
    if output.exists() or receipt.exists():
        if not output.is_file() or not receipt.is_file():
            raise ValueError("Incomplete daily candidate pair")
        meta = S._json(receipt)
        if (meta.get("format") != FORMAT or meta.get("date") != day.isoformat()
                or meta.get("minute_grid_contract") != S.PAID_241_CONTRACT
                or meta.get("sha256") != L.hash_file(output)
                or meta.get("expected_stock_days") != len(reference)
                or (any(s.startswith("BJ") for s in reference)
                    and (meta.get("expected_stockdays_by_market") !=
                        dict(Counter(s[:2] for s in reference))
                         or meta.get("bj_daily_unit_evidence")!=BJ_DAILY_UNIT_EVIDENCE
                         or meta.get("bj_daily_gate")!=BJ_DAILY_GATE))):
            raise ValueError("Saved daily candidate SHA changed")
        import pyarrow.compute as pc
        counts=pc.value_counts(pq.read_table(output,columns=["symbol"])["symbol"]).to_pylist()
        if any(item["counts"]!=241 for item in counts):
            raise ValueError("SAVED_DAILY_SYMBOL_ROW_COUNT_MISMATCH")
        partition=verify_daily_symbol_partition(reference,[item["values"] for item in counts],
                                                meta["quarantined"],meta["rows"])
        if (meta.get("stock_days_accepted")!=partition["accepted"]
                or meta.get("exact_symbol_partition",partition)!=partition):
            raise ValueError("SAVED_DAILY_SYMBOL_PARTITION_RECEIPT_MISMATCH")
        progress("MARKET_DAILY_SYMBOL_PARTITION="+json.dumps(partition,sort_keys=True))
        return output, meta
    scratch = folder / (day.isoformat() + ".parquet.part")
    if scratch.exists() or scratch.is_symlink():
        raise ValueError("Interrupted daily stage; inspect temporary source first")
    codes = sorted(reference)
    batch_size=cache_batch_size(sources_config)
    bj_gate=None
    if any(symbol.startswith("BJ") for symbol in codes):
        import paid241_bj_calibration as BJ
        context,seal=BJ.load(root,Path(workspace).parent/"qmt_backtest_bulk")
        gate=context["categories"]["BJ"]["gate"]
        if (gate["offset_ms"]!=0 or gate["amount"]["factor"]!=1.0
                or seal!="79ab127bcce0c2173cec17f4e2d6e67710a8c62a8507b3a044c58608acaf98b2"):
            raise ValueError("BJ_DAILY_LEGACY_TIME_AMOUNT_REFERENCE_CHANGED")
        # Do not reuse a legacy-minute volume ratio as an independent DAY
        # unit conversion. The normal admission gate checks every scaled
        # stock-day's actual DAY volume, amount and OHLC.
        bj_gate=dict(BJ_DAILY_GATE)
        progress("MARKET_DAILY_BJ_CALIBRATION="+seal)
        progress("MARKET_DAILY_BJ_UNIT_POLICY="+json.dumps({
            "legacy_minute_volume_factor":gate["volume"]["factor"],
            "daily_gate":bj_gate,"evidence":BJ_DAILY_UNIT_EVIDENCE},sort_keys=True))
    day_advisories=[]
    bj_ready,bad=_bj_daily_candidates(xtdata,day,reference,calib,bj_gate,
        sources_config.get("max_failure_fraction",.02),day_advisories,progress) if bj_gate else ({},{})
    valid = 0
    accepted_symbols=[]
    selected_samples = {}
    quote_advisory_stock_days = 0
    quote_advisory_buckets = Counter()
    quote_advisory_examples = []
    import random
    target_count = int(sources_config.get("sample_stocks", 8))
    # Existing cross-source minute adapters have SH/SZ-only coverage.
    # BJ is independently checked against TDX DAY and its sealed unit anchor.
    sample_codes=[c for c in codes if not c.startswith("BJ")]
    cache_stats=dict(batch_size=batch_size,expected=len(sample_codes),requests=0,
        failed_requests=0,hits=0,fallbacks=0,read_seconds=0.,normalize_seconds=0.)
    cached=iter(sh_sz_cached_days(xtdata,sample_codes,day,cache_stats)) if batch_size==20 else None
    sample = set(random.Random(day.isoformat()).sample(
        sample_codes, min(target_count, len(sample_codes)))) if sample_codes else set()
    try:
        with pq.ParquetWriter(scratch, P.PRIVATE_SCHEMA, compression="zstd") as writer:
            for i, symbol in enumerate(codes, 1):
                code = symbol[2:]+".BJ" if symbol.startswith("BJ") else normalize_code(symbol)
                raw=None
                if cached is not None and not symbol.startswith("BJ"):
                    key,raw=next(cached)
                    if key!=symbol:raise ValueError("MARKET_NATIVE_CACHE_BATCH_ORDER")
                try:
                    if symbol.startswith("BJ"):
                        if symbol not in bj_ready:
                            continue
                        ready=bj_ready.pop(symbol)
                    else:
                        if raw is None:
                            raw = fetch_one(xtdata, code, day)
                        ready = normal_qmt_day(raw, code, day, reference[symbol], calib,
                                   bj_gate=bj_gate,allow_zero_turnover_quote_only=True,
                                   day_advisory=day_advisories)
                    advisory = quote_only_bucket_advisories(ready.to_pylist())
                    if advisory:
                        quote_advisory_stock_days += 1
                        quote_advisory_buckets.update(advisory)
                        if len(quote_advisory_examples) < 12:
                            quote_advisory_examples.append(
                                {"symbol": symbol, "buckets": advisory})
                    writer.write_table(ready, row_group_size=241)
                    valid += 1
                    accepted_symbols.append(symbol)
                    if symbol in sample:
                        selected_samples[symbol] = ready.to_pylist()
                except (ValueError, RuntimeError, TypeError, KeyError, OSError) as exc:
                    bad[symbol] = type(exc).__name__ + ": " + str(exc)[:160]
                if i % 250 == 0:
                    progress("MARKET_DAILY_QMT_PROGRESS=" + str(day) + " " +
                             str(i) + "/" + str(len(codes)) +
                             " valid=" + str(valid))
        if cached is not None:
            if next(cached,None) is not None or cache_stats["hits"]+cache_stats["fallbacks"]!=len(sample_codes):
                raise ValueError("MARKET_NATIVE_CACHE_BATCH_PARTITION")
            for k in ("read_seconds","normalize_seconds"):cache_stats[k]=round(cache_stats[k],6)
            progress("MARKET_DAILY_NATIVE_CACHE_BATCH="+json.dumps(cache_stats,sort_keys=True))
        if bad:
            progress("MARKET_DAILY_REJECTIONS="+json.dumps({"day":str(day),
                "markets":dict(Counter(s[:2] for s in bad)),
                "reason_counts":dict(Counter(bad.values())),
                "examples":dict(list(sorted(bad.items()))[:20])},
                ensure_ascii=False,sort_keys=True))
        if (valid == 0 or valid / len(codes) <
                (1. - sources_config.get("max_failure_fraction", .02))):
            raise ValueError("Too many missing/incompatible QMT stocks: " +
                             str(len(bad)) + "/" + str(len(codes)))
        partition=verify_daily_symbol_partition(reference,accepted_symbols,bad,valid*241)
        progress("MARKET_DAILY_SYMBOL_PARTITION="+json.dumps(partition,sort_keys=True))
        check = X.sample_check(day, selected_samples,
                               sources_config["minute_cross_checks"], progress=progress)
        # Tencent m1 has documented exchange-specific per-minute
        # bucketing differences and incomplete/auction first-minute bars.
        # Report Tencent price variance, but don't reject a whole 5k-stock
        # day already validated against official DAY and TDX eltdx.
        # A verified eltdx price disagreement remains a hard stop.
        disagreement = [(name, item) for name, entry in check["results"].items()
                        for item in entry["disagreements"]
                        if item.get("status") == "PRICE_DISAGREES"]
        blocking = [(name, item) for name, item in disagreement
                    if name != "tencent"]
        if blocking:
            raise ValueError("Established minute source price mismatch: " +
                             json.dumps(blocking[:4], ensure_ascii=False))
        if disagreement:
            progress("MARKET_TENCENT_MINUTE_BUCKET_VARIANCE=" +
                     json.dumps(disagreement[:8], ensure_ascii=False))
        tmp = pq.ParquetFile(scratch)
        try:
            if (tmp.schema_arrow != P.PRIVATE_SCHEMA
                    or tmp.metadata.num_rows != valid * 241):
                raise ValueError("Daily QMT staged 241-grid row count invalid")
        finally:
            tmp.close()
        import os
        os.replace(scratch, output)
        if quote_advisory_stock_days:
            progress("MARKET_QUOTE_ONLY_BUCKET_ADVISORIES=" +
                     json.dumps({"day": day.isoformat(),
                                 "stock_days": quote_advisory_stock_days,
                                 "bucket_counts": dict(sorted(quote_advisory_buckets.items())),
                                 "not_hard_failures": True},
                                ensure_ascii=False, sort_keys=True))
        doc = {"format": FORMAT, "date": day.isoformat(),
               "minute_grid_contract": S.PAID_241_CONTRACT,
               "sha256": L.hash_file(output), "rows": valid * 241,
               "stock_days_accepted": valid, "expected_stock_days": len(codes),
               "exact_symbol_partition":partition,
               "quarantined": bad, "source_family": "QMT_AND_TDX_OFFICIAL_DAY",
               "native_cache_batch":cache_stats if batch_size==20 else {"batch_size":1},
               "quote_only_bucket_advisories": {
                   "stock_days": quote_advisory_stock_days,
                   "bucket_counts": dict(sorted(quote_advisory_buckets.items())),
                   "examples": quote_advisory_examples,
                   "not_independent_evidence_of_corruption": True},
               "day_zero_turnover_quote_only_advisories":day_advisories,
               "bj_daily_gate":bj_gate,
               "bj_daily_unit_evidence":BJ_DAILY_UNIT_EVIDENCE if bj_gate else None,
               "expected_stockdays_by_market":dict(Counter(c[:2] for c in codes)),
               "quarantined_stockdays_by_market":dict(Counter(c[:2] for c in bad)),
               "sampled_minute_sources": check, "production_merge_authorized": False}
        S._save(receipt, doc)
        progress("MARKET_DAILY_STAGED=" + json.dumps(
            {"date": doc["date"], "accepted": valid, "quarantine": len(bad),
             "rows": doc["rows"], "sha256": doc["sha256"]}, sort_keys=True))
        return output, doc
    finally:
        if scratch.exists() and not scratch.is_symlink():
            scratch.unlink()


def recheck_sources(day, config=CONFIG_PATH, *, workspace=S.STATE_DIR,
                    progress=print):
    """Rerun external-minute samples on SHA-verified saved QMT candidate.

    Only the small set of 1minute sample stocks is loaded for OHLCVA
    comparison. NO QMT downloads, official DAY fetches or production writes.
    In particular, this will NOT reprocess 5,215 original stock-days.
    """
    import random
    cfg = config_file(config)
    folder = Path(workspace) / "daily"
    source = folder / (day.isoformat() + ".parquet")
    receipt = folder / (day.isoformat() + ".json")
    doc = S._json(receipt)
    if (doc.get("format") != FORMAT or doc.get("date") != day.isoformat()
            or doc.get("minute_grid_contract") != S.PAID_241_CONTRACT
            or not isinstance(doc.get("sha256"), str)
            or source.is_symlink() or not source.is_file()
            or L.hash_file(source) != doc["sha256"]):
        raise ValueError("Accepted daily QMT sample source SHA changed")
    file = pq.ParquetFile(source)
    try:
        if (file.schema_arrow != P.PRIVATE_SCHEMA
                or file.metadata.num_rows != doc.get("rows")
                or doc.get("rows") != 241 * doc.get("stock_days_accepted", -1)):
            raise ValueError("Daily QMT sample source footer/receipt changed")
    finally:
        file.close()
    symbols_col = pq.read_table(source, columns=["symbol"])["symbol"]
    symbols = sorted(set(symbols_col.to_pylist()))
    if len(symbols) != doc["stock_days_accepted"]:
        raise ValueError("Daily minute source symbol cardinality inconsistent")
    cfgchecks = cfg["minute_cross_checks"]
    sample_n = int(cfgchecks.get("sample_stocks", 8))
    if not 1 <= sample_n <= 100:
        raise ValueError("Invalid minute provider sample count")
    sample = sorted(random.Random(day.isoformat()).sample(
        symbols, min(sample_n, len(symbols))))
    selected = pq.read_table(source, filters=[("symbol", "in", sample)],
                             columns=list(P.PRIVATE_SCHEMA.names))
    if selected.schema != P.PRIVATE_SCHEMA:
        raise ValueError("Daily QMT minute sample schema changed")
    by_symbol = {}
    for r in selected.to_pylist():
        by_symbol.setdefault(r["symbol"], []).append(r)
    if set(by_symbol) != set(sample) or any(
            len(rows) != 241 or len({r["ts"] for r in rows}) != 241
            for rows in by_symbol.values()):
        raise ValueError("Daily QMT sample has missing/duplicate minutes")
    result = X.sample_check(day, by_symbol, cfgchecks, progress=progress)
    report = {"date": day.isoformat(), "mode": "SOURCES_ONLY_READ_ONLY",
              "qmt_sha256": doc["sha256"], "sampled_symbols": sample,
              "sampled_sources": result, "production_market_modified": False,
              "qmt_refetched": False, "official_day_refetched": False}
    progress("MARKET_SOURCE_RECHECK_RESULT=" + json.dumps(
        report, ensure_ascii=False, sort_keys=True))
    return report


def last_eligible_day(now=None):
    """Earliest candidate is 16:30 Shanghai; source checks still fail closed.

    This is an eligibility threshold, not a statement that the TDX official
    day package, QMT minutes or external cross-checks are already ready.
    The eight-period orchestrator separately rejects an uncommitted latest
    required trading day instead of reporting stale data as success.
    """
    now = datetime.now(L.UTC8) if now is None else now
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Market eligibility requires timezone-aware datetime")
    market_now = now.astimezone(L.UTC8)
    cutoff = (market_now.date() if
              (market_now.hour, market_now.minute) >= (16, 30)
              else market_now.date() - timedelta(days=1))
    while cutoff.weekday() >= 5:
        cutoff -= timedelta(days=1)
    return cutoff


def update(root, *, mode="auto", apply=True, requested_date=None,
           config=CONFIG_PATH, max_days=30, progress=print):
    cfg = config_file(config)
    if mode not in ("auto", "bootstrap", "daily"):
        raise ValueError("Invalid updater mode")
    if not 1 <= max_days <= 30:
        raise ValueError("Daily catch-up must be <=30 calendar days")
    with LIVE.exclusive_writer():
        state = S.recover_intent(root)
        logs = []
        if mode in ("auto", "bootstrap"):
            logs.extend(bootstrap(root, apply=apply, progress=progress))
            state = S.state_for(root)
        if mode == "bootstrap":
            return logs
        if not state["periods"]["1min"]:
            if not apply and mode == "auto":
                progress("MARKET_AUTO_DRY_RUN=BOOTSTRAP_PENDING_DAILY_NOT_STARTED")
                return logs
            raise ValueError("First run needs the verified private Oct/Nov bootstrap")
        existing_days = sorted({d for entry in state["periods"]["1min"].values()
                                for d in entry["days"]})
        if not existing_days:
            raise ValueError("No physical market minute-day ledger")
        latest = date.fromisoformat(existing_days[-1])
        end = requested_date or last_eligible_day()
        if end > last_eligible_day():
            raise ValueError("Do not automatically ingest unconfirmed intraday trading bars")
        begin = latest + timedelta(days=1)
        if end < begin:
            progress("MARKET_DAILY_ALREADY_CURRENT=" + latest.isoformat())
            return logs
        if (end - begin).days + 1 > max_days:
            raise ValueError("More than max_days of missed market history; increase --max-days")
        calibration = S._json(P.BASE / "calibration" / "latest.json")
        if (calibration.get("calibration_passed") is not True
                or len(calibration.get("providers", {})) != 3):
            raise ValueError("Missing previously verified QMT purchased calibration")
        pinned = state.get("qmt_calibration_sha256")
        if pinned is None or P.sha_bytes(P.canonical(calibration)) != pinned:
            raise ValueError("QMT calibration SHA differs from initial accepted physical update")
        for provider in calibration["providers"].values():
            paid = Path(provider["paid_source_path"])
            if paid.is_symlink() or not paid.is_file() or L.hash_file(paid) != provider.get("paid_source_sha256"):
                raise ValueError("Purchased calibration source changed; refusing daily QMT write")
        # Never advance the ledger past an earlier real trading day whose
        # source is missing. Reuse the same verified exchange calendar as
        # the existing eight-period orchestrator.
        if apply:
            from market_all_cycles import verified_qmt_trading_calendar
            trading_days=sorted(d for d in verified_qmt_trading_calendar(end)
                                if begin<=d<=end)
        else:
            trading_days=[begin+timedelta(days=n) for n in range((end-begin).days+1)
                          if (begin+timedelta(days=n)).weekday()<5]
        for day in trading_days:
            # Existing TDX DAY download, accepted Parquet source and local
            # monthly day materialization are reused, never reimplemented.
            current_month = state["periods"]["1min"].get(day.strftime("%Y-%m"))
            if current_month is not None and (
                    current_month.get("minute_grid_contract") != S.PAID_241_CONTRACT):
                raise ValueError("EXISTING_240_MONTH_REQUIRES_EXPLICIT_241_MIGRATION")
            if apply:
                LIVE._sync_unlocked(root, day, day, max_days=1,
                                    materialize_local=True, logger=progress)
                reference = _reference_for_day(root, day)
            else:
                reference = _reference_for_day(root, day)
            if not reference:
                progress("MARKET_DAILY_NO_OFFICIAL_DAY=" + day.isoformat())
                if apply:
                    raise ValueError("MISSING_OFFICIAL_DAY_BLOCKS_LATER_TRADING_DATES:"+day.isoformat())
                continue
            if not apply:
                logs.append({"date": str(day), "status": "DRY_RUN",
                             "official_sh_sz_bj_stocks": len(reference)})
                continue
            src, doc = stage_day(root, day, reference, calibration, cfg,
                                 progress=progress)
            month = day.strftime("%Y-%m")
            result = S.install_month(
                root, month,
                (pa.Table.from_batches([b]) for b in
                 pq.ParquetFile(src).iter_batches(batch_size=32768, use_threads=False)),
                source_id="DAILY:" + str(day) + ":" + doc["sha256"],
                days=[str(day)], state=state, progress=progress,
                minute_contract=S.PAID_241_CONTRACT)
            logs.append({**result, "date": str(day),
                         "quarantined_stocks": len(doc["quarantined"])})
            state = S.state_for(root)
        progress("MARKET_UPDATE_SUMMARY=" + json.dumps(
            {"jobs": logs, "market_root": str(L.storage_root(root)),
             "original_history_reprocessed": False,
             "qmt_0930_zero_trade_discarded": False,
             "minute_grid_contract": S.PAID_241_CONTRACT,
             "current_month_only": True}, ensure_ascii=False, sort_keys=True))
        return logs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("D:/stock"))
    parser.add_argument("--mode", choices=("auto", "bootstrap", "daily", "cycles", "sources"), default="auto")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--day", type=date.fromisoformat)
    parser.add_argument("--max-days", type=int, default=30)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    args = parser.parse_args(argv)
    if args.mode == "sources":
        if args.day is None:
            parser.error("--mode sources requires --day YYYY-MM-DD")
        recheck_sources(args.day, config=args.config)
        results = [{"status": "SOURCE_RECHECK_ONLY", "date": str(args.day)}]
    else:
        import market_all_cycles as AC
        result = AC.run(args.root, mode=args.mode, apply=not args.dry_run,
                        requested_day=args.day, config=args.config,
                        max_days=args.max_days)
        results = [result]
    print("MARKET_UPDATE_COMPLETE=" + json.dumps(
        {"mode": args.mode, "dry_run": args.dry_run,
         "steps": len(results)}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
