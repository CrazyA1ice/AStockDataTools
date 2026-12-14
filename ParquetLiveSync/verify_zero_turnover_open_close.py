#!/usr/bin/env python3
"""Verify the narrow opening-quote fix against the owner's exact stock-day.
Only optionally deploy the two changed functions; never write market Parquet.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from datetime import date,datetime

BASE="028bd5dd4eb421c68ce1d628480fa3b046515cc9"
NAMES=("verify_materialized_ohlc","normal_qmt_day")

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def segment(text,name):
    items=[n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name==name]
    if len(items)!=1:raise ValueError("FUNCTION_ANCHOR:"+name)
    n=items[0];lines=text.splitlines(keepends=True)
    return n.lineno-1,n.end_lineno,"".join(lines[n.lineno-1:n.end_lineno])

def prepare(local,old,new):
    for name in NAMES:
        start,end,prior=segment(local,name)
        if prior!=segment(old,name)[2]:raise ValueError("LOCAL_FUNCTION_CHANGED:"+name)
        incoming=segment(new,name)[2]
        local="".join(local.splitlines(keepends=True)[:start])+incoming+"".join(local.splitlines(keepends=True)[end:])
    ast.parse(local)
    return local

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True)
    p.add_argument("--deploy",action="store_true")
    a=p.parse_args()
    local=a.module.resolve()
    here=Path(__file__).resolve().parent
    source=local/"update_market.py";old_sha=sha(source)
    old=subprocess.check_output(["git","-C",str(local.parent),"show",BASE+":ParquetLiveSync/update_market.py"]).decode("utf-8-sig").replace("\r\n","\n")
    new=(here/"update_market.py").read_text(encoding="utf-8-sig")
    merged=prepare(source.read_text(encoding="utf-8-sig"),old,new)
    with tempfile.TemporaryDirectory(prefix="QmtOpenClose-") as tmp:
        stage=Path(tmp)
        prepared=stage/"update_market.py"
        prepared.write_text(merged,encoding="utf-8")
        (stage/"market_sources.json").write_bytes((local/"market_sources.json").read_bytes())
        # Make dependencies resolve to installed production modules, not
        # detached worktree pilot data or stale code.
        sys.path[:]=[str(stage),str(local)]+[x for x in sys.path if Path(x or ".").resolve()!=here]
        import update_market as U
        if Path(U.__file__).resolve()!=prepared:raise RuntimeError("WRONG_MODULE")
        loader=unittest.TestLoader()
        suite=unittest.TestSuite(loader.discover(str(here/"tests"),pattern=p) for p in
            ("test_market_zero_turnover_open_close.py","test_market_updater.py"))
        result=unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful():return 2
        from xtquant import xtdata as X
        d=date(2026,12,10);symbol="SZ300462";code="300462.SZ"
        with U.LIVE.exclusive_writer():
            if sha(source)!=old_sha:raise RuntimeError("LOCAL_SOURCE_CHANGED")
            ref=U._reference_for_day(None,d)[symbol]
            raw=U._native_cache_day(X,code,d)
            cfg=U.S._json(U.P.BASE/"calibration"/"latest.json")
            notes=[]
            t=U.normal_qmt_day(raw,code,d,ref,cfg,allow_zero_turnover_quote_only=True,day_advisory=notes)
            rows=t.to_pylist()
            if (t.num_rows!=241 or len(notes)!=1 or
                    notes[0]["classification"]!="ZERO_TURNOVER_OPEN_WITH_OFFICIAL_TERMINAL_CLOSE"):
                raise RuntimeError("EXPECTED_EXACT_STOCKDAY_NOT_REPRODUCED")
            print("QMT_OPEN_CLOSE_EXACT_REPLAY="+json.dumps(dict(symbol=symbol,day=str(d),rows=len(rows),
                  raw_open=rows[0]["open"],first_traded_open=next(r["open"] for r in rows if r["volume"]>0),
                  terminal_close=rows[-1]["close"],volume=sum(r["volume"] for r in rows),
                  amount=sum(r["amount"] for r in rows),advisory=notes[0],
                  tests=result.testsRun,market_files_written=False,qmt_download_calls=0),sort_keys=True),flush=True)
            if a.deploy:
                # Caller holds the Windows scheduled-task mutex. Repeat the
                # time protection without depending on Windows zoneinfo data.
                now=datetime.now(U.L.UTC8)
                if (19,25)<=(now.hour,now.minute)<(21,30):
                    raise RuntimeError("DAILY_UPDATE_PRIORITY_STOP")
                backup=local/"work"/"backtest_targeted_repair"/("update-market-open-close-backup-"+now.strftime("%Y%m%d%H%M%S%f")+".py")
                with backup.open("xb") as f:f.write(source.read_bytes())
                if sha(backup)!=old_sha:raise RuntimeError("BACKUP_SHA_MISMATCH")
                fd,tmpname=tempfile.mkstemp(prefix="update_market.",suffix=".tmp",dir=local)
                try:
                    with os.fdopen(fd,"wb") as f:f.write(prepared.read_bytes());f.flush();os.fsync(f.fileno())
                    if sha(source)!=old_sha:raise RuntimeError("LOCAL_SOURCE_CHANGED")
                    os.replace(tmpname,source)
                    if sha(source)!=sha(prepared):
                        os.replace(backup,source)
                        raise RuntimeError("DEPLOY_SHA_MISMATCH_ROLLBACK")
                    print("QMT_OPEN_CLOSE_GATE_DEPLOYED="+json.dumps({"sha256":sha(source),"backup":str(backup),"market_files_written":False}),flush=True)
                finally:
                    if os.path.exists(tmpname):os.unlink(tmpname)
    return 0

if __name__=="__main__":sys.exit(main())
