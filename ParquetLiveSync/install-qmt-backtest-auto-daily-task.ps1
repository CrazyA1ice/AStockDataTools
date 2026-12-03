# Explicit opt-in Windows Task Scheduler setup for private QMT day incrementals.
# Default PREVIEW is read-only and never creates, updates or runs a task.
# Install is allowed only with BOTH -Mode install and -ApproveInstall.
# Task requires same Windows user to be logged in and QMT logged in.
param(
  [ValidateSet('preview','install')][string]$Mode='preview',
  [switch]$ApproveInstall,
  [string]$RepositoryRoot='D:\ChatGPT\AStockDataTools',
  [string]$MarketRoot='D:\stock',
  [string]$ChinaTime='17:30',
  [string]$TaskName='AStockDataTools-QMT-Private-Daily',
  [ValidateRange(1,262)][int]$MaxBatches=262
)
$ErrorActionPreference='Stop'
$dir=Split-Path -Parent $MyInvocation.MyCommand.Path
$tree=Split-Path -Parent $dir
$daily=Join-Path $dir 'run-qmt-backtest-auto-daily.ps1'
if(-not(Test-Path -LiteralPath $daily -PathType Leaf)){throw 'QMT_DAILY_SCRIPT_MISSING'}
if(@(git -C $tree status --porcelain).Count -ne 0){throw 'QMT_SCHEDULE_WORKTREE_DIRTY'}
$sha=(git -C $tree rev-parse HEAD).Trim()
if($LASTEXITCODE -ne 0 -or $sha -cnotmatch '^[0-9a-f]{40}$'){throw 'QMT_SCHEDULE_PINNED_COMMIT_MISSING'}
if($TaskName -cnotmatch '^[A-Za-z0-9_-]{6,80}$'){throw 'QMT_SCHEDULE_BAD_TASK_NAME'}
if($ChinaTime -cnotmatch '^(?:1[7-9]|2[0-3]):[0-5][0-9]$'){throw 'QMT_SCHEDULE_MUST_BE_AFTER_SHANGHAI_1700'}
$chinaTZ=[System.TimeZoneInfo]::FindSystemTimeZoneById('China Standard Time')
$localTZ=[System.TimeZoneInfo]::Local
$nowChina=[System.TimeZoneInfo]::ConvertTime([DateTimeOffset]::Now,$chinaTZ)
$targetText=$nowChina.ToString('yyyy-MM-dd')+' '+$ChinaTime
$targetDate=[datetime]::ParseExact($targetText,'yyyy-MM-dd HH:mm',
                  [System.Globalization.CultureInfo]::InvariantCulture)
$beijing=[datetime]::SpecifyKind($targetDate,[DateTimeKind]::Unspecified)
$localTime=[System.TimeZoneInfo]::ConvertTime($beijing,$chinaTZ,$localTZ)
if($localTZ.SupportsDaylightSavingTime){throw 'QMT_SCHEDULE_LOCAL_TIMEZONE_WITH_DST_NOT_SAFE_FOR_CHINA_DAILY_CLOCK'}
$user=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$ps=Join-Path $PSHOME 'powershell.exe'
$arguments='-NoProfile -ExecutionPolicy Bypass -File "'+$daily+'" -Mode run -RepositoryRoot "'+$RepositoryRoot+'" -MarketRoot "'+$MarketRoot+'" -MaxBatches '+$MaxBatches+' -ExpectedCommit "'+$sha+'"'
$existing=Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Write-Host ('QMT_SCHEDULE_PREVIEW NAME='+$TaskName+' CHINA_TIME='+$ChinaTime+' LOCAL_TIME='+$localTime.ToString('HH:mm')+' LOCAL_TZ='+$localTZ.Id+' WINDOWS_USER='+$user+' PINNED_SHA='+$sha)
Write-Host ('QMT_SCHEDULE_ACTION_EXE='+$ps)
Write-Host ('QMT_SCHEDULE_ACTION_ARGS='+$arguments)
Write-Host 'QMT_SCHEDULE_REQUIREMENT=WINDOWS_USER_LOGGED_ON_AND_QMT_TERMINAL_CONNECTED'
Write-Host 'QMT_SCHEDULE_POLICY=INTERACTIVE_ONLY_IGNORE_OVERLAPPING_RUNS_FAIL_STOP_NO_AUTO_REDOWNLOAD'
if($existing){
  Write-Host ('QMT_SCHEDULE_EXISTING_TASK='+$existing.TaskName)
  throw 'QMT_SCHEDULE_ALREADY_EXISTS_NO_OVERWRITE'
}
if($Mode -eq 'preview'){
  if($ApproveInstall){throw 'QMT_SCHEDULE_INSTALL_APPROVAL_WITHOUT_INSTALL_MODE'}
  Write-Host 'QMT_SCHEDULE_PREVIEW_ONLY_NO_TASK_CREATED'
  return
}
if(-not $ApproveInstall){throw 'QMT_SCHEDULE_INSTALL_REQUIRES_EXPLICIT_APPROVAL'}
$action=New-ScheduledTaskAction -Execute $ps -Argument $arguments -WorkingDirectory $tree
$trigger=New-ScheduledTaskTrigger -Daily -At $localTime
$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 12)
Register-ScheduledTask -TaskName $TaskName -Description 'QMT first-party/private 241-minute + 1day SHA-guarded stockday catch-up; login user and QMT terminal required' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -ErrorAction Stop | Out-Null
$installed=Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
if($installed.Actions[0].Arguments -cne $arguments){throw 'QMT_SCHEDULE_INSTALLED_ARGUMENT_DRIFT_REVIEW'}
Write-Host ('QMT_SCHEDULE_INSTALLED_PASS NAME='+$TaskName+' USER='+$user+' EXPECTED_COMMIT='+$sha+' CHINA_TIME='+$ChinaTime+' NO_JOB_EXECUTED_YET')
