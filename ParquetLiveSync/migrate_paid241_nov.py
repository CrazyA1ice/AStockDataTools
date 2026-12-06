#!/usr/bin/env python3
"""Replace Nov 1m and four derived months as one recoverable migration.
All candidates and immutable backups are prepared before any formal replacement.
Day/week/month untouched. Scheduler must remain disabled; use original writer lock.
"""
from __future__ import annotations
import argparse,copy,json,os,shutil
from collections import defaultdict,Counter
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
import local_layout as L
import market_month_storage as S
import market_derived_cycles as D
import live_sync as LIVE
import qmt_backtest_bulk_private as B
import prepare_paid241_nov_replacement as P

MONTH="2026-11"
FORMAT="paid241_nov_five_period_migration_v1"
DAY_SHA="71c8dd005ef651f6a3f8bdbe0206ef9671242df9efc84e8143dd51dad50386ba"
EXCEPTION_SHA="940a2b14c3d3d4f2ae324fd6491ce557563f87eb7d1aad590320ccffcdccfa9a"
OLD_LEDGER_SHA="c407147806a7b4dba9d207f7c7cb4ab85cddb3fdf30c35a3aa91541d7cc76572"
PERIODS=("1min",)+D.PERIODS
N=99098

def require(ok,msg):
    if not ok: raise ValueError(msg)

def sha(path):
    path=Path(path)
    require(not path.is_symlink() and (not path.exists() or path.is_file()),"MIGRATION_UNSAFE_PATH:"+str(path))
    return L.hash_file(path) if path.is_file() else None

def paths(root,workspace,folder):
    base=L.storage_root(root)
    return {p:base/p/(MONTH+".parquet") for p in PERIODS} | {
        "minute_ledger":workspace/"commits.json",
        "derived_ledger":workspace/"four_cycle_commits.json",
        "rules":workspace/"four_cycle_paid_rules.json"}

def read_rules(root,workspace,state):
    existing=workspace/"four_cycle_paid_rules.json"
    if existing.exists():
        doc=S._json(existing)
        require(doc.get("format")==D.FORMAT and doc.get("root")==str(L.storage_root(root).resolve())
                and doc.get("qmt_purchased_calibration")==state.get("qmt_calibration_sha256")
                and set(doc["periods"])==set(D.PERIODS),"MIGRATION_RULES_IDENTITY")
        for spec in doc["sources"].values():
            require(sha(spec["path"])==spec["sha256"],"MIGRATION_RULE_SOURCE_CHANGED")
        return doc
    proof=S._json(workspace.parent/"qmt_1min_market"/"calibration"/"latest.json")
    require(proof.get("calibration_passed") and D.P.sha_bytes(D.P.canonical(proof))==
            state["qmt_calibration_sha256"],"MIGRATION_CALIBRATION_CHANGED")
    one,stat=D._purchased_anchors(root,"1min")
    anchors=D._collect_anchor_minutes(one,proof)
    sources={"1min":stat}
    rules={}
    for p in D.PERIODS:
        original,source=D._purchased_anchors(root,p)
        sources[p]=source
        rules[p]=D._infer_one(p,original,anchors,proof)
    return {"format":D.FORMAT,"root":str(L.storage_root(root).resolve()),
            "periods":rules,"sources":sources,
            "qmt_purchased_calibration":state["qmt_calibration_sha256"]}

def stockdays(path):
    result=set()
    with pq.ParquetFile(path) as pf:
        for batch in pf.iter_batches(columns=["ts","symbol"],batch_size=131072):
            result.update((L.market_ts_day(t).isoformat(),L.normal_symbol(s))
                       for t,s in zip(batch.column(0).to_pylist(),batch.column(1).to_pylist()))
    return result

