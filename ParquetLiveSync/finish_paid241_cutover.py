#!/usr/bin/env python3
"""Finish the cutover: reconcile completed migration journals, correct Oct BJ units.
No QMT calls. Only October minute volume and protected transaction metadata change.
All swaps are SHA guarded and resumable; caller keeps the daily task disabled.
"""
from __future__ import annotations
import argparse,copy,json,math,os,shutil
from collections import defaultdict
from pathlib import Path
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import local_layout as L
import market_month_storage as S
import market_derived_cycles as D
import migrate_paid241_nov as M
import migrate_paid241_oct as O
import check_paid241_oct_bj_units as C
import prepare_paid241_nov_replacement as P
import live_sync as LIVE

FORMAT="paid241_oct_bj_share_correction_v1"
OLD="01f2de60ff9cda5fb1aa6d6d3478d120118a12025af9d29693230830d5573e95"
DAY="a588b0bae2db4c033cbf8c3e91b2dc77e198a47373aa1e72f3acc9189fb9184e"
MONTH="2026-10"
DAYS={"2026-10-08","2026-10-09","2026-10-12","2026-10-13"}
PERIODS=("1min",)+D.PERIODS
require=M.require
sha=M.sha

def migration(root,work,month):
    folder=work/"repair_241_month"/("oct_five_period_migration" if month==MONTH else "nov_five_period_migration")
    j=S._json(folder/"journal.json");done=S._json(folder/"complete.json")
    fmt=O.FORMAT if month==MONTH else M.FORMAT
    status="OCT_FIVE_PERIODS_COMMITTED_WITH_EXACT_LEGACY_EXCEPTIONS" if month==MONTH else "NOV_FIVE_PERIODS_COMMITTED"
    require(j["format"]==fmt and j["month"]==month and j["root"]==str(L.storage_root(root).resolve())
            and done["status"]==status and done["journal_sha256"]==sha(folder/"journal.json"),
            "CUTOVER_MIGRATION_PROOF_INVALID:"+month)
    return j,sha(folder/"journal.json")

def txpath(workspace,p,month):
    return workspace/"transactions"/p/(month+".json")

def txdoc(p,month,old,new,backup,rows,proof):
    return {"format":"market_parquet_derived_month_physical_swap_v1",
            "period":p,"year":int(month[:4]),"month":int(month[5:]),
            "old_sha256":old,"new_sha256":new,"original_backup":backup,
            "expected_rows":rows,"explicit_migration_proof_sha256":proof}

def validate_prior(path,p,month,accepted):
    if not path.exists():
        require(not path.is_symlink(),"CUTOVER_LINKED_TRANSACTION")
        return
    old=S._json(path)
    require(old.get("period")==p and old.get("year")==int(month[:4])
            and old.get("month")==int(month[5:])
            and bool((set(accepted)-{None})&{old.get("new_sha256"),old.get("old_sha256")}),
            "CUTOVER_UNRELATED_PRIOR_TRANSACTION:"+p+":"+month)

def reconcile_nov(root,workspace,work,emit):
    j,proof=migration(root,work,"2026-11")
    ledger=D._ledger(root,workspace)
    jobs=[]
    for p in D.PERIODS:
        target=L.storage_root(root)/p/"2026-11.parquet"
        cur=sha(target);record=ledger["months"][p]["2026-11"]
        path=txpath(workspace,p,"2026-11")
        require(cur==record["sha256"],"CUTOVER_NOV_LEDGER_DRIFT:"+p)
        if path.exists():
            prior=S._json(path)
            if prior.get("new_sha256")==cur:
                validate_prior(path,p,"2026-11",{cur})
                continue
        e=j["entries"][p]
        require(cur==e["new"],"CUTOVER_NOV_NOT_ORIGINAL_MIGRATION:"+p)
        validate_prior(path,p,"2026-11",{e["old"],e["new"]})
        backup=None
        if e["old"] is not None:
            require(sha(e["backup"])==e["old"],"CUTOVER_NOV_MIGRATION_BACKUP_CHANGED")
            backup={"path":e["backup"],"sha256":e["old"]}
        with pq.ParquetFile(target) as pf: rows=pf.metadata.num_rows
        jobs.append((p,path,txdoc(p,"2026-11",e["old"],cur,backup,rows,proof)))
    for p,path,doc in jobs:
        if path.exists():
            digest=sha(path)
            P.backup_once(path,workspace/"backups"/"paid241-transaction-bridge"/p/(digest+".json"),digest)
        S._save(path,doc)
        emit("NOV_PROTECTED_TRANSACTION_RECONCILED="+p)
    return len(jobs)

