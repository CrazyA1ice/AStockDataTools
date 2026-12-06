#!/usr/bin/env python3
"""Journaled October 2026 five-minute-period migration after November success.
Exactly five original 240 stockdays retained, never relabeled as 241.
No formal day/week/month writes, QMT downloads, or scheduled-task changes.
"""
from __future__ import annotations
import argparse,copy,json,os,shutil
from collections import defaultdict
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq
import migrate_paid241_nov as M
import local_layout as L
import market_month_storage as S
import market_derived_cycles as D
import live_sync as LIVE
import qmt_backtest_bulk_private as B
import prepare_paid241_nov_replacement as P

MONTH="2026-10"
FORMAT="paid241_oct_five_period_migration_with_exact_legacy_exceptions_v1"
N=89980
ROWS=21685175
OLD=S.OCT_PRE_REPAIR_SHA
CANDIDATE=S.OCT_REPAIR_SOURCE_SHA
EXCEPTIONS=frozenset(S.OCT_LEGACY_EXCEPTIONS)
BJ_SHA="79ab127bcce0c2173cec17f4e2d6e67710a8c62a8507b3a044c58608acaf98b2"
require=M.require
sha=M.sha

def targets_for(root,workspace):
    base=L.storage_root(root)
    return {p:base/p/(MONTH+".parquet") for p in M.PERIODS}|{
        "minute_ledger":workspace/"commits.json",
        "derived_ledger":workspace/"four_cycle_commits.json"}

def verify_november(root,workspace,work):
    """Require actual successful November commit, not merely a private seal."""
    folder=work/"repair_241_month"/"nov_five_period_migration"
    j=S._json(folder/"journal.json")
    done=S._json(folder/"complete.json")
    require(j["format"]==M.FORMAT and j["month"]=="2026-11"
            and j["root"]==str(L.storage_root(root).resolve())
            and done["status"]=="NOV_FIVE_PERIODS_COMMITTED"
            and done["journal_sha256"]==sha(folder/"journal.json"),"OCT_MIGRATION_NOV_NOT_COMPLETE")
    for p in M.PERIODS:
        require(sha(L.storage_root(root)/p/"2026-11.parquet")==j["entries"][p]["new"],
                "OCT_MIGRATION_NOV_PHYSICAL_DRIFT:"+p)
    require(sha(workspace/"four_cycle_paid_rules.json")==j["entries"]["rules"]["new"],
            "OCT_MIGRATION_RULES_CHANGED")
    return j

def retained_values(path):
    """Read only the exact exception securities, compare all six source values."""
    symbols=set()
    for _,s in EXCEPTIONS:
        symbols.update((s,s[2:]+"."+s[:2],s[2:]+"."+{"SZ":"XSHE","BJ":"BSE"}[s[:2]]))
    table=pq.read_table(path,columns=list(L.COLS),filters=[("symbol","in",sorted(symbols))])
    result=defaultdict(list)
    for r in table.to_pylist():
        key=(L.market_ts_day(r["ts"]).isoformat(),L.normal_symbol(r["symbol"]))
        if key in EXCEPTIONS:
            result[key].append((r["ts"],*(r[f] for f in S.FIELDS)))
    require(set(result)==EXCEPTIONS and all(len(v)==240 for v in result.values()),
            "OCT_MIGRATION_RETAINED_GRID_COUNT")
    return {k:sorted(v) for k,v in result.items()}

