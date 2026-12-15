# Independent, bounded current-session state stage. No additional task.
param([string]$Root="D:\stock")
$ErrorActionPreference='Stop'
$module=Split-Path -Parent $PSCommandPath
$repo=Split-Path -Parent $module
$python=Join-Path $repo '.venv\Scripts\python.exe'
$script=Join-Path $module 'qmt_daily_trade_state_snapshot.py'
$work=Join-Path $module 'work\backtest_targeted_repair'
foreach($file in @($python,$script)){if(-not(Test-Path -LiteralPath $file -PathType Leaf)){throw ('Missing daily state component: '+$file)}}
if(-not(Test-Path -LiteralPath $work -PathType Container)){throw 'Missing canonical daily state workspace'}
$old=$ErrorActionPreference
try{
    $ErrorActionPreference='Continue'
    $child=@'
import subprocess,sys,time,json
start=time.monotonic()
print("QMT_DAILY_STATE_WATCHDOG_START="+json.dumps({"timeout_seconds":180}),flush=True)
try:
    result=subprocess.run([sys.executable,*sys.argv[1:]],timeout=180)
except subprocess.TimeoutExpired:
    print("QMT_DAILY_STATE_WATCHDOG_TIMEOUT="+json.dumps({"timeout_seconds":180,"elapsed_seconds":round(time.monotonic()-start,3),"stage_success":False}),flush=True)
    sys.exit(124)
print("QMT_DAILY_STATE_WATCHDOG_END="+json.dumps({"exit_code":result.returncode,"elapsed_seconds":round(time.monotonic()-start,3)}),flush=True)
sys.exit(result.returncode)
'@
    & $python -u -B -c $child -u -B $script --root $Root --work $work --apply
    $code=$LASTEXITCODE
}finally{$ErrorActionPreference=$old}
if($code -ne 0){throw ('QMT daily state exit '+$code)}