def scale_file(source,destination,period,expected_keys,expected_volumes,rule):
    """Only volume changes, all other columns/rows retain exact values/order."""
    groups=defaultdict(lambda:[0,0.,0.])
    total=0;changed=0
    with pq.ParquetFile(source) as pf,pq.ParquetWriter(destination,pf.schema_arrow,compression="zstd") as writer:
        for batch in pf.iter_batches(batch_size=65536):
            table=pa.Table.from_batches([batch])
            candidates=pc.match_substring_regex(table["symbol"],C.PATTERN).to_pylist()
            mask=[False]*len(candidates)
            symbols=table["symbol"].to_pylist();stamps=table["ts"].to_pylist()
            vols=table["volume"].to_pylist();amounts=table["amount"].to_pylist()
            for i,is_bj in enumerate(candidates):
                if not is_bj: continue
                k=(str(L.market_ts_day(stamps[i])),L.normal_symbol(symbols[i]))
                require(k in expected_keys,"OCT_BJ_CORRECTION_UNEXPECTED_KEY:"+str(k))
                mask[i]=True
                g=groups[k];g[0]+=1;g[1]+=vols[i];g[2]+=amounts[i]
            new=pc.if_else(pa.array(mask),pc.multiply(table["volume"],100.),table["volume"])
            output=table.set_column(table.schema.get_field_index("volume"),"volume",new)
            writer.write_table(output)
            total+=table.num_rows;changed+=sum(mask)
    if period=="1min":
        require(set(groups)==expected_keys,"OCT_BJ_CORRECTION_MINUTE_KEY_SET")
        for k,g in groups.items():
            require(g[0]==(240 if k in S.OCT_LEGACY_EXCEPTIONS else 241),"OCT_BJ_CORRECTION_GRID")
    else:
        # Prior migration intentionally omitted the single legacy BJ stockday
        # from derived reconstruction. Never invent missing higher-period rows.
        missing=expected_keys-set(groups)
        require(missing<={("2026-10-08","BJ920088")},"OCT_BJ_CORRECTION_DERIVED_MISSING_KEYS")
        for k,(n,v,a) in groups.items():
            require(n==240//D.BARS[period],"OCT_BJ_CORRECTION_DERIVED_COUNT")
            base=expected_volumes[k]
            require(math.isclose(v,base[1]*rule["volume_factor"],rel_tol=1e-9,abs_tol=.001)
                    and math.isclose(a,base[2]*rule["amount_factor"],rel_tol=1e-9,abs_tol=.001),
                    "OCT_BJ_CORRECTION_DERIVED_ORIGINAL_UNIT_DRIFT:"+str(k))
    # Compare complete logical columns in fixed batches across old/new files.
    with pq.ParquetFile(source) as a,pq.ParquetFile(destination) as b:
        require(a.schema_arrow==b.schema_arrow and a.metadata.num_rows==b.metadata.num_rows==total,
                "OCT_BJ_CORRECTION_FOOTER")
        for x,y in zip(a.iter_batches(batch_size=65536),b.iter_batches(batch_size=65536),strict=True):
            for name in x.schema.names:
                if name!="volume":
                    require(x.column(x.schema.get_field_index(name)).equals(y.column(y.schema.get_field_index(name))),
                            "OCT_BJ_CORRECTION_NONVOLUME_CHANGED:"+name)
            m=pc.match_substring_regex(x.column(x.schema.get_field_index("symbol")),C.PATTERN)
            v=x.column(x.schema.get_field_index("volume"))
            require(pc.if_else(m,pc.multiply(v,100.),v).equals(y.column(y.schema.get_field_index("volume"))),
                    "OCT_BJ_CORRECTION_VOLUME_READBACK")
    return total,changed,groups

def prepare(root,workspace,work,folder,emit):
    j,proof=migration(root,work,MONTH)
    base=L.storage_root(root)
    state=S.state_for(root,workspace=workspace);derived=D._ledger(root,workspace)
    entry=state["periods"]["1min"][MONTH]
    require(entry["sha256"]==OLD==j["entries"]["1min"]["new"],"OCT_BJ_CORRECTION_MINUTE_IDENTITY")
    require(sha(base/"day"/(MONTH+".parquet"))==DAY,"OCT_BJ_CORRECTION_DAY_IDENTITY")
    report=C.run(root,workspace)
    require(report["day_factor_counts"]=={"DAY_SUPPORTS_X100":1356}
            and report["joint_evidence_counts"]=={"DAY_SUPPORTS_X100|PRICE_SUPPORTS_X100":1355,
                "DAY_SUPPORTS_X100|PRICE_UNIT_AMBIGUOUS":1},"OCT_BJ_CORRECTION_UNIT_EVIDENCE")
    refs={C.key(r):r for r in C.bj_rows(base/"day"/(MONTH+".parquet"),["ts","symbol","volume","amount"])
          if str(L.market_ts_day(r["ts"])) in DAYS}
    require(len(refs)==1356,"OCT_BJ_CORRECTION_REFERENCE_SCOPE")
    rules=M.read_rules(root,workspace,state)["periods"]
    targets={p:base/p/(MONTH+".parquet") for p in PERIODS}
    targets.update({"minute_ledger":workspace/"commits.json","derived_ledger":workspace/"four_cycle_commits.json"})
    for p in D.PERIODS: targets["tx_"+p]=txpath(workspace,p,MONTH)
    before={k:sha(p) for k,p in targets.items()}
    files={};counts={};volumes={}
    for p in PERIODS:
        e=j["entries"][p]
        require(before[p]==e["new"],"OCT_BJ_CORRECTION_PHYSICAL_DRIFT:"+p)
        if e["old"] is not None:
            require(sha(e["backup"])==e["old"],"OCT_BJ_ORIGINAL_MIGRATION_BACKUP_CHANGED:"+p)
        if p!="1min":
            require(derived["months"][p][MONTH]["sha256"]==before[p],"OCT_BJ_CORRECTION_LEDGER_DRIFT")
            validate_prior(targets["tx_"+p],p,MONTH,{e["old"],e["new"]})
        dst=folder/(p+".parquet")
        require(not dst.is_symlink(),"OCT_BJ_CORRECTION_LINK")
        dst.unlink(missing_ok=True)
        rows,changed,groups=scale_file(targets[p],dst,p,set(refs),volumes,rules.get(p))
        if p=="1min":
            volumes=groups
            require(changed==326795,"OCT_BJ_CORRECTION_MINUTE_ROWS")
            for k,g in groups.items():
                require(C.fit(g[1]*100,refs[k]["volume"],200) and C.fit(g[2],refs[k]["amount"],1000),
                        "OCT_BJ_CORRECTION_DAY_CHECK")
        counts[p]={"total_rows":rows,"volume_rows_scaled":changed,"stockdays":len(groups)}
        files[p]=dst
        emit("OCT_BJ_VOLUME_STAGED="+json.dumps({"period":p,**counts[p]}))
    new=copy.deepcopy(state);old_entry=new["periods"]["1min"][MONTH]
    old_entry["sha256"]=sha(files["1min"])
    old_entry["bj_volume_correction"]={"factor":100,"previous_physical_sha256":OLD,"day_sha256":DAY,
        "stockdays":1356,"volume_rows_scaled":counts["1min"]["volume_rows_scaled"]}
    for p in D.PERIODS:
        derived["months"][p][MONTH].update(sha256=sha(files[p]),source_month_sha256=old_entry["sha256"])
    for k,doc in (("minute_ledger",new),("derived_ledger",derived)):
        files[k]=folder/(k+".json");S._save(files[k],doc)
    backups=workspace/"backups"/"paid241-oct-bj-volume"
    for p in D.PERIODS:
        k="tx_"+p;files[k]=folder/(k+".json")
        S._save(files[k],txdoc(p,MONTH,before[p],sha(files[p]),
            {"path":str(backups/(p+".parquet")),"sha256":before[p]},counts[p]["total_rows"],proof))
    entries={}
    for k,target in targets.items():
        require(sha(target)==before[k],"OCT_BJ_CORRECTION_INPUT_CHANGED:"+k)
        backup=backups/(k+target.suffix)
        if before[k]: P.backup_once(target,backup,before[k])
        entries[k]={"old":before[k],"new":sha(files[k]),"backup":str(backup) if before[k] else None}
    doc={"format":FORMAT,"root":str(base.resolve()),"day_sha256":DAY,"migration_proof":proof,
        "entries":entries,"counts":counts}
    S._save(folder/"journal.json",doc)
    return doc

def targets_for(root,workspace):
    targets={p:L.storage_root(root)/p/(MONTH+".parquet") for p in PERIODS}
    targets.update({"minute_ledger":workspace/"commits.json","derived_ledger":workspace/"four_cycle_commits.json"})
    for p in D.PERIODS: targets["tx_"+p]=txpath(workspace,p,MONTH)
    return targets

def commit(root,workspace,folder,doc,emit):
    targets=targets_for(root,workspace);entries=doc["entries"]
    require(doc["format"]==FORMAT and doc["root"]==str(L.storage_root(root).resolve())
        and set(entries)==set(targets) and entries["1min"]["old"]==OLD
        and doc["day_sha256"]==DAY and sha(L.storage_root(root)/"day"/(MONTH+".parquet"))==DAY,
        "OCT_BJ_CORRECTION_JOURNAL")
    for k,target in targets.items():
        e=entries[k];cur=sha(target)
        require(cur in (e["old"],e["new"]),"OCT_BJ_CORRECTION_EXTERNAL_CHANGE:"+k)
        if e["old"] is not None:
            backup=workspace/"backups"/"paid241-oct-bj-volume"/(k+target.suffix)
            require(e["backup"]==str(backup) and sha(backup)==e["old"],"OCT_BJ_CORRECTION_BACKUP")
        if cur!=e["new"]: require(sha(folder/(k+target.suffix))==e["new"],"OCT_BJ_CORRECTION_STAGE")
    for k,target in targets.items():
        e=entries[k]
        if sha(target)==e["new"]: continue
        target.parent.mkdir(parents=True,exist_ok=True)
        scratch=target.with_name(target.name+".bj-volume.part")
        require(not scratch.is_symlink(),"OCT_BJ_CORRECTION_SCRATCH_LINK")
        scratch.unlink(missing_ok=True)
        with (folder/(k+target.suffix)).open("rb") as src,scratch.open("xb") as dst:
            shutil.copyfileobj(src,dst,1024*1024);dst.flush();os.fsync(dst.fileno())
        require(sha(scratch)==e["new"] and sha(target)==e["old"],"OCT_BJ_CORRECTION_SWAP_PRECHECK")
        os.replace(scratch,target)
        require(sha(target)==e["new"],"OCT_BJ_CORRECTION_POST_SWAP")
        emit("OCT_BJ_VOLUME_SWAPPED="+k)
    require(all(sha(targets[k])==e["new"] for k,e in entries.items()),"OCT_BJ_CORRECTION_FINAL")
    S._save(folder/"complete.json",{"format":FORMAT,"journal_sha256":sha(folder/"journal.json")})

def run(root,workspace,work,emit=print):
    import qmt_backtest_bulk_private as B
    root,workspace,work=map(Path,(root,workspace,work))
    work=B.check_work(work)
    require(workspace.name=="market_update" and workspace.parent==work.parent,"CUTOVER_WORKSPACE_SCOPE")
    folder=work/"repair_241_month"/"oct_bj_share_correction"
    require(not folder.is_symlink() and not folder.parent.is_symlink(),"CUTOVER_FOLDER_LINK")
    LIVE.WORK=workspace.parent
    with LIVE.exclusive_writer():
        require(not list(workspace.glob("intent-*.json")),"CUTOVER_PENDING_MINUTE_INTENT")
        n=reconcile_nov(root,workspace,work,emit)
        folder.mkdir(parents=True,exist_ok=True)
        if (folder/"journal.json").exists():
            doc=S._json(folder/"journal.json")
        else:
            doc=prepare(root,workspace,work,folder,emit)
        if (folder/"complete.json").exists():
            done=S._json(folder/"complete.json")
            require(done["format"]==FORMAT and done["journal_sha256"]==sha(folder/"journal.json"),
                    "OCT_BJ_CORRECTION_COMPLETE_DRIFT")
            for p in PERIODS:
                require(sha(L.storage_root(root)/p/(MONTH+".parquet"))==doc["entries"][p]["new"],
                        "OCT_BJ_CORRECTION_COMPLETED_PHYSICAL_DRIFT:"+p)
        else:
            commit(root,workspace,folder,doc,emit)
        return {"status":"PAID241_OCT_BJ_VOLUME_CORRECTED_AND_NOV_TRANSACTIONS_RECONCILED",
            "nov_transactions_reconciled":n,"oct_counts":doc["counts"],"qmt_calls":0,
            "day_week_month_unchanged":True,"h5_modified":False,"market_task_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","workspace","bulk-work"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if not a.apply: p.error("explicit --apply required")
    print("PAID241_FINISH_RESULT="+json.dumps(run(a.root,a.workspace,a.bulk_work),sort_keys=True),flush=True)

if __name__=="__main__": main()
