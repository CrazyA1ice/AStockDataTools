#!/usr/bin/env python3
"""Offline mixed-table financial batch stage and date-blocker diagnosis.

Use only the exact existing 40-stock cache capture, never contact QMT.
Stage 14 Capital extensions with their strict multiset-superset holder
tables as one nine-table unit per stock. Raw archive only; no production
writes, activation, pending release, or certified publication-date mapping.
"""
from __future__ import annotations
import argparse,json,sys
from collections import Counter
from datetime import date
from pathlib import Path

import financial_conflict_evidence_pilot as F
import financial_conflict_offline_preview as O
import screen_capital_extensions_grouped as Q
import stage_capital_extension_transaction as S
from recheck_exact_open_conflicts import daily_priority_window

LEDGER_SHA="2b5d663f92b0cbdb34a98d75f56d774fe47db3d16654c458a36d0cee9baee13d"
PRIOR_LEDGER_SHA="8c7b837e3010266034801942e1179f63ac0568109212b5560d10b410a6a1e6f8"
BATCH_JOURNAL_SHA="d3c1de71619427ae165b2f29fff891c2bbda65bf7c18fcfb223c47b02e72c666"
FORMAT="capital_mixed_table_stage_v1"
ASOF=O.ASOF
STAGE="capital-mixed-table-stage-20261215"
require=F.require
PINS={
    "002367.SZ":(1,"fb4f20b18c5ad4a49643e01a314f84a36846c7aa9cfc8610acd750da3cb1bead",109,1,{"Top10Holder":15}),
    "300005.SZ":(1,"dd672bae761800ee834180fd42f717e4e8b435fc65cc62e39323b0f968c8ffe2",123,1,{"HolderNum":1}),
    "300044.SZ":(1,"7191c763cab080326e03767dadfa6fc7640611ed8783bbeb511851be8599283b",145,1,{"HolderNum":2}),
    "301004.SZ":(1,"8a193a69a777ee97bb937810ee3f26816256e0b34fae050cc89bc9cc156202b8",49,2,{"Top10Holder":10}),
    "600033.SH":(1,"2ffe5915d5ba4d345d321032b79f950a136fa32509f545052b8af0bb29d721a8",118,1,{"HolderNum":1}),
    "301023.SZ":(2,"bc14c8a785cd1b9ea4f6cf0adddbfcfedb5625f1e9a52779234b7c1ddc9ce3d2",55,1,{"HolderNum":1}),
    "600106.SH":(2,"751f44357a783417adc1dc3e21dd5d8ae0391d8712a2450d2fd8204a16008e4b",138,1,{"Top10Holder":10}),
    "002460.SZ":(3,"3ddabf918b32fca1868ec9503b7bebf0186a85e392b80e8b9912b7acca41e684",165,1,{"HolderNum":1,"Top10FlowHolder":10,"Top10Holder":11}),
    "002471.SZ":(3,"16b886fb51ebc738cb54f6a9c779980186a591aec62531eda7a75d1ef8f320cd",107,1,{"Top10Holder":16}),
    "300119.SZ":(3,"af9c1eae55968acf9a1628bf4f679bf72de2964c43022a9316c35f42425ed994",113,1,{"HolderNum":2}),
    "301026.SZ":(3,"358ad3d4c05f2b7fd9cd2a4d51032c5c49627a382265b396d025b41f8932f7e1",42,1,{"Top10FlowHolder":10,"Top10Holder":10}),
    "600160.SH":(3,"26e5c33cdf85c5475192ed529dd7615ef2e698734d468db1583a7d814d7a81c2",143,2,{"HolderNum":1}),
    "301035.SZ":(4,"6b4203d22f0d66d95fa6c7490f8c6920ed103d84cf956e74fedb3ec2747a6951",37,1,{"Top10FlowHolder":10,"Top10Holder":10}),
    "600187.SH":(4,"0f5c780a48b8a1d645484a0bd054a59e3fbb16017ad21b776c7942c37b89bfca",132,1,{"Top10Holder":8}),
}
DATE_PINS={
    "301018.SZ":(1,"02d5a9403e1dc60dad64b3057e15655e5f8f168c834b264ee0f2cf080f12cda6"),
    "600062.SH":(1,"afdf3c20e0106892d7737e1025d38ae5b88264782c0920dc1221ccca625bedb4"),
    "002386.SZ":(2,"876223e7e725a50e473b1ef1ced058caec6e634e8cd20703709eb2fc5b6052a0"),
    "300052.SZ":(2,"580b590769f7d502f6f0e423ba85466d10d41f745f9cc6e798dfc27ab10eaf10"),
    "600114.SH":(2,"c8a184954b8cd7438b475a4ee3331efc8724a41b7eed36cf5bcb71f4249824aa"),
    "300093.SZ":(3,"01fc445c22b578a6e92ec1a12127bf78ad0d7a0b5b06e471702c2261adcba94d"),
    "301033.SZ":(3,"6d5654d0bb6578bf59b6adce97d2f970bdba689a8327143542373a6bb0776a24"),
    "300133.SZ":(4,"c24931858f41cdbb342520e6c88e4aed843a595c08c6edd0c0d49a720eac895c"),
    "600186.SH":(4,"fc71963a4c77d5b82b0f97c59efe80eb9684fa66890433669a17b319efcbc80d"),
}
CAPTURE_PINS={
    1:("3893cd7675518ab818f52c31de479b8f2a3dc554851dae6d4ac8c09ba03e52f0","1854909ae98045e0fc0f7304e46b689bb4d4a8d16b952d739429b18fc5e0551c"),
    2:("e2bfc9dfb458d546c09c18817e8c181fa2eef7cb98966d9745da8f6f9021703a","6bfed6a253514699d8c0182c810821d7ed90b6af7b01b434b6ec77dc859742c3"),
    3:("ac8291acf0aff8844ea0819e60cfeea5e30a5a2b40e48a8314dcbd120134f97d","e3cb7e249d41f83efc0f6866449cfb44306ac69c93d9477be3f8ef65bacf11ac"),
    4:("d934bd28c9b5cbfa6997a3f217ff3e9ae9390f3d498cf2a056bc6253fd19eb31","d98eba13c7607a86bd072d0421f103c6f3fd5d8f85eac92085c748d8c71dc79d"),
}

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def strict_delta(saved,current,old_date,expected):
    """Preserve all old typed raw rows including duplicate multiplicities."""
    require(not (saved-current),"MIXED_OTHER_TABLE_HISTORY_LOSS")
    n=sum((current-saved).values())
    require(n==expected,"MIXED_OTHER_TABLE_ADDITION_COUNT")
    require(old_date is None or old_date<=ASOF,"MIXED_FUTURE_BASELINE")
    if n:
        require(old_date is None or old_date<ASOF,"MIXED_SAME_DAY_TABLE_VERSION")
    return dict(prior_union_rows=sum(saved.values()),current_rows=sum(current.values()),
        added_rows=n,previous_asof=old_date,
        action="CREATE_RAW_VERSION" if n else "UNCHANGED_OR_NO_SOURCE_RECORDS",
        publication_semantics_certified=False)