def make_cycles(candidate,folder,rules,minute_keys,targets,emit,*,legacy_keys=frozenset(),expected_stockdays=None,month_label="NOV"):
    """Replace exact repaired stock-days; preserve unrelated old keys verbatim."""
    expected_stockdays=N if expected_stockdays is None else expected_stockdays
    require(legacy_keys<=minute_keys,"MIGRATION_LEGACY_EXCEPTION_SCOPE")
    repaired_keys=minute_keys-legacy_keys
    out={}
    writers={}
    styles={}
    expected_labels={p:{} for p in D.PERIODS}
    buffers={p:[] for p in D.PERIODS}
    counts=Counter()
    preserved=Counter()
    def flush(p):
        if buffers[p]:
            table=pa.Table.from_pylist(buffers[p],schema=S.SCHEMA)
            writers[p].write_table(L.in_original_schema(table,S.SCHEMA,styles[p]))
            buffers[p].clear()
    try:
        for p in D.PERIODS:
            path=folder/(p+".parquet")
            require(not path.exists() and not path.is_symlink(),"MIGRATION_STALE_CANDIDATE:"+str(path))
            out[p]=path
            styles[p]="prefix"
            if targets[p].exists():
                with pq.ParquetFile(targets[p]) as pf:
                    require(pf.schema_arrow==S.SCHEMA,"MIGRATION_DERIVED_SCHEMA:"+p)
                    first=next(pf.iter_batches(columns=["symbol"],batch_size=4096),None)
                    if first is not None: styles[p]=L.symbol_style(pa.Table.from_batches([first]))
            writers[p]=pq.ParquetWriter(path,S.SCHEMA,compression="zstd")
        seen=set()
        with pq.ParquetFile(candidate) as pf:
            for i in range(pf.num_row_groups):
                groups=defaultdict(list)
                for r in pf.read_row_group(i).to_pylist():
                    key=(L.market_ts_day(r["ts"]).isoformat(),L.normal_symbol(r["symbol"]))
                    groups[key].append(r)
                for key,rows in groups.items():
                    require(key not in seen and len(rows)==(240 if key in legacy_keys else 241),
                            "MIGRATION_BAD_1MIN_GROUP")
                    seen.add(key)
                    if key in legacy_keys:
                        # Retain these exact original higher-cycle rows below.
                        # Never derive a synthetic 09:30 or claim 241 coverage.
                        from paid241_repair_inventory_readonly import stockday_counts_from_rows
                        require(stockday_counts_from_rows(((r["ts"],r["symbol"]) for r in rows),
                                key[0][:7],old=True)=={key},"MIGRATION_LEGACY_GRID")
                        continue
                    for p in D.PERIODS:
                        rule=rules[p]
                        bars=D.aggregate_stock_day(rows,p,one_minute_offset_ms=0,
                            period_label_shift_ms=rule["timestamp_shift_from_1min_last_ms"],
                            volume_factor=rule["volume_factor"],amount_factor=rule["amount_factor"])
                        labels=tuple(r["ts"] for r in bars)
                        require(len(set(labels))==len(labels) and all(
                            L.market_ts_day(r["ts"]).isoformat()==key[0]
                            and L.normal_symbol(r["symbol"])==key[1] for r in bars),
                            "MIGRATION_DERIVED_KEY")
                        prior=expected_labels[p].setdefault(key[0],labels)
                        require(prior==labels,"MIGRATION_DERIVED_INCONSISTENT_LABELS")
                        buffers[p].extend(bars)
                        counts[p]+=len(bars)
                        if len(buffers[p])>=32768: flush(p)
                if (i+1)%1000==0: emit(month_label+"_MIGRATION_DERIVE_PROGRESS="+str(len(seen)))
        require(seen==minute_keys,"MIGRATION_SOURCE_KEY_CONSERVATION")
        for p in D.PERIODS:
            flush(p)
            require(counts[p]==(expected_stockdays-len(legacy_keys))*(240//D.BARS[p]),"MIGRATION_DERIVED_COUNT:"+p)
            if targets[p].exists():
                old_seen=defaultdict(int)
                extra_seen=set()
                indexes={d:{ts:i for i,ts in enumerate(labels)}
                         for d,labels in expected_labels[p].items()}
                with pq.ParquetFile(targets[p]) as pf:
                    for batch in pf.iter_batches(batch_size=65536):
                        kept=[]
                        for r in batch.to_pylist():
                            k=(r["ts"],L.normal_symbol(r["symbol"]))
                            day=(L.market_ts_day(r["ts"]).isoformat(),k[1])
                            if day in repaired_keys:
                                idx=indexes[day[0]].get(k[0])
                                require(idx is not None,"MIGRATION_OLD_DERIVED_LABEL_WOULD_DISAPPEAR:"+p)
                                bit=1<<idx
                                require(not old_seen[day]&bit,"MIGRATION_DUPLICATE_OLD_DERIVED_KEY:"+p)
                                old_seen[day]|=bit
                            else:
                                require(k not in extra_seen,"MIGRATION_DUPLICATE_UNRELATED_KEY:"+p)
                                extra_seen.add(k)
                                kept.append(r)
                        if kept:
                            writers[p].write_table(pa.Table.from_pylist(kept,schema=S.SCHEMA))
                            preserved[p]+=len(kept)
    finally:
        for writer in writers.values(): writer.close()
    for p,path in out.items():
        with pq.ParquetFile(path) as pf:
            require(pf.metadata.num_rows==counts[p]+preserved[p],"MIGRATION_DERIVED_FOOTER")
    return out,dict(counts),dict(preserved)

def prepare(root,workspace,work,folder,targets,emit):
    require(sha(targets["1min"])==P.OLD and sha(targets["minute_ledger"])==OLD_LEDGER_SHA,
            "MIGRATION_OLD_NOV_OR_LEDGER_CHANGED")
    candidate=work/"repair_241_month"/(MONTH+".parquet")
    manifest=work/"repair_241_month"/"2026-11-day-exceptions.json"
    require(sha(candidate)==P.CANDIDATE and sha(manifest)==EXCEPTION_SHA,
            "MIGRATION_SEALED_EVIDENCE_CHANGED")
    doc=S._json(manifest)
    require(doc["classification_counts"]=={"ZERO_TURNOVER_QUOTE_ONLY":317}
            and doc["strict_day_pass"]==98781 and len(doc["exceptions"])==317,
            "MIGRATION_UNRESOLVED_DAY_EXCEPTIONS")
    require(sha(L.storage_root(root)/"day"/(MONTH+".parquet"))==DAY_SHA,
            "MIGRATION_DAY_CHANGED")
    state=S.state_for(root,workspace=workspace)
    old=state["periods"]["1min"][MONTH]
    require(old["sha256"]==P.OLD and old["rows"]==N*240
            and old["symbol_style"] in ("prefix","suffix","suffix_exchange"),
            "MIGRATION_OLD_LEDGER_MISMATCH")
    old_keys=stockdays(targets["1min"])
    # The pinned candidate was already fully checked by November preflight.
    # make_cycles checks each exact 241 grid and the full old stockday set
    # again while constructing the actual four derived outputs.
    require(len(old_keys)==N,"MIGRATION_OLD_STOCKDAY_COUNT")
    require(not list(workspace.glob("intent-*.json")),"MIGRATION_EXISTING_UPDATER_INTENT")
    before={k:sha(p) for k,p in targets.items()}
    # Private derived rules retain the existing purchased-format calibration.
    rules=read_rules(root,workspace,state)
    sources,derived_counts,preserved=make_cycles(candidate,folder,rules["periods"],old_keys,targets,emit)
    min_path=folder/"1min.parquet"
    require(not min_path.exists(),"MIGRATION_STALE_1MIN_STAGE")
    if old["symbol_style"]=="prefix":
        shutil.copyfile(candidate,min_path)
    else:
        with pq.ParquetFile(candidate) as reader,pq.ParquetWriter(min_path,S.SCHEMA,compression="zstd") as writer:
            for batch in reader.iter_batches(batch_size=65536):
                writer.write_table(L.in_original_schema(pa.Table.from_batches([batch]),S.SCHEMA,old["symbol_style"]))
    min_sha=sha(min_path)
    if old["symbol_style"]=="prefix":
        require(min_sha==P.CANDIDATE,"MIGRATION_STAGED_1MIN_COPY_CHANGED")
    else:
        require(S._verify_paid_241_physical_month(min_path,MONTH)==N,"MIGRATION_STAGED_1MIN_GRID")
    state=copy.deepcopy(state)
    state["periods"]["1min"][MONTH]={**old,"sha256":min_sha,"rows":N*241,
        "minute_grid_contract":S.PAID_241_CONTRACT,"previous_sha256":P.OLD,
        "backup":str(workspace/"backups"/(MONTH+"-"+P.OLD[:16]+".parquet")),
        "sources":sorted(set(old["sources"])|{"PAID241_REPAIR:"+P.CANDIDATE}),
        "day_quote_exception_manifest_sha256":EXCEPTION_SHA}
    derived=D._ledger(root,workspace)
    for p in D.PERIODS:
        prev=derived["months"][p].get(MONTH,{})
        require(not prev or prev["sha256"]==before[p],"MIGRATION_DERIVED_LEDGER_DRIFT:"+p)
        derived["months"][p][MONTH]={**prev,"sha256":sha(sources[p]),
            "source_month_sha256":min_sha,"processed_days":sorted(set(old["days"])|set(prev.get("processed_days",[]))),
            "source_full_stockdays_only":True}
    files={"1min":min_path,**sources}
    for k,value in (("minute_ledger",state),("derived_ledger",derived),("rules",rules)):
        files[k]=folder/(k+".json")
        S._save(files[k],value)
    require(all(sha(targets[k])==v for k,v in before.items()),"MIGRATION_TARGET_CHANGED_DURING_BUILD")
    backups=workspace/"backups"/"paid241-nov-migration"
    entries={}
    for k,target in targets.items():
        old_sha=before[k]
        backup=backups/(k+target.suffix)
        if old_sha: P.backup_once(target,backup,old_sha)
        entries[k]={"old":old_sha,"new":sha(files[k]),"backup":str(backup) if old_sha else None}
    journal={"format":FORMAT,"month":MONTH,"root":str(L.storage_root(root).resolve()),
             "entries":entries,"derived_counts":derived_counts,"unrelated_rows_preserved":preserved,
             "stockdays":N,"day_exception_sha256":EXCEPTION_SHA}
    S._save(folder/"journal.json",journal)
    return journal

def commit(root,workspace,folder,targets,journal,emit):
    require(journal["format"]==FORMAT and journal["month"]==MONTH
            and journal["root"]==str(L.storage_root(root).resolve())
            and set(journal["entries"])==set(targets),"MIGRATION_JOURNAL_SCOPE")
    entries=journal["entries"]
    require(entries["1min"]["old"]==P.OLD and entries["minute_ledger"]["old"]==OLD_LEDGER_SHA
            and journal["stockdays"]==N and journal["day_exception_sha256"]==EXCEPTION_SHA,
            "MIGRATION_JOURNAL_PINNED_IDENTITY")
    require(not list(workspace.glob("intent-*.json")),"MIGRATION_EXISTING_UPDATER_INTENT")
    require(sha(L.storage_root(root)/"day"/(MONTH+".parquet"))==DAY_SHA,"MIGRATION_DAY_CHANGED")
    backups=workspace/"backups"/"paid241-nov-migration"
    # Verify every old/new identity and all backups before ANY swap.
    for k,target in targets.items():
        e=entries[k]; staged=folder/(k+target.suffix)
        current=sha(target)
        require(current in (e["old"],e["new"]),"MIGRATION_TARGET_EXTERNAL_CHANGE:"+k)
        if e["old"] is not None:
            backup=backups/(k+target.suffix)
            require(e["backup"]==str(backup) and sha(backup)==e["old"],"MIGRATION_BACKUP_CHANGED:"+k)
        if current!=e["new"]:
            require(sha(staged)==e["new"],"MIGRATION_STAGED_SHA_CHANGED:"+k)
    # Each replacement atomic on the destination volume. Journal survives a
    # process interruption; rerun resumes using exact new/old hashes.
    for k,target in targets.items():
        e=entries[k]
        if sha(target)==e["new"]: continue
        staged=folder/(k+target.suffix)
        scratch=target.with_name(target.name+".paid241-migration.part")
        require(not scratch.is_symlink(),"MIGRATION_SCRATCH_LINK")
        if scratch.exists(): scratch.unlink()
        with staged.open("rb") as src,scratch.open("xb") as dst:
            shutil.copyfileobj(src,dst,1024*1024);dst.flush();os.fsync(dst.fileno())
        require(sha(scratch)==e["new"] and sha(target)==e["old"],"MIGRATION_COPY_OR_TARGET_CHANGED")
        os.replace(scratch,target)
        require(sha(target)==e["new"],"MIGRATION_POST_SWAP_SHA")
        emit("NOV_MIGRATION_SWAPPED="+k)
    require(all(sha(targets[k])==entries[k]["new"] for k in targets),"MIGRATION_FINAL_SHA")
    S._save(folder/"complete.json",{"format":FORMAT,"journal_sha256":sha(folder/"journal.json"),
           "status":"NOV_FIVE_PERIODS_COMMITTED","market_task_changed":False})
    return {"status":"NOV_FIVE_PERIODS_COMMITTED","rows_1min":N*241,
            "derived_rows":journal["derived_counts"],"unrelated_rows_preserved":journal["unrelated_rows_preserved"],
            "formal_parquet_written":True,"market_task_changed":False}

def run(root,workspace,work,*,apply=False,emit=print):
    workspace=Path(workspace);work=B.check_work(work)
    require(workspace.name=="market_update" and workspace.parent==work.parent,
            "MIGRATION_WORKSPACE_SCOPE")
    folder=work/"repair_241_month"/"nov_five_period_migration"
    require(not folder.is_symlink() and not folder.parent.is_symlink(),"MIGRATION_FOLDER_LINK")
    # The detached worktree otherwise has a different default lock path.
    LIVE.WORK=workspace.parent
    with LIVE.exclusive_writer():
        folder.mkdir(parents=True,exist_ok=True)
        targets=paths(root,workspace,folder)
        journal_path=folder/"journal.json"
        if not journal_path.exists():
            # Only exact disposable candidates produced by this program;
            # immutable backups and source receipts are never removed.
            for k,target in targets.items():
                staged=folder/(k+target.suffix)
                require(not staged.is_symlink(),"MIGRATION_STAGED_LINK")
                staged.unlink(missing_ok=True)
            journal=prepare(root,workspace,work,folder,targets,emit)
        else:
            journal=S._json(journal_path)
        if not apply:
            return {"status":"NOV_FIVE_PERIODS_PREPARED","stockdays":journal["stockdays"],
                    "derived_rows":journal["derived_counts"],"formal_parquet_written":False}
        return commit(root,workspace,folder,targets,journal,emit)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    try:
        result=run(a.root,a.workspace,a.bulk_work,apply=a.apply)
        print("NOV_MIGRATION_RESULT="+json.dumps(result,sort_keys=True),flush=True)
        return 0
    except Exception as e:
        print("NOV_MIGRATION_STOP="+json.dumps({"reason":str(e),"may_have_partial_commit":a.apply,
             "resume_preserves_journal":True,"market_task_changed":False}),flush=True)
        return 3
if __name__=="__main__":
    raise SystemExit(main())