def prepare(root,workspace,work,folder,targets,emit):
    from build_paid241_oct_private_candidate import FORMAT as CANDIDATE_FORMAT
    nov=verify_november(root,workspace,work)
    require(sha(targets["1min"])==OLD
            and sha(targets["minute_ledger"])==nov["entries"]["minute_ledger"]["new"]
            and sha(targets["derived_ledger"])==nov["entries"]["derived_ledger"]["new"],
            "OCT_MIGRATION_OLD_MONTH_OR_POST_NOV_LEDGER_CHANGED")
    candidate=work/"repair_241_month"/(MONTH+".parquet")
    rec=S._json(candidate.with_suffix(".receipt.json"))
    require(sha(candidate)==CANDIDATE and rec["sha256"]==CANDIDATE
            and rec["format"]==CANDIDATE_FORMAT and rec["old_sha256"]==OLD
            and rec["rows"]==ROWS and rec["stockdays"]==N
            and rec["native_241_stockdays"]==N-len(EXCEPTIONS)
            and rec["legacy_240_exceptions"]==[list(k) for k in sorted(EXCEPTIONS)]
            and rec["bj_calibration_sha256"]==BJ_SHA
            and rec["formal_parquet_written"] is False,"OCT_MIGRATION_CANDIDATE_SEAL")
    require(retained_values(candidate)==retained_values(targets["1min"]),
            "OCT_MIGRATION_LEGACY_VALUES_CHANGED")
    state=S.state_for(root,workspace=workspace)
    old=state["periods"]["1min"][MONTH]
    require(old["sha256"]==OLD and old["rows"]==N*240
            and old["symbol_style"] in ("prefix","suffix","suffix_exchange"),
            "OCT_MIGRATION_OLD_LEDGER")
    before={k:sha(p) for k,p in targets.items()}
    day_path=L.storage_root(root)/"day"/(MONTH+".parquet")
    day_sha=sha(day_path)
    require(day_sha is not None,"OCT_MIGRATION_DAY_MISSING")
    old_keys=M.stockdays(targets["1min"])
    require(len(old_keys)==N and EXCEPTIONS<=old_keys,"OCT_MIGRATION_OLD_KEYS")
    rules=M.read_rules(root,workspace,state)
    sources,counts,preserved=M.make_cycles(candidate,folder,rules["periods"],old_keys,targets,emit,
                  legacy_keys=EXCEPTIONS,expected_stockdays=N,month_label="OCT")
    minute=folder/"1min.parquet"
    if old["symbol_style"]=="prefix":
        shutil.copyfile(candidate,minute)
        require(sha(minute)==CANDIDATE,"OCT_MIGRATION_COPY_CHANGED")
    else:
        with pq.ParquetFile(candidate) as reader,pq.ParquetWriter(minute,S.SCHEMA,compression="zstd") as writer:
            for batch in reader.iter_batches(batch_size=65536):
                writer.write_table(L.in_original_schema(pa.Table.from_batches([batch]),S.SCHEMA,old["symbol_style"]))
    require(retained_values(minute)==retained_values(candidate),"OCT_MIGRATION_STAGED_LEGACY_VALUES")
    minute_sha=S._verify_writer(minute,ROWS)
    state=copy.deepcopy(state)
    backups=workspace/"backups"/"paid241-oct-migration"
    state["periods"]["1min"][MONTH]={**old,"sha256":minute_sha,"rows":ROWS,
          "minute_grid_contract":S.PAID_241_OCT_EXCEPTION_CONTRACT,
          "native_241_stockdays":N-len(EXCEPTIONS),
          "legacy_240_exceptions":[list(k) for k in sorted(EXCEPTIONS)],
          "previous_sha256":OLD,"backup":str(backups/"1min.parquet"),
          "sources":sorted(set(old["sources"])|{"PAID241_REPAIR:"+CANDIDATE})}
    require(S.accepted_historical_contract(MONTH,state["periods"]["1min"][MONTH]),
            "OCT_MIGRATION_EXCEPTION_LEDGER")
    derived=D._ledger(root,workspace)
    for p in D.PERIODS:
        prev=derived["months"][p].get(MONTH,{})
        require(not prev or prev["sha256"]==before[p],"OCT_MIGRATION_DERIVED_LEDGER_DRIFT:"+p)
        derived["months"][p][MONTH]={**prev,"sha256":sha(sources[p]),
            "source_month_sha256":minute_sha,"processed_days":sorted(set(old["days"])|set(prev.get("processed_days",[]))),
            "source_full_stockdays_only":False,
            "legacy_240_exceptions_preserved":[list(k) for k in sorted(EXCEPTIONS)]}
    files={"1min":minute,**sources}
    for k,value in (("minute_ledger",state),("derived_ledger",derived)):
        files[k]=folder/(k+".json")
        S._save(files[k],value)
    require(all(sha(targets[k])==v for k,v in before.items()) and sha(day_path)==day_sha,
            "OCT_MIGRATION_INPUT_CHANGED")
    entries={}
    for k,target in targets.items():
        backup=backups/(k+target.suffix)
        if before[k]: P.backup_once(target,backup,before[k])
        entries[k]={"old":before[k],"new":sha(files[k]),"backup":str(backup) if before[k] else None}
    journal={"format":FORMAT,"month":MONTH,"root":str(L.storage_root(root).resolve()),
             "entries":entries,"stockdays":N,"rows":ROWS,"candidate_sha256":CANDIDATE,
             "legacy_240_exceptions":[list(k) for k in sorted(EXCEPTIONS)],
             "day_sha256":day_sha,"derived_counts":counts,"unrelated_and_legacy_rows_preserved":preserved}
    S._save(folder/"journal.json",journal)
    return journal

