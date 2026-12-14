# Run from a pinned detached worktree. Only canonical production files change
# after exact local merge, tests, real snapshot and backup.
param([Parameter(Mandatory=$true)][string]$Repo,[string]$Root="D:\stock")
$ErrorActionPreference="Stop"
$pilotModule=Split-Path -Parent $PSCommandPath
$pilot=Split-Path -Parent $pilotModule
$module=Join-Path $Repo "ParquetLiveSync"
$py=Join-Path $Repo ".venv\Scripts\python.exe"
$work=Join-Path $module "work\backtest_targeted_repair"
$stage=Join-Path $pilot ("prepared-production-"+[guid]::NewGuid().ToString("N"))
$task="AStockDataTools-ParquetLiveSync"
$files=@("scheduled-afternoon-update.ps1","market_daily_verification.py","qmt_daily_trade_state_snapshot.py","run-qmt-daily-state.ps1")
$verify=Join-Path $pilotModule "verify_daily_state_local_merge.py"
$tests=Join-Path $pilotModule "tests"
function CheckWindow {
    $t=[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTimeOffset]::UtcNow,"China Standard Time").TimeOfDay
    if($t -ge [TimeSpan]::Parse("19:25:00") -and $t -lt [TimeSpan]::Parse("21:30:00")){throw "DAILY_UPDATE_PRIORITY_STOP"}
}
function LocalHashes {
    $h=@{}
    foreach($f in $files){
        $p=Join-Path $module $f
        $h[$f]=if(Test-Path -LiteralPath $p){(Get-FileHash -LiteralPath $p).Hash}else{"ABSENT"}
    }
    return $h
}
CheckWindow
$mutex=[System.Threading.Mutex]::new($false,'Local\AStockDataTools2005AllStages')
$held=$false
try {
    try {$held=$mutex.WaitOne(0)} catch [System.Threading.AbandonedMutexException] {$held=$true}
    if(-not $held){throw "Updater is running"}
    if((Get-ScheduledTask -TaskName $task).State -ne "Ready"){throw "Task is not Ready"}
    $original=LocalHashes
    & $py -B (Join-Path $pilotModule "prepare_daily_state_local_merge.py") --repo $Repo --pilot $pilot --out $stage --base 638d62bc64f0d53f7d8d9d594b50791c8b168610
    if($LASTEXITCODE -ne 0){throw "Local merge preparation failed"}
    foreach($f in @("scheduled-afternoon-update.ps1","run-qmt-daily-state.ps1")){
        $tokens=$null;$errors=$null
        [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $stage $f),[ref]$tokens,[ref]$errors)|Out-Null
        if($errors.Count){throw "PowerShell syntax failed: $f"}
    }
    & $py -B $verify --stage $stage --module $module --tests $tests --check-old
    if($LASTEXITCODE -ne 0){throw "Merged regression or old report comparison failed"}
    CheckWindow
    $oldPath=$env:PYTHONPATH
    try {
        $env:PYTHONPATH="$stage;$module"
        & $py -u -B -c 'import subprocess,sys; sys.exit(subprocess.run([sys.executable,*sys.argv[1:]],timeout=180).returncode)' -u -B (Join-Path $stage "qmt_daily_trade_state_snapshot.py") --root $Root --work $work --apply | Tee-Object -Variable stateOutput
        if($LASTEXITCODE -ne 0){throw "Full QMT state snapshot failed"}
    }finally{$env:PYTHONPATH=$oldPath}
    $line=$stateOutput|Where-Object {$_ -match '^QMT_DAILY_STATE='}|Select-Object -Last 1
    if(-not $line){throw "Missing snapshot receipt"}
    $r=$line.Substring("QMT_DAILY_STATE=".Length)|ConvertFrom-Json
    if($r.status -ne "OBSERVATIONS_PUBLISHED" -or $r.rows -lt 4000 -or $r.same_date_ordered_pairs -lt ($r.rows*0.9)){throw "FULL_STATE_COVERAGE_REVIEW_REQUIRED_NO_DEPLOY"}
    CheckWindow
    $current=LocalHashes
    foreach($f in $files){if($current[$f] -ne $original[$f]){throw "LOCAL_COMPONENT_CHANGED_DURING_PREPARATION: $f"}}
    $backup=Join-Path $work ("daily-state-merge-backup-"+(Get-Date -Format "yyyyMMddHHmmss")+"-"+[guid]::NewGuid().ToString("N").Substring(0,8))
    New-Item -ItemType Directory -Path $backup|Out-Null
    foreach($f in $files){if($original[$f] -ne "ABSENT"){Copy-Item -LiteralPath (Join-Path $module $f) -Destination (Join-Path $backup $f)}}
    try {
        foreach($f in $files){
            $src=Join-Path $stage $f;$dst=Join-Path $module $f
            Copy-Item -LiteralPath $src -Destination $dst -Force
            if((Get-FileHash -LiteralPath $src).Hash -ne (Get-FileHash -LiteralPath $dst).Hash){throw "Deployment hash mismatch: $f"}
        }
        & $py -B $verify --stage $module --module $module --tests $tests
        if($LASTEXITCODE -ne 0){throw "Production regression failed"}
        Write-Host "QMT_DAILY_STATE_DEPLOYED=TRUE"
        Write-Host "BACKUP=$backup"
    }catch{
        foreach($f in $files){
            $b=Join-Path $backup $f;$dst=Join-Path $module $f
            if($original[$f] -ne "ABSENT"){Copy-Item -LiteralPath $b -Destination $dst -Force}
            elseif(Test-Path -LiteralPath $dst){Remove-Item -LiteralPath $dst -Force}
        }
        Write-Host "QMT_DAILY_STATE_DEPLOY_ROLLBACK=TRUE"
        throw
    }
}finally{if($held){$mutex.ReleaseMutex()};$mutex.Dispose()}
Get-ScheduledTask -TaskName $task|Select-Object TaskName,State
Get-ScheduledTaskInfo -TaskName $task|Format-List LastRunTime,LastTaskResult,NextRunTime