def value_shape(value):
    """Report encoding categories only, never raw source dates or values."""
    if value is None:return "NULL"
    if type(value) is bool:return "BOOLEAN"
    if type(value) is int:
        if value==0:return "ZERO_INTEGER"
        return "INTEGER_"+str(len(str(abs(value))))+"_DIGITS"
    if type(value) is float:return "FLOAT"
    if type(value) is str:
        if not value.strip():return "EMPTY_STRING"
        if value.strip()=="0":return "ZERO_STRING"
        if value.isascii() and value.isdigit():return "STRING_"+str(len(value))+"_DIGITS"
        if O.provider_date(value) is not None:return "ISO_CALENDAR_STRING"
        return "OTHER_STRING"
    return "OTHER_TYPE"

def date_profile(saved,fresh,asof):
    old={S.typed_key(json.loads(r)) for r in saved}
    counts=Counter()
    for r in fresh:
        if S.typed_key(r) in old:continue
        rp=O.provider_date(r.get("m_timetag"));ann=O.provider_date(r.get("m_anntime"))
        if rp is None or ann is None:
            reason="UNVERIFIED_DATE_ENCODING"
        elif rp>ann:reason="REPORT_AFTER_ANNOUNCEMENT"
        elif ann>date.fromisoformat(asof):reason="ANNOUNCEMENT_AFTER_OBSERVATION"
        else:reason="CALENDAR_DATES_VALID"
        counts[(reason,value_shape(r.get("m_timetag")),value_shape(r.get("m_anntime")))]+=1
    return [dict(reason=a,report_shape=b,announcement_shape=c,rows=n)
        for (a,b,c),n in sorted(counts.items())]

