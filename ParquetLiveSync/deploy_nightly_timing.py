#!/usr/bin/env python3
"""Prepare/deploy the already tested nightly timing-only changes.

Three-way merge against the exact pre-instrumentation revision, preserving
canonical local edits. Default is read-only preflight (temporary staging
only). Apply requires disabled scheduled writers, canonical OS writer lock,
unchanged preimages and syntax-valid proposed files. No QMT calls or data
writes. Do not use during a running nightly task.
"""
from __future__ import annotations
import argparse,ast,hashlib,json,subprocess,sys,tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from contextlib import ExitStack
from recheck_exact_open_conflicts import daily_priority_window
import apply_capital_extension_transaction as A
from apply_financial_targeted_revisions import acquire_writer

BASE="5484a99e22e6f11a28afde5e39dee77e942a6a84"
FILES=("scheduled-afternoon-update.ps1","qmt_daily_trade_state_snapshot.py",
       "run-qmt-daily-state.ps1","qmt_daily_state_watchdog.py")
NEW=FILES[-1]
CACHE_BASE="55f7135150560e318a343dd2f5ac4bf1abbeb9ba"
CACHE_FILES=("update_market.py",)

def component_scope(component):
    if component=="timing":return BASE,FILES,"NIGHTLY_TIMING","nightly-timing-deploy"
    if component=="cache-batch":return CACHE_BASE,CACHE_FILES,"DAILY_CACHE_BATCH","daily-cache-batch-deploy"
    raise ValueError("UNSUPPORTED_DEPLOYMENT_COMPONENT")

def require(ok,message):
    if not ok:raise ValueError(message)

def norm(body):
    return body.decode("utf-8-sig").replace("\r\n","\n").encode("utf-8")

def sha(body):return hashlib.sha256(body).hexdigest()

def tracked(repo,ref,name):
    return subprocess.check_output(["git","-C",str(repo),"show",ref+":ParquetLiveSync/"+name])

def merge(name,old,base,incoming,folder):
    if old is None:
        require(base is None and name==NEW,"NIGHTLY_TIMING_MISSING_CANONICAL:"+name)
        return incoming
    if base is None:
        require(norm(old)==norm(incoming),"NIGHTLY_TIMING_NEW_FILE_CONFLICT:"+name)
        return old
    if norm(old)==norm(incoming):return old
    if norm(old)==norm(base):return incoming
    require(norm(base)!=norm(incoming),"NIGHTLY_TIMING_EMPTY_PATCH:"+name)
    paths=[folder/(name+suffix) for suffix in (".local",".base",".incoming")]
    for path,body in zip(paths,(old,base,incoming)):path.write_bytes(norm(body))
    p=subprocess.run(["git","merge-file","-p",*[str(path) for path in paths]],capture_output=True)
    require(p.returncode==0,"NIGHTLY_TIMING_LOCAL_MERGE_CONFLICT:"+name)
    body=p.stdout
    if name.endswith(".ps1"):
        body=b"\xef\xbb\xbf"+body
    return body

def safe(path):
    require(not any(p.is_symlink() for p in (path,*path.parents)),"NIGHTLY_TIMING_LINK")

def prepare(module,checkout,folder,*,base_ref=BASE,files=FILES):
    head=subprocess.check_output(["git","-C",str(checkout.parent),"rev-parse","HEAD"]).decode().strip()
    old={};new={}
    for name in files:
        dst=module/name;src=checkout/name;safe(dst);safe(src)
        incoming=src.read_bytes()
        require(norm(incoming)==norm(tracked(checkout.parent,head,name)),
            "NIGHTLY_TIMING_CHECKOUT_DRIFT:"+name)
        old[name]=dst.read_bytes() if dst.exists() else None
        base=None if name==NEW else tracked(checkout.parent,base_ref,name)
        new[name]=merge(name,old[name],base,incoming,folder)
        stage=folder/name;stage.write_bytes(new[name])
        if name.endswith(".py"):ast.parse(new[name])
        else:
            # Parse in Windows PowerShell without executing the script.
            escaped=str(stage).replace("'","''")
            script="$t=$null;$e=$null;[System.Management.Automation.Language.Parser]::ParseFile('"+escaped+"',[ref]$t,[ref]$e)|Out-Null;if($e.Count){$e|Out-String|Write-Host;exit 2}"
            require(subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",script]).returncode==0,
                "NIGHTLY_TIMING_POWERSHELL_PARSE:"+name)
    return old,new

