#!/usr/bin/env python3
"""Prepare five-stage integration on a locally modified four-stage verifier.
Never write canonical production files. Refuse unknown anchors or syntax.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess

def need(ok, label):
    if not ok:
        raise ValueError("LOCAL_MERGE_ANCHOR:"+label)

def once(s,old,new,label):
    need(s.count(old)==1,label)
    return s.replace(old,new,1)

def source(path):
    return path.read_text(encoding="utf-8-sig")

def function(text,name):
    tree=ast.parse(text)
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name]
    need(len(nodes)==1,name)
    node=nodes[0];lines=text.splitlines(keepends=True)
    return "".join(lines[node.lineno-1:node.end_lineno])

def verifier(local,incoming):
    need("TRADE_STATE" not in local,"already-integrated")
    new_assess=function(incoming,"assess")
    start=new_assess.index('    if stage == "TRADE_STATE":\n')
    end=new_assess.index('    if stage == "EIGHT_PERIODS":\n',start)
    block=new_assess[start:end]
    s=once(local,'    "EIGHT_PERIODS": "K线",','    "TRADE_STATE": "交易状态",\n    "EIGHT_PERIODS": "K线",',"names")
    s=once(s,'    "EIGHT_PERIODS": "MARKET_EIGHT_PERIOD_SUMMARY=",','    "TRADE_STATE": "QMT_DAILY_STATE=",\n    "EIGHT_PERIODS": "MARKET_EIGHT_PERIOD_SUMMARY=",',"markers")
    s=once(s,'if stage not in STAGES:','if stage not in (*STAGES, "TRADE_STATE"):',"assess-stage")
    s=once(s,'    if stage == "EIGHT_PERIODS":\n',block+'    if stage == "EIGHT_PERIODS":\n',"assess-branch")
    old_report=function(s,"report")
    report=once(old_report,'    for stage in STAGES:\n        item = raw.get(stage)',
        '    stages = (("TRADE_STATE",)+STAGES if "TRADE_STATE" in run.get("steps_expected", []) or "TRADE_STATE" in raw else STAGES)\n    for stage in stages:\n        item = raw.get(stage)',"report-stage-selection")
    need("len(STAGES)" in report,"report-stage-count")
    report=report.replace("len(STAGES)","len(stages)")
    if '({completed}/4)' in report:
        report=once(report,'({completed}/4)','({completed}/{len(stages)})',"report-notification-count")
    else:need('{completed}/{len(stages)}' in report,"report-notification-count")
    # Only loop through the dynamically selected stages, never change
    # financial routine-continuation or any local quality decision.
    report=once(report,'    for stage in STAGES:\n        item = sections[stage]',
        '    for stage in stages:\n        item = sections[stage]',"report-detail-loop")
    s=once(s,old_report,report,"report-replacement")
    ast.parse(s)
    return s

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",type=Path,required=True);p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--base",required=True)
    a=p.parse_args()
    local=a.repo/"ParquetLiveSync";incoming=a.pilot/"ParquetLiveSync"
    need(a.out.resolve().is_relative_to(a.pilot.resolve()) and not a.out.exists(),"output")
    a.out.mkdir()
    name="market_daily_verification.py"
    try:
        merged=verifier(source(local/name),source(incoming/name))
    except (ValueError,SyntaxError) as exc:
        # Print only actual local report to allow precise next repair.
        print("LOCAL_VERIFIER_REPORT_BEGIN",flush=True)
        print(function(source(local/name),"report"),flush=True)
        print("LOCAL_VERIFIER_REPORT_END",flush=True)
        raise
    (a.out/name).write_text(merged,encoding="utf-8")
    name2="scheduled-afternoon-update.ps1"
    base=a.out/"base-schedule.ps1"
    raw=subprocess.check_output(["git","-C",str(a.repo),"show",a.base+":ParquetLiveSync/"+name2])
    base.write_text(raw.decode("utf-8-sig").replace("\r\n","\n"),encoding="utf-8",newline="\n")
    left=a.out/"local-schedule.ps1";right=a.out/"incoming-schedule.ps1"
    left.write_text(source(local/name2),encoding="utf-8",newline="\n")
    right.write_text(source(incoming/name2),encoding="utf-8",newline="\n")
    result=subprocess.run(["git","merge-file","-p",str(left),str(base),str(right)],capture_output=True)
    need(result.returncode==0,"schedule-three-way-conflict")
    # Windows PowerShell 5.1 needs BOM for non-ASCII script text.
    (a.out/name2).write_bytes(b"\xef\xbb\xbf"+result.stdout)
    for p in (base,left,right):p.unlink()
    for n in ("qmt_daily_trade_state_snapshot.py","run-qmt-daily-state.ps1"):
        target=local/n
        need(not target.exists() or digest(target)==digest(incoming/n),"existing-component:"+n)
        (a.out/n).write_bytes((incoming/n).read_bytes())
    print("DAILY_STATE_LOCAL_MERGE_PREPARED="+json.dumps({"files":{n:digest(a.out/n) for n in
        ("market_daily_verification.py",name2,"qmt_daily_trade_state_snapshot.py","run-qmt-daily-state.ps1")},
        "local_routine_continuation_preserved": "routine_continuation" in merged if "routine_continuation" in source(local/"market_daily_verification.py") else None,
        "production_files_written":False},sort_keys=True),flush=True)
if __name__=="__main__":main()