def commit(root,workspace,folder,targets,journal,emit):
    require(journal["format"]==FORMAT and journal["month"]==MONTH
            and journal["root"]==str(L.storage_root(root).resolve())
            and journal["candidate_sha256"]==CANDIDATE and journal["rows"]==ROWS
            and journal["legacy_240_exceptions"]==[list(k) for k in sorted(EXCEPTIONS)]
            and set(journal["entries"])==set(targets)
            and journal["entries"]["1min"]["old"]==OLD,"OCT_MIGRATION_JOURNAL_IDENTITY")
    require(sha(L.storage_root(root)/"day"/(MONTH+".parquet"))==journal["day_sha256"],
            "OCT_MIGRATION_DAY_CHANGED")
    entries=journal["entries"]
    backups=workspace/"backups"/"paid241-oct-migration"
    for k,target in targets.items():
        e=entries[k]
        require(sha(target) in (e["old"],e["new"]),"OCT_MIGRATION_EXTERNAL_CHANGE:"+k)
        if e["old"] is not None:
            backup=backups/(k+target.suffix)
            require(e["backup"]==str(backup) and sha(backup)==e["old"],"OCT_MIGRATION_BACKUP_CHANGED:"+k)
        if sha(target)!=e["new"]:
            require(sha(folder/(k+target.suffix))==e["new"],"OCT_MIGRATION_STAGE_CHANGED:"+k)
    for k,target in targets.items():
        e=entries[k]
        if sha(target)==e["new"]: continue
        scratch=target.with_name(target.name+".paid241-migration.part")
        require(not scratch.is_symlink(),"OCT_MIGRATION_SCRATCH_LINK")
        scratch.unlink(missing_ok=True)
        with (folder/(k+target.suffix)).open("rb") as src,scratch.open("xb") as dst:
            shutil.copyfileobj(src,dst,1024*1024);dst.flush();os.fsync(dst.fileno())
        require(sha(scratch)==e["new"] and sha(target)==e["old"],"OCT_MIGRATION_COPY_OR_TARGET_CHANGED")
        os.replace(scratch,target)
        require(sha(target)==e["new"],"OCT_MIGRATION_POST_SWAP")
        emit("OCT_MIGRATION_SWAPPED="+k)
    require(all(sha(targets[k])==e["new"] for k,e in entries.items()),"OCT_MIGRATION_FINAL_SHA")
    require(S.accepted_historical_contract(MONTH,S.state_for(root,workspace=workspace)["periods"]["1min"][MONTH]),
            "OCT_MIGRATION_FINAL_LEDGER")
    S._save(folder/"complete.json",{"format":FORMAT,"journal_sha256":sha(folder/"journal.json"),
           "status":"OCT_FIVE_PERIODS_COMMITTED_WITH_EXACT_LEGACY_EXCEPTIONS"})
    return {"status":"OCT_FIVE_PERIODS_COMMITTED_WITH_EXACT_LEGACY_EXCEPTIONS",
            "rows_1min":ROWS,"native_241_stockdays":N-len(EXCEPTIONS),
            "legacy_240_exceptions":[list(k) for k in sorted(EXCEPTIONS)],
            "derived_rows":journal["derived_counts"],"preserved_rows":journal["unrelated_and_legacy_rows_preserved"],
            "formal_parquet_written":True,"market_task_changed":False}

def run(root,workspace,work,*,apply=False,emit=print):
    workspace=Path(workspace);work=B.check_work(work)
    require(workspace.name=="market_update" and workspace.parent==work.parent,"OCT_MIGRATION_WORKSPACE")
    folder=work/"repair_241_month"/"oct_five_period_migration"
    require(not folder.is_symlink() and not folder.parent.is_symlink(),"OCT_MIGRATION_FOLDER_LINK")
    LIVE.WORK=workspace.parent
    with LIVE.exclusive_writer():
        require(not list(workspace.glob("intent-*.json")),"OCT_MIGRATION_PENDING_UPDATER_INTENT")
        verify_november(root,workspace,work)
        folder.mkdir(parents=True,exist_ok=True)
        targets=targets_for(root,workspace)
        journal_path=folder/"journal.json"
        if journal_path.exists():
            journal=S._json(journal_path)
        else:
            for k,target in targets.items():
                staged=folder/(k+target.suffix)
                require(not staged.is_symlink(),"OCT_MIGRATION_STAGE_LINK")
                staged.unlink(missing_ok=True)
            journal=prepare(root,workspace,work,folder,targets,emit)
        if not apply:
            return {"status":"OCT_FIVE_PERIODS_PREPARED","stockdays":N,"formal_parquet_written":False}
        return commit(root,workspace,folder,targets,journal,emit)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    try:
        print("OCT_MIGRATION_RESULT="+json.dumps(run(a.root,a.workspace,a.bulk_work,apply=a.apply),sort_keys=True),flush=True)
        return 0
    except Exception as e:
        print("OCT_MIGRATION_STOP="+json.dumps({"reason":str(e),"may_have_partial_commit":a.apply,
              "resume_preserves_journal":True,"market_task_changed":False}),flush=True)
        return 3
if __name__=="__main__":
    raise SystemExit(main())
