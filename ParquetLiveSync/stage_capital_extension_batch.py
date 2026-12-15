#!/usr/bin/env python3
"""Prepare ten exact Capital snapshots as one bounded offline transaction.

Read existing sealed group source and all nine table histories. Verify the
future daily guard, immutable source versions, candidate Arrow data, and
ledger postimage. No official writes or activation.
"""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
from collections import Counter
import screen_capital_extensions_grouped as Q
import financial_conflict_offline_preview as O
import financial_conflict_evidence_pilot as F
import stage_capital_extension_transaction as S
from recheck_exact_open_conflicts import daily_priority_window

def run(root,module):
    if daily_priority_window():return 75
    module=module.resolve();sys.path.insert(0,str(module))
    import qmt_extra_data as E
    import qmt_extra_financial_cache_import as I
    # The new guard is not deployed; load it from this detached checkout.
    import capital_extension_batch_guard as G
    workspace=module/"work"/"qmt_extra";extra=E._storage(root)
    ledger=workspace/"financial-cache-progress.json";out=workspace/G.STAGE
    for p in (ledger,out):E._path_check(p)
    G.require(Path(I.__file__).resolve()==module/"qmt_extra_financial_cache_import.py"
        and E.WORK.resolve()==workspace and E.LIVE.WORK.resolve()==workspace.parent
        and Path(G.__file__).resolve()==Path(__file__).resolve().with_name("capital_extension_batch_guard.py"),
        "BATCH_STAGE_SCOPE")
    with E.LIVE.exclusive_writer():
        G.require(F.sha(ledger)==G.LEDGER_SHA,"BATCH_STAGE_LEDGER")
        state=json.loads(ledger.read_text(encoding="utf-8-sig"))
        G.require(state["root"]==str(extra.resolve()),"BATCH_STAGE_ROOT")
        groups=Q.select(state)
        G.require(set(G.PINS)<=set(sum(groups,[])),"BATCH_STAGE_SELECTION")
        # The first repair remains compatible after the new batch screening.
        _,first=O.read_evidence(workspace/"financial-conflict-pilot-20261215",O.TARGET,E.FIN_TABLES)
        plan,staged=I._plan_symbol(extra,O.TARGET,O.ASOF,first,
            capital_approved_symbol=O.TARGET,capital_extension_workspace=workspace)
        G.require(not staged and plan["Capital"]["scoped_m_quarter_semantic_exception"]["finite_extension_verified"],
            "BATCH_STAGE_FIRST_REPLAY")
        plans={};rows=0;added=0;variants=0
        for group,codes in enumerate(groups,1):
            if daily_priority_window():return 75
            folder=workspace/G.SCREEN/("group-%02d"%group)
            paths=[folder/"receipt.json",folder/"intent.json",folder/"source.json"]
            for p in paths:E._path_check(p)
            receipt,intent,source=paths
            binding=dict(format=Q.FORMAT,ledger_sha256=G.LEDGER_SHA,symbols=codes,
                qmt_download_calls=0,formal_files_written=False,admission_authorized=False)
            cap=json.loads(receipt.read_text(encoding="utf-8"))
            G.require(all(cap.get(k)==v for k,v in binding.items()) and cap["status"]=="CAPTURED"
                and json.loads(intent.read_text(encoding="utf-8"))==binding
                and F.sha(source)==cap["source_sha256"],"BATCH_STAGE_CAPTURE")
            present,missing=Q.validate_source(source,codes,E.FIN_TABLES)
            G.require(not missing,"BATCH_STAGE_CAPTURE_MISSING")
            for code in codes:
                if code not in G.PINS:continue
                G.require(G.PINS[code][0]==group,"BATCH_STAGE_GROUP")
                sub,d=G.read_receipt(workspace,code)
                G.require(d["source_sha256"]==cap["source_sha256"]
                    and d["capture_receipt_sha256"]==F.sha(receipt),"BATCH_STAGE_SOURCE_PIN")
                fresh=present[code];inventory=O.old_inventory(E,extra,code,E.FIN_TABLES)
                G.require(inventory==d["old_inventory"],"BATCH_STAGE_INVENTORY")
                results=F.compare(I,E,extra,code,fresh)
                G.require(results==d["nine_table_checks"],"BATCH_STAGE_COMPARISON")
                old,versions=G.old_history(extra,code,d,I._rows)
                old_date,saved=I._prior_rows(extra,code,"Capital")
                G.require(old==saved and old_date<G.ASOF,"BATCH_STAGE_OLD_UNION")
                G.require(S.prepare_allowance(old,fresh["Capital"],I._rows,G.ASOF)==d["policy"],
                    "BATCH_STAGE_POLICY")
                for table in E.FIN_TABLES:
                    if table=="Capital":continue
                    day,prior=I._prior_rows(extra,code,table)
                    G.require((day is None or day<=G.ASOF)
                        and (prior or Counter())==I._rows(fresh[table]),"BATCH_STAGE_OTHER_TABLE")
                n,k=G.PINS[code][3:];cur=I._rows(fresh["Capital"])
                replay=G.exact_replay(d["policy"],old,old|cur,fresh["Capital"],I._rows,G.ASOF,n,k)
                candidate=sub/d["candidate_filename"]
                arrow=E.snapshot_table(G.ASOF,code,"Capital",fresh["Capital"])
                G.require(F.sha(candidate)==G.PINS[code][2] and arrow.num_rows==n
                    and E._read_closed_parquet(candidate).equals(arrow,check_metadata=False),
                    "BATCH_STAGE_CANDIDATE")
                target=extra/"financial"/"Capital"/code/"snapshots"/candidate.name
                pin=E._financial_active_path(extra,code,"Capital",G.ASOF)
                marker=G.activation_path(workspace,code)
                for p in (target,pin,marker):E._path_check(p)
                G.require(not target.exists() and not pin.exists() and not marker.exists()
                    and E._financial_snapshot_file(extra,code,"Capital",G.ASOF) is None,
                    "BATCH_STAGE_TARGET_EXISTS")
                G.require(E._snapshot_path(extra,"financial/Capital/"+code,G.ASOF,arrow)==target,
                    "BATCH_STAGE_CONTENT_NAME")
                latest=versions[-1]
                oldrows=E._financial_snapshot_rows(extra,code,"Capital",latest["asof"])
                _,prior_counts=S.consumer_rows(oldrows,latest["asof"])
                _,new_counts=S.consumer_rows(fresh["Capital"],G.ASOF)
                G.require(new_counts["ambiguous_report_rows"]==0,"BATCH_STAGE_AMBIGUOUS")
                plans[code]=dict(receipt_sha256=G.PINS[code][1],candidate_sha256=G.PINS[code][2],
                    source_sha256=cap["source_sha256"],capture_receipt_sha256=F.sha(receipt),
                    candidate_filename=candidate.name,policy_sha256=d["policy_sha256"],
                    old_inventory_sha256=d["old_inventory_sha256"],historical_files=len(inventory),
                    old_versions=versions,rows=n,added_keys=k,allowed_missing_variants=replay["m_quarter_differences"],
                    proposed_snapshot=str(target),proposed_pin=str(pin),
                    prior_query=prior_counts,candidate_query=new_counts,earliest_consumer_date="2026-12-16")
                rows+=n;added+=k;variants+=replay["m_quarter_differences"]
                G.require(O.old_inventory(E,extra,code,E.FIN_TABLES)==inventory,"BATCH_STAGE_HISTORY_DRIFT")
        G.require(set(plans)==set(G.PINS) and rows==922 and added==13,"BATCH_STAGE_TOTALS")
        for code in plans:
            _,d=G.read_receipt(workspace,code)
            G.require(O.old_inventory(E,extra,code,E.FIN_TABLES)==d["old_inventory"],"BATCH_STAGE_FINAL_HISTORY_DRIFT")
        G.require(F.sha(ledger)==G.LEDGER_SHA and not daily_priority_window(),"BATCH_STAGE_FINAL_LEDGER")
        # Preserve every other ledger field, including retry and daily cursors.
        post=json.loads(ledger.read_text(encoding="utf-8-sig"))
        for code in plans:post["pending"].pop(code)
        G.require(len(post["pending"])==396,"BATCH_STAGE_POST_PENDING")
        out.mkdir(exist_ok=True)
        doc=dict(format="capital_extension_batch_stage_v1",status="PREPARED_PRIVATE_NOT_APPLIED",
            ledger_sha256=G.LEDGER_SHA,post_ledger_semantic_sha256=O.digest(post),
            pending_before=406,pending_after_proposed=396,stocks=len(plans),rows=rows,
            added_keys=added,allowed_missing_variants=variants,plans=plans,
            first_repair_daily_plan_replay="PASS",formal_files_written=False,
            policy_installed=False,pending_modified=False,admission_authorized=False,
            qmt_cache_reads=0,qmt_download_calls=0,consumer_integration_verified=False)
        journal=out/"journal.json";E._path_check(journal)
        if journal.exists():G.require(json.loads(journal.read_text(encoding="utf-8"))==doc,"BATCH_STAGE_JOURNAL_DRIFT")
        else:F.write_new(journal,doc)
        for code,p in sorted(plans.items()):
            print("CAPITAL_BATCH_STAGED_STOCK="+json.dumps(dict(symbol=code,**p),sort_keys=True),flush=True)
        print("CAPITAL_BATCH_STAGE="+json.dumps({k:v for k,v in doc.items() if k!="plans"}|
            dict(journal_sha256=F.sha(journal),journal_path=str(journal)),sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--module",type=Path,required=True)
    a=p.parse_args();return run(a.root,a.module)
if __name__=="__main__":sys.exit(main())
