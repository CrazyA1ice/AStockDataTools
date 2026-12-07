# One Windows task, one daily 20:05 China-time trigger. No other time modes.
param([ValidateSet('Install','Status','Remove')][string]$Action='Status')
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$task='AStockDataTools-ParquetLiveSync'
$module=Split-Path -Parent $PSCommandPath
$repo=Split-Path -Parent $module
$scheduled=Join-Path $module 'scheduled-afternoon-update.ps1'
if($Action -eq 'Status'){
    $entry=Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    if($null -eq $entry){
        Write-Host 'MARKET_SCHEDULE_NOT_INSTALLED'
    }else{
        $entry | Select-Object TaskName,State,TaskPath | Format-List
        $entry.Actions | Select-Object Execute,Arguments,WorkingDirectory | Format-List
        $entry.Triggers | Select-Object StartBoundary,Enabled | Format-List
        $entry.Settings | Select-Object ExecutionTimeLimit,MultipleInstances | Format-List
        # CIM ExecutionTimeLimit is commonly an ISO-8601 duration string,
        # not a .NET TimeSpan. Inspect task XML instead of comparing types.
        $taskXml=[xml](Export-ScheduledTask -TaskName $task)
        $xmlNode=$taskXml.SelectSingleNode("/*[local-name()='Task']/*[local-name()='Settings']/*[local-name()='ExecutionTimeLimit']")
        $xmlLimit=if($null -ne $xmlNode){[string]$xmlNode.InnerText}else{'MISSING'}
        Write-Host ('MARKET_TASK_XML_EXECUTION_TIME_LIMIT='+$xmlLimit)
        Write-Host ('MARKET_TASK_XML_RUNTIME_UNLIMITED='+($xmlLimit -eq 'PT0S'))
        Get-ScheduledTaskInfo -TaskName $task |
            Select-Object LastRunTime,LastTaskResult,NextRunTime | Format-List
    }
    foreach($name in @('last-afternoon-unified.json','last-precutoff-market-only.json','last-scheduled-run.json')){
        $recent=Join-Path (Join-Path $module 'work') $name
        if(Test-Path -LiteralPath $recent -PathType Leaf){
            Write-Host ('MARKET_LAST_STATUS='+$name)
            Get-Content -LiteralPath $recent -Raw -Encoding UTF8
        }
    }
    exit 0
}
if($Action -eq 'Remove'){
    $entry=Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    if($null -ne $entry){
        Unregister-ScheduledTask -TaskName $task -Confirm:$false
        Write-Host 'MARKET_SCHEDULE_REMOVED_OUR_SINGLE_TASK_ONLY'
    }else{Write-Host 'MARKET_SCHEDULE_ALREADY_NOT_INSTALLED'}
    exit 0
}
if(Test-Path -LiteralPath (Join-Path $module 'work\qmt_extra\schedule-enabled.json') -PathType Leaf){
    throw 'Legacy extras schedule opt-in exists; refuse overlapping supplementary update'
}
$oldFinance=Get-ScheduledTask -TaskName 'AStockDataTools-QMT-Financial-Daily' -ErrorAction SilentlyContinue
if($null -ne $oldFinance){throw 'Independent finance scheduled task exists; resolve overlap before install'}
$python=Join-Path $repo '.venv\Scripts\python.exe'
if(-not(Test-Path -LiteralPath $python -PathType Leaf)){throw 'Missing project Python'}
if(-not(Test-Path -LiteralPath 'D:\stock\AllCycleAStockData\1min' -PathType Container)){
    throw 'Missing original physical market dataset'
}
foreach($relative in @('scheduled-afternoon-update.ps1','run-market-catchup.ps1','notify-market-update.ps1','market_daily_verification.py','update-market.ps1')){
    if(-not(Test-Path -LiteralPath (Join-Path $module $relative) -PathType Leaf)){
        throw 'Required unified market script missing: '+$relative
    }
}
# Fail closed: older installations physically wrote 240 1min rows per stock-day,
# whereas the purchased 2026-09 anchor has 241 (independent 09:30).
# Re-registering this task on a legacy month would silently resume the wrong
# physical minute policy. A disabled task stays disabled until BOTH months
# have been explicitly migrated and their ledger version markers are pinned.
$minuteRoot=Join-Path 'D:\stock\AllCycleAStockData' '1min'
$ledgerPath=Join-Path $module 'work\market_update\commits.json'
$paid241='purchased_241_opening_plus_240_end_v2'
$knownMonths=@('2026-10','2026-11')
foreach($month in $knownMonths){
    $physical=Join-Path $minuteRoot ($month+'.parquet')
    if(-not(Test-Path -LiteralPath $physical -PathType Leaf)){continue}
    if(-not(Test-Path -LiteralPath $ledgerPath -PathType Leaf)){
        throw ('MARKET_SCHEDULE_PAID_241_LEDGER_MISSING_MONTH_'+$month)
    }
    $state=Get-Content -LiteralPath $ledgerPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if($state.format -ne 'one_command_market_parquet_incremental_v1' -or
       $null -eq $state.periods -or $null -eq $state.periods.'1min'){
        throw 'MARKET_SCHEDULE_PAID_241_LEDGER_FORMAT_INVALID'
    }
    $entry=$state.periods.'1min'.PSObject.Properties[$month]
    if($null -eq $entry){
        throw ('MARKET_SCHEDULE_PAID_241_MIGRATION_REQUIRED_MONTH_'+$month)
    }
    if($entry.Value.minute_grid_contract -cne $paid241){
        # The only exception is the actual sealed October migration. This
        # does not relax the strict new-day writer or admit a new 240 day.
        if($month -cne '2026-10' -or
           $entry.Value.minute_grid_contract -cne 'purchased_241_oct2026_five_legacy_240_exceptions_v1'){
            throw ('MARKET_SCHEDULE_PAID_241_MIGRATION_REQUIRED_MONTH_'+$month)
        }
        $e=$entry.Value
        foreach($property in @('legacy_240_exceptions','native_241_stockdays','rows','previous_sha256','sources')){
            if($null -eq $e.PSObject.Properties[$property]){throw 'MARKET_SCHEDULE_OCT_EXCEPTION_LEDGER_MISSING_FIELD'}
        }
        $expected=@('2026-10-08|BJ920088','2026-10-08|SZ301139','2026-10-09|SZ301139','2026-10-12|SZ301139','2026-10-13|SZ301139')
        $actual=@(foreach($key in $e.legacy_240_exceptions){if(@($key).Count -ne 2){throw 'MARKET_SCHEDULE_OCT_EXCEPTION_KEY_INVALID'};([string]$key[0]+'|'+[string]$key[1])})
        if(($actual -join ';') -cne ($expected -join ';') -or
           $e.native_241_stockdays -ne 89975 -or $e.rows -ne 21685175 -or
           $e.previous_sha256 -cne 'ca56f61861136577c18de7ad8ad2caa0c32d8f2bf171c08fe7d049bd980e3b48' -or
           @($e.sources) -cnotcontains 'PAID241_REPAIR:f774b5f9c20086a949cf4271c5417229dc02a03ca3eaab91a147c0023bd98837'){
            throw 'MARKET_SCHEDULE_OCT_EXCEPTION_LEDGER_INVALID'
        }
    }
}
Write-Host 'MARKET_SCHEDULE_PAID_241_LEGACY_MONTH_GUARD_PASS'
# Convert once to PC-local clock time. There is exactly ONE trigger.
$shanghai=[TimeZoneInfo]::FindSystemTimeZoneById('China Standard Time')
$todayChina=([TimeZoneInfo]::ConvertTimeFromUtc([datetime]::UtcNow,$shanghai)).Date
$utc=[TimeZoneInfo]::ConvertTimeToUtc($todayChina.AddHours(20).AddMinutes(5),$shanghai)
$at=[TimeZoneInfo]::ConvertTimeFromUtc($utc,[TimeZoneInfo]::Local).ToString('HH:mm')
$engine=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments=('-NoProfile -WindowStyle Normal -ExecutionPolicy Bypass -File "{0}" -Apply' -f $scheduled)
$taskExecAction=New-ScheduledTaskAction -Execute $engine -Argument $arguments -WorkingDirectory $repo
$trigger=New-ScheduledTaskTrigger -Daily -At $at
# Zero means no Task Scheduler runtime cap; IgnoreNew prevents overlap.
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
$identity=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$description='One daily 20:05 China-time market-finance-sectors-adjustments update, with durable local logs and JSON receipts; desktop notifications disabled'
Register-ScheduledTask -TaskName $task -Action $taskExecAction -Trigger $trigger -Settings $settings -Principal $principal -Description $description -Force | Out-Null
Write-Host ('MARKET_2005_INSTALLED task='+$task+' china_start=20:05 pc_local_start='+$at+' triggers=1 runtime_limit=NONE user='+$identity)
Write-Host 'MARKET_SCHEDULE_MODE=ONE_DAILY_2005_ALL_FOUR_SECTIONS; TASK_NOTIFICATIONS=DISABLED; REPORTS=LOCAL_LOG_JSON; CONSOLE=VISIBLE_WHEN_LOGGED_IN'
Write-Host 'MARKET_QMT_REQUIREMENT=Logged-in Windows user and connected QMT; machine awake for execution'
