# Post-first-pass, frozen-current-universe QMT day-incremental private update.
# plan is completely read-only. prepare writes only the new private SHA plan.
# run explicitly changes QMT-owned 1m/1d cache and writes project-private 241
# source+calibrated overlay receipts. No original purchased Parquet/H5 write.
# recover ONLY accepts a batch carrying an earlier authentic download intent.
param(
  [ValidateSet('plan','prepare','status','run','recover','resume')][string]$Mode = 'plan',
  [string]$RepositoryRoot = 'D:\ChatGPT\AStockDataTools',
  [string]$MarketRoot = 'D:\stock',
  [string]$StartDate = '2026-11-28',
  [string]$EndDate = '2026-11-30',
  [ValidateRange(1,262)][int]$MaxBatches = 25,
  [ValidateRange(-1,261)][int]$StartBatch = -1
)
$ErrorActionPreference = 'Stop'
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$worktree = Split-Path -Parent $src
$py = Join-Path $RepositoryRoot '.venv\Scripts\python.exe'
$work = Join-Path $RepositoryRoot 'ParquetLiveSync\work\qmt_backtest_bulk'
$baseline = Join-Path $src 'qmt_backtest_catchup.py'
$incremental = Join-Path $src 'qmt_backtest_incremental.py'
$baselineSHA = '5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59'
if (-not(Test-Path -LiteralPath $py -PathType Leaf)){throw 'PYTHON_MISSING'}
if (@(git -C $worktree status --porcelain).Count -ne 0){throw 'WORKTREE_DIRTY'}
foreach($test in @('test_qmt_backtest_bulk_private.py','test_qmt_backtest_calibrated_overlay.py','test_qmt_backtest_catchup.py','test_qmt_backtest_stockday_coverage.py','test_qmt_backtest_incremental.py')){
  & $py -u -B (Join-Path (Join-Path $src 'tests') $test)
  if($LASTEXITCODE -ne 0){throw ('INCREMENTAL_OFFLINE_TEST_FAILED_NO_DOWNLOAD='+$test)}
}
Write-Host 'QMT_BACKTEST_141_SYNTHETIC_TESTS_PASS'
$baselineArgs = @('--root',$MarketRoot,'--work',$work,
  '--start','2026-10-14','--end','2026-11-27','--action','status',
  '--use-pinned-plan','--expected-plan-sha256',$baselineSHA)
$baseOut = @(& $py -B $baseline @baselineArgs)
if($LASTEXITCODE -ne 0){$baseOut;throw 'BASELINE_SHA_AUDIT_FAILED_NO_DOWNLOAD'}
$bLines = @($baseOut | Where-Object {$_ -like 'QMT_BACKTEST_CATCHUP_COMPLETE=*'})
if($bLines.Count -ne 1){throw 'BASELINE_PROGRESS_RECEIPT_MISSING'}
$b = $bLines[0].Substring('QMT_BACKTEST_CATCHUP_COMPLETE='.Length) | ConvertFrom-Json
if($b.plan_sha256 -ne $baselineSHA -or
   $b.completed_batches_verified -ne 262 -or
   $b.verified_stock_shards -ne 5225 -or
   $b.market_files_written -ne $false -or
   $b.qmt_history_download_called -ne $false){throw 'BASELINE_FIRST_PASS_NOT_VERIFIED_NO_DOWNLOAD'}
Write-Host ('QMT_FIRSTPASS_SHA_AUDIT_PASS BATCHES='+$b.completed_batches_verified+'/262 STOCKS='+$b.verified_stock_shards+' CALIBRATED='+$b.calibrated_stock_shards+' ISOLATED='+$b.isolated_stock_shards+' NATIVE_1MIN_STOCKDAYS='+$b.verified_native_1m_stockdays+' CALIBRATED_1MIN_STOCKDAYS='+$b.verified_calibrated_1min_stockdays+' QMT_1DAY_STOCKDAYS='+$b.verified_independent_qmt_1d_stockdays+' QMT_1DAY_GAPS='+$b.qmt_1d_gap_stockdays_in_completed_batches)
if($b.isolated_stock_shards -gt 0){
  $types=@($b.isolated_stocks | Group-Object category | ForEach-Object {"$($_.Name)=$($_.Count)"})
  Write-Host ('QMT_ISOLATE_TRIAGE_CATEGORIES='+($types -join ','))
  $b.isolated_stocks | ForEach-Object {Write-Host ('QMT_ISOLATE '+$_.stock+' BATCH='+$_.batch_index+' CLASS='+$_.category+' RAW_1MIN_DAYS='+$_.native_1m_accepted_days+' QMT_DAY_DAYS='+$_.qmt_independent_1d_observed_days)}
}
$incrementalArgs = @('--root',$MarketRoot,'--work',$work,
 '--start',$StartDate,'--end',$EndDate)