def capture(E,workspace,group,codes):
    folder=workspace/"capital-extension-grouped-screen-20261215"/("group-%02d"%group)
    rec=folder/"receipt.json";source=folder/"source.json";intent=folder/"intent.json"
    for path in (rec,source,intent):E._path_check(path)
    a,b=CAPTURE_PINS[group]
    require(F.sha(rec)==a and F.sha(source)==b,"MIXED_CAPTURE_PIN")
    binding=dict(format=Q.FORMAT,ledger_sha256=PRIOR_LEDGER_SHA,symbols=codes,
        qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
    d=read(rec)
    require(all(d.get(k)==v for k,v in binding.items()) and d["status"]=="CAPTURED"
        and d["source_sha256"]==b and read(intent)==binding,"MIXED_CAPTURE_SCOPE")
    present,missing=Q.validate_source(source,codes,E.FIN_TABLES)
    require(not missing,"MIXED_CAPTURE_MISSING")
    return folder,present

def check_stock(E,I,extra,folder,code,fresh,pin,group,status):
    path=folder/code/"receipt.json";E._path_check(path)
    require(F.sha(path)==pin,"MIXED_STOCK_RECEIPT_PIN")
    d=read(path)
    require(d["format"]==Q.FORMAT and d["symbol"]==code
        and d["observation_asof"]==ASOF and d["ledger_sha256"]==PRIOR_LEDGER_SHA
        and d["capture_receipt_sha256"]==CAPTURE_PINS[group][0]
        and d["source_sha256"]==CAPTURE_PINS[group][1]
        and d["classification"]["status"]==status
        and d["formal_files_written"] is False and d["admission_authorized"] is False
        and d["qmt_download_calls"]==0,"MIXED_STOCK_SCOPE")
    inventory=O.old_inventory(E,extra,code,E.FIN_TABLES)
    require(O.digest(inventory)==d["old_inventory_sha256"]
        and len(inventory)==d["historical_files"],"MIXED_STOCK_INVENTORY")
    checks=F.compare(I,E,extra,code,fresh)
    require(checks==d["nine_table_checks"],"MIXED_STOCK_COMPARISON")
    return d,inventory

def stage_table(E,extra,out,code,table,records):
    arrow=E.snapshot_table(ASOF,code,table,records)
    require(arrow.schema==E.RAW_SCHEMA and arrow.num_rows==len(records)
        and arrow.num_rows>0,"MIXED_ARROW_SCHEMA")
    target=E._snapshot_path(extra,"financial/"+table+"/"+code,ASOF,arrow)
    pin=E._financial_active_path(extra,code,table,ASOF)
    private=out/table/target.name;part=private.with_name(private.name+".part")
    for p in (target,pin,private,part):E._path_check(p)
    require(not target.exists() and not pin.exists()
        and E._financial_snapshot_file(extra,code,table,ASOF) is None,"MIXED_TARGET_EXISTS")
    private.parent.mkdir(parents=True,exist_ok=True)
    if not private.exists():
        import pyarrow.parquet as pq
        require(not part.exists(),"MIXED_STAGE_INTERRUPTED")
        pq.write_table(arrow,part,compression="zstd")
        require(E._read_closed_parquet(part).equals(arrow,check_metadata=False),"MIXED_ARROW_ROUNDTRIP")
        part.rename(private)
    require(E._read_closed_parquet(private).equals(arrow,check_metadata=False),"MIXED_PRIVATE_VALUES")
    return dict(filename=private.name,sha256=F.sha(private),rows=arrow.num_rows,
        target=str(target),pin=str(pin),earliest_observation_date="2026-12-16",
        raw_archive_only=True,provider_publication_semantics_certified=False)

def run(root,module):
    if daily_priority_window():return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    import capital_extension_batch_guard as G
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    require(Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and Path(G.__file__).resolve()==module/"capital_extension_batch_guard.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent,
        "MIXED_PRODUCTION_SCOPE")
    ledger=workspace/"financial-cache-progress.json"
    prior_dir=workspace/G.STAGE
    before=prior_dir/"ledger.before.json";old_journal=prior_dir/"journal.json"
    out=workspace/STAGE
    for path in (ledger,before,old_journal,out,prior_dir/"apply-receipt.json"):E._path_check(path)
    with E.LIVE.exclusive_writer():
        require(F.sha(ledger)==LEDGER_SHA and F.sha(before)==PRIOR_LEDGER_SHA
            and F.sha(old_journal)==BATCH_JOURNAL_SHA,"MIXED_LEDGER_PIN")
        state=read(ledger);prev=read(before);groups=Q.select(prev)
        completed=read(prior_dir/"apply-receipt.json")
        require(completed["status"]=="CAPITAL_BATCH_COMMITTED"
            and completed["journal_sha256"]==BATCH_JOURNAL_SHA
            and completed["ledger_after_sha256"]==LEDGER_SHA
            and completed["daily_plan_replay"]=="11/11 PASS","MIXED_PREVIOUS_COMMIT")
        for code in G.PINS:prev["pending"].pop(code)
        require(prev==state and len(state["pending"])==396
            and state["root"]==str(extra.resolve())
            and set(PINS)|set(DATE_PINS)<=set(state["pending"])
            and not (set(PINS)&set(G.PINS)),"MIXED_EXACT_LEDGER_DELTA")
        # Reuse the captured first-stock source and the four sealed groups.
        _,first=O.read_evidence(workspace/"financial-conflict-pilot-20261215",O.TARGET,E.FIN_TABLES)
        plan,staged=I._plan_symbol(extra,O.TARGET,ASOF,first,
            capital_approved_symbol=O.TARGET,capital_extension_workspace=workspace)
        require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
            "MIXED_FIRST_REPLAY")
        out.mkdir(exist_ok=True)
        plans={};profiles={};totals=Counter();snapshots=Counter()
        capital_rows=capital_keys=variants=historical_files=0
        replays=1
        for group,codes in enumerate(groups,1):
            if daily_priority_window():return 75
            folder,present=capture(E,workspace,group,codes)
            for code in codes:
                fresh=present[code]
                if code in G.PINS:
                    plan,staged=I._plan_symbol(extra,code,ASOF,fresh,
                        capital_approved_symbol=code,capital_extension_workspace=workspace)
                    require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
                        "MIXED_PREVIOUS_REPLAY:"+code)
                    replays+=1
                    continue
                if code in DATE_PINS:
                    g,receipt=DATE_PINS[code]
                    require(g==group,"MIXED_DATE_GROUP")
                    d,inventory=check_stock(E,I,extra,folder,code,fresh,receipt,group,"BLOCKED_ADDED_DATE_EVIDENCE")
                    _,saved=I._prior_rows(extra,code,"Capital")
                    profile=date_profile(saved,fresh["Capital"],ASOF)
                    require(profile and any(x["reason"]!="CALENDAR_DATES_VALID" for x in profile),
                        "MIXED_DATE_BLOCKER_CHANGED")
                    profiles[code]=dict(receipt_sha256=receipt,profile=profile,
                        remains_blocked=True,admission_authorized=False)
                    continue
                if code not in PINS:continue
                g,receipt,n,k,expected=PINS[code]
                require(g==group,"MIXED_GROUP")
                d,inventory=check_stock(E,I,extra,folder,code,fresh,receipt,group,"CAPITAL_EXTENSION_OTHER_ADDITIONS_REVIEW")
                info=d["classification"]
                require(info["conflicting_tables"]==["Capital"] and info["other_table_additions"]==expected,
                    "MIXED_EXPECTED_TABLE_SCOPE")
                day,old=I._prior_rows(extra,code,"Capital")
                require(old and day<ASOF,"MIXED_CAPITAL_BASELINE")
                preview=O.extension_preview(old,fresh["Capital"],ASOF)
                require(preview==info["capital_preview"] and preview["status"]=="PRIVATE_VERSION_PREVIEW_ELIGIBLE"
                    and preview["proof"]["new_keys"]==n and preview["proof"]["added_keys"]==k
                    and preview["proof"]["old_keys"]==n-k,"MIXED_CAPITAL_PROOF")
                policy=S.prepare_allowance(old,fresh["Capital"],I._rows,ASOF)
                recomputed,versions=G.old_history(extra,code,dict(old_inventory=inventory,policy=policy),I._rows)
                require(recomputed==old,"MIXED_CAPITAL_HISTORY")
                cur=I._rows(fresh["Capital"])
                replay=G.exact_replay(policy,old,old|cur,fresh["Capital"],I._rows,ASOF,n,k)
                # All nine tables must pass before creating any private snapshot.
                reports={}
                for table in E.FIN_TABLES:
                    if table=="Capital":continue
                    old_date,saved=I._prior_rows(extra,code,table)
                    reports[table]=strict_delta(saved or Counter(),I._rows(fresh[table]),old_date,expected.get(table,0))
                require(set(t for t,r in reports.items() if r["added_rows"])==set(expected),"MIXED_OTHER_SCOPE")
                _,counts=S.consumer_rows(fresh["Capital"],ASOF)
                require(counts["ambiguous_report_rows"]==0,"MIXED_CAPITAL_AMBIGUOUS")
                staged_tables={}
                for table in ("Capital",*sorted(expected)):
                    staged_tables[table]=stage_table(E,extra,out/code,code,table,fresh[table])
                    snapshots[table]+=1
                totals.update(expected)
                capital_rows+=n;capital_keys+=k;variants+=replay["m_quarter_differences"]
                historical_files+=len(inventory)
                require(O.old_inventory(E,extra,code,E.FIN_TABLES)==inventory,"MIXED_HISTORY_DRIFT")
                plans[code]=dict(symbol=code,group=group,receipt_sha256=receipt,
                    capture_receipt_sha256=CAPTURE_PINS[group][0],source_sha256=CAPTURE_PINS[group][1],
                    old_inventory=inventory,old_inventory_sha256=O.digest(inventory),
                    old_capital_versions=versions,policy=policy,policy_sha256=O.digest(policy),
                    capital_added_keys=k,allowed_missing_variants=replay["m_quarter_differences"],
                    strict_other_tables=reports,staged_tables=staged_tables,
                    capital_private_query=counts,admission_authorized=False)
                print("CAPITAL_MIXED_STAGED_STOCK="+json.dumps(dict(symbol=code,capital_rows=n,
                    added_keys=k,strict_other_additions=expected,staged_tables=staged_tables,
                    allowed_missing_variants=replay["m_quarter_differences"],
                    old_inventory_sha256=O.digest(inventory),policy_sha256=O.digest(policy)),sort_keys=True),flush=True)
            require(F.sha(ledger)==LEDGER_SHA,"MIXED_LEDGER_DRIFT")
        require(set(plans)==set(PINS) and set(profiles)==set(DATE_PINS) and replays==11
            and capital_rows==1476 and capital_keys==16 and sum(snapshots.values())==32
            and dict(totals)=={"Top10Holder":90,"HolderNum":9,"Top10FlowHolder":30},
            "MIXED_BATCH_TOTALS")
        for code,p in plans.items():
            require(O.old_inventory(E,extra,code,E.FIN_TABLES)==p["old_inventory"],"MIXED_FINAL_HISTORY")
            for table,t in p["staged_tables"].items():
                require(F.sha(out/code/table/t["filename"])==t["sha256"],"MIXED_FINAL_CANDIDATE")
        for group,codes in enumerate(groups,1):
            f=workspace/G.SCREEN/("group-%02d"%group)
            require(F.sha(f/"receipt.json")==CAPTURE_PINS[group][0] and F.sha(f/"source.json")==CAPTURE_PINS[group][1],
                "MIXED_FINAL_SOURCE")
        require(F.sha(ledger)==LEDGER_SHA and not daily_priority_window(),"MIXED_FINAL_LEDGER")
        post=read(ledger)
        for code in plans:post["pending"].pop(code)
        require(len(post["pending"])==382,"MIXED_PENDING_POSTIMAGE")
        date_totals=Counter()
        for p in profiles.values():
            for row in p["profile"]:date_totals[row["reason"]]+=row["rows"]
        journal=dict(format=FORMAT,status="PREPARED_PRIVATE_NOT_APPLIED",asof=ASOF,
            ledger_sha256=LEDGER_SHA,prior_batch_journal_sha256=BATCH_JOURNAL_SHA,
            post_ledger_semantic_sha256=O.digest(post),stocks=14,snapshots=32,
            capital_rows=capital_rows,capital_added_keys=capital_keys,
            other_added_raw_rows=dict(totals),snapshots_by_table=dict(snapshots),
            total_candidate_raw_rows=sum(t["rows"] for p in plans.values() for t in p["staged_tables"].values()),
            allowed_missing_variants=variants,historical_files=historical_files,
            previous_daily_plan_replay="11/11 PASS",pending_before=396,pending_after_proposed=382,
            plans=plans,date_blockers=profiles,date_blocker_row_reasons=dict(date_totals),
            qmt_cache_reads=0,qmt_download_calls=0,formal_files_written=False,
            pending_modified=False,policy_installed=False,admission_authorized=False,
            consumer_integration_verified=False,provider_publication_semantics_certified=False)
        path=out/"journal.json";E._path_check(path)
        if path.exists():require(read(path)==journal,"MIXED_JOURNAL_DRIFT")
        else:F.write_new(path,journal)
        print("CAPITAL_MIXED_DATE_BLOCKERS="+json.dumps(dict(stocks=9,profiles=profiles,
            row_reasons=dict(date_totals),admission_authorized=False),sort_keys=True),flush=True)
        print("CAPITAL_MIXED_STAGE="+json.dumps({k:v for k,v in journal.items() if k not in ("plans","date_blockers")}|
            dict(journal_sha256=F.sha(path),journal_path=str(path)),sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    a=p.parse_args();return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
