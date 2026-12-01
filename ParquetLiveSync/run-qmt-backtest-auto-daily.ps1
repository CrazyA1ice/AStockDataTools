# Safe daily QMT stock-day private 1m/1d increment. No manual dates.
# 'plan' is readonly: 156 offline tests and a one-time historical SHA audit.
# 'run' uses SHA-validated immutable plans and checks pending daily stockdays
# without rehashing the entire old 33-day first-pass every single evening.
# 'run' is explicit QMT cache mutation approval, guarded by immutable receipts.
# First new window is selected automatically only after 16:30 Asia/Shanghai.
param(
  [ValidateSet('plan','run')][string]$Mode = 'plan',
  [string]$RepositoryRoot = 'D:\ChatGPT\AStockDataTools',
  [string]$MarketRoot = 'D:\stock',
  [ValidateRange(1,262)][int]$MaxBatches = 262,
  [string]$ExpectedCommit = ''
)
$ErrorActionPreference='Stop'
$src=Split-Path -Parent $MyInvocation.MyCommand.Path
$tree=Split-Path -Parent $src
$py=Join-Path $RepositoryRoot '.venv\Scripts\python.exe'
$work=Join-Path $RepositoryRoot 'ParquetLiveSync\work\qmt_backtest_bulk'
$baseline=Join-Path $src 'qmt_backtest_catchup.py'
$daily=Join-Path $src 'qmt_backtest_auto_daily.py'
if(-not(Test-Path -LiteralPath $py -PathType Leaf)){throw 'QMT_DAILY_PYTHON_MISSING'}
if(@(git -C $tree status --porcelain).Count -ne 0){throw 'QMT_DAILY_WORKTREE_DIRTY'}
if($ExpectedCommit){
  if($ExpectedCommit -cnotmatch '^[0-9a-f]{40}
if($Mode -eq 'plan'){
  # Expensive full-history verification and 156 regression cases run only
  # during explicit read-only preflight, never on the daily scheduled run.
  foreach($test in @('test_qmt_backtest_bulk_private.py','test_qmt_backtest_calibrated_overlay.py','test_qmt_backtest_catchup.py','test_qmt_backtest_stockday_coverage.py','test_qmt_backtest_incremental.py','test_qmt_backtest_auto_daily.py')){
    & $py -u -B (Join-Path (Join-Path $src 'tests') $test)
    if($LASTEXITCODE -ne 0){throw ('QMT_DAILY_OFFLINE_TEST_FAILED_NO_DOWNLOAD='+$test)}
  }
  Write-Host 'QMT_BACKTEST_156_SYNTHETIC_TESTS_PASS'
  $proven=@(
    @{Start='2026-10-14';End='2026-11-27';Sha='5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59'},
    @{Start='2026-11-28';End='2026-11-30';Sha='e32173a6460abd2133286a5b22ca63046c7930573cc3d64d8beef5343eed0bea'}
  )
  foreach($window in $proven){
    $cmd=@('--root',$MarketRoot,'--work',$work,'--start',$window.Start,'--end',$window.End,
           '--action','status','--use-pinned-plan','--expected-plan-sha256',$window.Sha)
    $read=@(& $py -B $baseline @cmd)
    if($LASTEXITCODE -ne 0){$read;throw ('QMT_DAILY_EXISTING_SHA_AUDIT_FAILED_NO_DOWNLOAD='+$window.Start)}
    $matches=@($read | Where-Object{$_ -like 'QMT_BACKTEST_CATCHUP_COMPLETE=*'})
    if($matches.Count -ne 1){throw 'QMT_DAILY_COMPLETED_CHECKPOINT_NOT_FOUND'}
    $doc=$matches[0].Substring('QMT_BACKTEST_CATCHUP_COMPLETE='.Length) | ConvertFrom-Json
    if($doc.status -ne 'CATCHUP_VERIFIED_PRIVATE_PROGRESS_READONLY' -or
       $doc.plan_sha256 -ne $window.Sha -or
       $doc.completed_batches_verified -ne 262 -or
       $doc.verified_stock_shards -ne 5225 -or
       $doc.market_files_written -ne $false -or
       $doc.qmt_history_download_called -ne $false){throw ('QMT_DAILY_ORIGINAL_CHECKPOINT_NOT_VERIFIED='+$window.Start)}
    Write-Host ('QMT_DAILY_SHA_AUDIT_PASS WINDOW='+$window.Start+'..'+$window.End+' VERIFIED_BATCHES='+$doc.completed_batches_verified+' CALIBRATED_STOCKS='+$doc.calibrated_stock_shards+' ISOLATED_STOCKS='+$doc.isolated_stock_shards+' NATIVE_1MIN_STOCKDAYS='+$doc.verified_native_1m_stockdays+' CALIBRATED_1MIN_STOCKDAYS='+$doc.verified_calibrated_1min_stockdays+' QMT_1DAY_STOCKDAYS='+$doc.verified_independent_qmt_1d_stockdays+' QMT_DAY_GAPS='+$doc.qmt_1d_gap_stockdays_in_completed_batches)
  }
  }
$args=@('--work',$work,'--root',$MarketRoot,'--action',$Mode,'--max-batches',"$MaxBatches")
if($Mode -eq 'run'){$args+=@('--download','--allow-qmt-cache-mutation')}
Write-Host ('QMT_AUTO_DAILY_ACTION='+$Mode+' MAX_BATCHES='+$MaxBatches)
$script:report=$null
& $py -u -B $daily @args | ForEach-Object {
  $line=[string]$_
  if($line -like 'QMT_BACKTEST_CATCHUP_BATCH_START=*' -or
     $line -like 'QMT_BACKTEST_CATCHUP_BATCH_COMPLETE=*' -or
     $line -like 'QMT_BACKTEST_CATCHUP_STOP_REVIEW_REQUIRED=*' -or
     $line -like 'QMT_AUTO_DAILY_REVIEW_REQUIRED=*'){Write-Host $line}
  if($line -like 'QMT_AUTO_DAILY=*'){
    $script:report=$line
    Write-Host $line
  }
}
$exit=$LASTEXITCODE
if($exit -ne 0){throw 'QMT_AUTO_DAILY_FAILED_NEVER_AUTO_REPEAT_DOWNLOAD'}
if(-not $script:report){throw 'QMT_AUTO_DAILY_RESULT_MISSING'}
$report=$script:report.Substring('QMT_AUTO_DAILY='.Length) | ConvertFrom-Json
if($report.market_files_written -ne $false){throw 'QMT_AUTO_DAILY_MARKET_WRITE_REPORTED'}
if($Mode -eq 'plan' -and $report.qmt_history_download_called -ne $false){throw 'QMT_DAILY_READONLY_PLAN_DOWNLOADED'}
Write-Host ('QMT_AUTO_DAILY_SUCCESS MODE='+$Mode+' STATUS='+$report.status)
){throw 'QMT_DAILY_EXPECTED_COMMIT_BAD_FORMAT'}
  $actual=(git -C $tree rev-parse HEAD).Trim()
  if($LASTEXITCODE -ne 0 -or $actual -cne $ExpectedCommit){throw 'QMT_DAILY_PINNED_CODE_SHA_MISMATCH'}
}
if($Mode -eq 'plan'){
  # Expensive full-history verification and 156 regression cases run only
  # during explicit read-only preflight, never on the daily scheduled run.
  foreach($test in @('test_qmt_backtest_bulk_private.py','test_qmt_backtest_calibrated_overlay.py','test_qmt_backtest_catchup.py','test_qmt_backtest_stockday_coverage.py','test_qmt_backtest_incremental.py','test_qmt_backtest_auto_daily.py')){
    & $py -u -B (Join-Path (Join-Path $src 'tests') $test)
    if($LASTEXITCODE -ne 0){throw ('QMT_DAILY_OFFLINE_TEST_FAILED_NO_DOWNLOAD='+$test)}
  }
  Write-Host 'QMT_BACKTEST_156_SYNTHETIC_TESTS_PASS'
  $proven=@(
    @{Start='2026-10-14';End='2026-11-27';Sha='5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59'},
    @{Start='2026-11-28';End='2026-11-30';Sha='e32173a6460abd2133286a5b22ca63046c7930573cc3d64d8beef5343eed0bea'}
  )
  foreach($window in $proven){
    $cmd=@('--root',$MarketRoot,'--work',$work,'--start',$window.Start,'--end',$window.End,
           '--action','status','--use-pinned-plan','--expected-plan-sha256',$window.Sha)
    $read=@(& $py -B $baseline @cmd)
    if($LASTEXITCODE -ne 0){$read;throw ('QMT_DAILY_EXISTING_SHA_AUDIT_FAILED_NO_DOWNLOAD='+$window.Start)}
    $matches=@($read | Where-Object{$_ -like 'QMT_BACKTEST_CATCHUP_COMPLETE=*'})
    if($matches.Count -ne 1){throw 'QMT_DAILY_COMPLETED_CHECKPOINT_NOT_FOUND'}
    $doc=$matches[0].Substring('QMT_BACKTEST_CATCHUP_COMPLETE='.Length) | ConvertFrom-Json
    if($doc.status -ne 'CATCHUP_VERIFIED_PRIVATE_PROGRESS_READONLY' -or
       $doc.plan_sha256 -ne $window.Sha -or
       $doc.completed_batches_verified -ne 262 -or
       $doc.verified_stock_shards -ne 5225 -or
       $doc.market_files_written -ne $false -or
       $doc.qmt_history_download_called -ne $false){throw ('QMT_DAILY_ORIGINAL_CHECKPOINT_NOT_VERIFIED='+$window.Start)}
    Write-Host ('QMT_DAILY_SHA_AUDIT_PASS WINDOW='+$window.Start+'..'+$window.End+' VERIFIED_BATCHES='+$doc.completed_batches_verified+' CALIBRATED_STOCKS='+$doc.calibrated_stock_shards+' ISOLATED_STOCKS='+$doc.isolated_stock_shards+' NATIVE_1MIN_STOCKDAYS='+$doc.verified_native_1m_stockdays+' CALIBRATED_1MIN_STOCKDAYS='+$doc.verified_calibrated_1min_stockdays+' QMT_1DAY_STOCKDAYS='+$doc.verified_independent_qmt_1d_stockdays+' QMT_DAY_GAPS='+$doc.qmt_1d_gap_stockdays_in_completed_batches)
  }
  }