if($Mode -eq 'run' -or $Mode -eq 'resume'){
  # Modes run and resume are explicitly approved, preserving prior SHA plan.
  $prep = @(& $py -u -B $incremental @incrementalArgs --action prepare)
  if($LASTEXITCODE -ne 0){$prep;throw 'INCREMENTAL_PLAN_PREPARE_FAILED_NO_DOWNLOAD'}
  $prep | ForEach-Object {Write-Host $_}
}
if($Mode -eq 'resume'){
  $pre = @(& $py -u -B $incremental @incrementalArgs --action status)
  if($LASTEXITCODE -ne 0){$pre;throw 'INCREMENTAL_RESUME_STATUS_FAILED_BEFORE_DOWNLOAD'}
  $preLines = @($pre | Where-Object {$_ -like 'QMT_BACKTEST_INCREMENTAL=*'})
  if($preLines.Count -ne 1){$pre;throw 'INCREMENTAL_RESUME_STATUS_MISSING'}
  $preDoc = $preLines[0].Substring('QMT_BACKTEST_INCREMENTAL='.Length) | ConvertFrom-Json
  if($preDoc.status -ne 'CATCHUP_VERIFIED_PRIVATE_PROGRESS_READONLY' -or
     $preDoc.market_files_written -ne $false -or
     $preDoc.qmt_history_download_called -ne $false){throw 'INCREMENTAL_RESUME_STATUS_NOT_TRUSTED'}
  Write-Host ('QMT_INCREMENTAL_SAFE_RESUME_CHECKPOINT COMPLETED='+$preDoc.completed_batches_verified+'/'+$preDoc.total_batches+' NEXT='+$preDoc.next_unfinished_batch_index+' PREVIOUS_DOWNLOAD_ATTEMPT='+$preDoc.next_unfinished_batch_download_attempt_exists+' SAFE_MODE='+$preDoc.next_unfinished_safe_resume_mode)
}
$arguments = $incrementalArgs + @('--action',$Mode,'--start-batch',"$StartBatch",'--max-batches',"$MaxBatches")
if($Mode -eq 'run' -or $Mode -eq 'resume'){$arguments += @('--download','--allow-qmt-cache-mutation')}
Write-Host ('QMT_NEXT_SESSION_INCREMENTAL_MODE='+$Mode+' WINDOW='+$StartDate+'..'+$EndDate+' MAX_BATCHES='+$MaxBatches)
$script:final = $null
& $py -u -B $incremental @arguments | ForEach-Object {
  $line = [string]$_
  if($line -like 'QMT_BACKTEST_CATCHUP_BATCH_START=*' -or
     $line -like 'QMT_BACKTEST_CATCHUP_BATCH_COMPLETE=*' -or
     $line -like 'QMT_BACKTEST_CATCHUP_BATCH_REUSED=*' -or
     $line -like 'QMT_BACKTEST_CATCHUP_STOP_REVIEW_REQUIRED=*' -or
     $line -like 'QMT_BACKTEST_INCREMENTAL_REVIEW_REQUIRED=*'){Write-Host $line}
  if($line -like 'QMT_BACKTEST_INCREMENTAL=*'){
    $script:final = $line
    Write-Host $line
  }
}
$exit = $LASTEXITCODE
if($exit -ne 0){throw 'INCREMENTAL_FAIL_STOP_NO_AUTOMATIC_REDOWNLOAD_USE_RECOVER_ONLY_AFTER_REVIEW'}
if(-not $script:final){throw 'INCREMENTAL_RESULT_MISSING'}
$result = $script:final.Substring('QMT_BACKTEST_INCREMENTAL='.Length) | ConvertFrom-Json
if($result.market_files_written -ne $false){
  # No success report may omit or authorize mutation of purchased Parquet/H5.
  throw 'INCREMENTAL_MARKET_WRITE_UNEXPECTED'
}
Write-Host ('QMT_NEXT_SESSION_INCREMENTAL_STAGE_FINISHED MODE='+$Mode+' WINDOW='+$StartDate+'..'+$EndDate)
