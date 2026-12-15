# Independent, bounded current-session state stage. No additional task.
param([string]$Root="D:\stock")
$ErrorActionPreference='Stop'
$module=Split-Path -Parent $PSCommandPath
$repo=Split-Path -Parent $module
$python=Join-Path $repo '.venv\Scripts\python.exe'
$script=Join-Path $module 'qmt_daily_trade_state_snapshot.py'
$watchdog=Join-Path $module 'qmt_daily_state_watchdog.py'
$work=Join-Path $module 'work\backtest_targeted_repair'
foreach($file in @($python,$script,$watchdog)){if(-not(Test-Path -LiteralPath $file -PathType Leaf)){throw ('Missing daily state component: '+$file)}}
if(-not(Test-Path -LiteralPath $work -PathType Container)){throw 'Missing canonical daily state workspace'}
$old=$ErrorActionPreference
try{
    $ErrorActionPreference='Continue'
    & $python -u -B $watchdog --root $Root --work $work
    $code=$LASTEXITCODE
}finally{$ErrorActionPreference=$old}
if($code -ne 0){throw ('QMT daily state exit '+$code)}