def window(now=None):
    zone=timezone(timedelta(hours=8));now=datetime.now(zone) if now is None else now.astimezone(zone)
    return not daily_priority_window(now) and not daily_priority_window(now+timedelta(minutes=5))

def run(module,apply,component="timing"):
    base_ref,files,label,backup_dir=component_scope(component)
    module=module.resolve();checkout=Path(__file__).resolve().parent
    require(module!=checkout and (module.parent/".git").is_dir(),"NIGHTLY_TIMING_CANONICAL")
    if not window():print(label+"_DEFERRED=PRIORITY_WINDOW",flush=True);return 75
    sys.path.insert(0,str(module))
    import live_sync as LIVE
    require(Path(LIVE.__file__).resolve()==module/"live_sync.py"
        and LIVE.WORK.resolve()==module/"work","NIGHTLY_TIMING_LIVE_SCOPE")
    with ExitStack() as stack:
        if not acquire_writer(stack,LIVE.exclusive_writer):
            print(label+"_DEFERRED=CANONICAL_WRITER_BUSY",flush=True);return 75
        if not window():print(label+"_DEFERRED=PRIORITY_WINDOW",flush=True);return 75
        with tempfile.TemporaryDirectory() as tmp:
            old,new=prepare(module,checkout,Path(tmp),base_ref=base_ref,files=files)
        changed=[name for name in files if old[name]!=new[name]]
        result=dict(status="PASS",changed=changed,
            old_sha256={n:sha(b) if b is not None else None for n,b in old.items()},
            new_sha256={n:sha(b) for n,b in new.items()},qmt_calls=0,formal_data_written=False)
        if not apply:
            print(label+"_PREFLIGHT="+json.dumps(result,sort_keys=True),flush=True);return 0
        A.check_tasks(module)
        require(window(),"NIGHTLY_TIMING_PRIORITY")
        for name in files:
            path=module/name;safe(path)
            require((path.read_bytes() if path.exists() else None)==old[name],"NIGHTLY_TIMING_PREIMAGE_DRIFT")
        if not changed:
            print(label+"_DEPLOY="+json.dumps(dict(result,status="ALREADY_CURRENT"),sort_keys=True),flush=True);return 0
        stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup=module/"work"/backup_dir/stamp;safe(backup);backup.mkdir(parents=True,exist_ok=False)
        for name in changed:
            if old[name] is not None:A.atomic_new(backup/name,old[name])
        A.atomic_new(backup/"intent.json",json.dumps(result,sort_keys=True).encode("utf-8"))
        done=[]
        try:
            # Install dependency first, scheduler entry last.
            for name in reversed(changed):
                path=module/name
                if old[name] is None:A.atomic_new(path,new[name])
                else:A.replace_exact(path,old[name],new[name])
                done.append(name)
                require(path.read_bytes()==new[name],"NIGHTLY_TIMING_READBACK")
        except BaseException:
            for name in reversed(done):
                path=module/name
                require(path.read_bytes()==new[name],"NIGHTLY_TIMING_ROLLBACK_DRIFT")
                if old[name] is None:path.unlink()
                else:A.replace_exact(path,new[name],old[name])
            A.atomic_new(backup/"rolled-back.json",b"{}")
            raise
        result.update(status="DEPLOYED",backup=str(backup))
        A.atomic_new(backup/"receipt.json",json.dumps(result,sort_keys=True).encode("utf-8"))
        print(label+"_DEPLOY="+json.dumps(result,sort_keys=True),flush=True)
        return 0

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--module",type=Path,required=True);p.add_argument("--apply",action="store_true")
    p.add_argument("--component",choices=("timing","cache-batch"),default="timing")
    a=p.parse_args();return run(a.module,a.apply,a.component)
if __name__=="__main__":sys.exit(main())