$args=@('--work',$work,'--root',$MarketRoot,'--action',$Mode,'--max-batches',"$MaxBatches")
if($Mode -eq 'run'){$args+=@('--download','--allow-qmt-cache-mutation')}
Write-Host ('QMT_AUTO_DAILY_ACTION='+$Mode+' MAX_BATCHES='+$MaxBatches)
$script:report=$null
& $py -u -B $daily @args | ForEach-Object {
  $line=[string]$_
  if($line -like 'QMT_BACKTEST_CATCHUP_BATCH_START=*' -or
     $line -like 'QMT_BACKTEST_CATCHUP_BATCH_COMPLETE=*' -or
     $line -like 'QMT_BACKTEST_CATCHUP_STOP_REVIEW_REQUIRED=*' -or
     $line -like 'QMT_AUTO_DAILY_REVIEW_REQUIRED=*'){Write-Host $line}
  if($line -like 'QMT_AUTO_DAILY=*'){
    $script:report=$line
    Write-Host $line
  }
}
$exit=$LASTEXITCODE
if($exit -ne 0){throw 'QMT_AUTO_DAILY_FAILED_NEVER_AUTO_REPEAT_DOWNLOAD'}
if(-not $script:report){throw 'QMT_AUTO_DAILY_RESULT_MISSING'}
$report=$script:report.Substring('QMT_AUTO_DAILY='.Length) | ConvertFrom-Json
if($report.market_files_written -ne $false){throw 'QMT_AUTO_DAILY_MARKET_WRITE_REPORTED'}
if($Mode -eq 'plan' -and $report.qmt_history_download_called -ne $false){throw 'QMT_DAILY_READONLY_PLAN_DOWNLOADED'}
Write-Host ('QMT_AUTO_DAILY_SUCCESS MODE='+$Mode+' STATUS='+$report.status)
