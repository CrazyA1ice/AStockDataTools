# Safe pinned-plan continuous QMT 1m/1d A-share catch-up.
# 'plan' (default): 110 synthetic tests + immutable read-only SHA/coverage.
# 'run': explicit cache download for up to MaxBatches new batches (20 stocks each).
# 'recover': cache-only resume for already attempted, never re-download.
# Stops on any failed batch, leaving immutable attempt receipts for review.
param(
  [ValidateSet('plan','run','recover')][string]$Mode = 'plan',
  [string]$RepositoryRoot = 'D:\ChatGPT\AStockDataTools',
  [string]$MarketRoot = 'D:\stock',
  [string]$StartDate = '2026-10-14',
  [string]$EndDate = '2026-11-27',
  [string]$PinnedPlanSHA256 = '5046ad9c3a5b9025dc2496f9a2a4475c3cc768d3668258f77e79840308817b59',
  [ValidateRange(-1,10000)][int]$StartBatch = -1,
  [ValidateRange(1,262)][int]$MaxBatches = 25
)
$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$worktree = Split-Path -Parent $dir
$py = Join-Path $RepositoryRoot '.venv\Scripts\python.exe'
$work = Join-Path $RepositoryRoot 'ParquetLiveSync\work\qmt_backtest_bulk'
$engine = Join-Path $dir 'qmt_backtest_catchup.py'
if (-not(Test-Path -LiteralPath $py -PathType Leaf)) { throw 'PYTHON_MISSING' }
if (@(git -C $worktree status --porcelain).Count -ne 0) { throw 'WORKTREE_DIRTY' }
if ($PinnedPlanSHA256 -cnotmatch '^[0-9a-f]{64}$') { throw 'PINNED_PLAN_SHA_FORMAT_INVALID' }
foreach ($file in @('test_qmt_backtest_bulk_private.py','test_qmt_backtest_calibrated_overlay.py','test_qmt_backtest_catchup.py','test_qmt_backtest_stockday_coverage.py')) {
  & $py -u -B (Join-Path (Join-Path $dir 'tests') $file)
  if ($LASTEXITCODE -ne 0) { throw ('OFFLINE_TEST_FAILED_NO_DOWNLOAD=' + $file) }
}
Write-Host 'QMT_BACKTEST_110_SYNTHETIC_TESTS_PASS'
$common = @('--root',$MarketRoot,'--work',$work,'--start',$StartDate,'--end',$EndDate,'--expected-plan-sha256',$PinnedPlanSHA256,'--use-pinned-plan')
$lines = @(& $py -u -B $engine @common --action status)
$ex = $LASTEXITCODE
if ($ex -ne 0) { $lines; throw 'PINNED_SECTOR_PLAN_OR_RECEIPT_VERIFICATION_FAILED_NO_DOWNLOAD' }
$receipts = @($lines | Where-Object { $_ -like 'QMT_BACKTEST_CATCHUP_COMPLETE=*' })
if ($receipts.Count -ne 1) { $lines; throw 'PINNED_PROGRESS_RECEIPT_MISSING' }
$progress = $receipts[0].Substring('QMT_BACKTEST_CATCHUP_COMPLETE='.Length) | ConvertFrom-Json
if ($progress.status -ne 'CATCHUP_VERIFIED_PRIVATE_PROGRESS_READONLY' -or $progress.plan_sha256 -ne $PinnedPlanSHA256 -or $progress.market_files_written -ne $false -or $progress.qmt_history_download_called -ne $false) { throw 'PINNED_PROGRESS_NOT_TRUSTED' }
Write-Host ('QMT_PINNED_PROGRESS_STOCKS='+$progress.universe_stocks+' BATCHES='+$progress.completed_batches_verified+'/'+$progress.total_batches+' NEXT='+$progress.next_unfinished_batch_index+' VERIFIED_STOCKS='+$progress.verified_stock_shards+' CALIBRATED_STOCKS='+$progress.calibrated_stock_shards+' ISOLATED_STOCKS='+$progress.isolated_stock_shards+' NATIVE_1MIN_STOCKDAYS='+$progress.verified_native_1m_stockdays+' CALIBRATED_1MIN_STOCKDAYS='+$progress.verified_calibrated_1min_stockdays+' CALIBRATED_1MIN_GAPS='+$progress.calibrated_1min_gap_stockdays_in_completed_batches+' QMT_1DAY_STOCKDAYS='+$progress.verified_independent_qmt_1d_stockdays+' QMT_1DAY_GAPS='+$progress.qmt_1d_gap_stockdays_in_completed_batches)
if ($progress.isolated_stock_shards -gt 0) { Write-Host ('QMT_PINNED_ISOLATED_STOCKS_JSON='+($progress.isolated_stocks | ConvertTo-Json -Compress -Depth 5)) }
if ($Mode -eq 'plan') { Write-Host 'QMT_PINNED_READONLY_PROGRESS_PASS_NO_DOWNLOAD'; return }
if ($null -eq $progress.next_unfinished_batch_index) {
  Write-Host 'QMT_ALL_PINNED_BATCHES_ALREADY_VERIFIED_NO_DOWNLOAD'
  return
}
if ($StartBatch -eq -1) { $StartBatch = [int]$progress.next_unfinished_batch_index }
if ($StartBatch -ge [int]$progress.total_batches) { throw 'START_BATCH_OUT_OF_PINNED_RANGE' }
$argument = $common + @('--action',$Mode,'--start-batch',"$StartBatch",'--max-batches',"$MaxBatches")
if ($Mode -eq 'run') { $argument += @('--download','--allow-qmt-cache-mutation') }
Write-Host ('QMT_PINNED_BATCH_EXECUTION_MODE='+$Mode+' START='+$StartBatch+' MAX='+$MaxBatches+' PLAN_SHA256='+$PinnedPlanSHA256)
$script:finished = $null
& $py -u -B $engine @argument | ForEach-Object {
  $line = [string]$_
  if ($line -like 'QMT_BACKTEST_CATCHUP_BATCH_START=*' -or
      $line -like 'QMT_BACKTEST_CATCHUP_BATCH_REUSED=*' -or
      $line -like 'QMT_BACKTEST_CATCHUP_BATCH_COMPLETE=*' -or
      $line -like 'QMT_BACKTEST_CATCHUP_STOP_REVIEW_REQUIRED=*' -or
      $line -like 'QMT_BACKTEST_CATCHUP_REVIEW_REQUIRED=*') {
    Write-Host $line
  }
  if ($line -like 'QMT_BACKTEST_CATCHUP_COMPLETE=*') {
    $script:finished = $line
    Write-Host $line
  }
}
$code = $LASTEXITCODE
if ($code -ne 0) { throw 'BATCH_STOPPED_NO_AUTO_RETRY_USE_MODE_RECOVER_AFTER_REVIEW' }
if (-not $script:finished) { throw 'BATCH_COMPLETION_RECEIPT_MISSING_NO_AUTORETRY' }
$finished = $script:finished.Substring('QMT_BACKTEST_CATCHUP_COMPLETE='.Length) | ConvertFrom-Json
if ($finished.status -ne 'PRIVATE_CATCHUP_BATCHES_PROCESSED' -or
    $finished.plan_sha256 -ne $PinnedPlanSHA256 -or
    $finished.market_files_written -ne $false) { throw 'BATCH_COMPLETION_UNTRUSTED' }
Write-Host ('QMT_PINNED_CONTINUOUS_BATCH_PASS MODE='+$Mode+' COMPLETED_NEW='+@($finished.completed_batch_indices).Count+' SKIPPED_VERIFIED='+$finished.already_committed_batches_skipped+' START='+$StartBatch+' MAX='+$MaxBatches)
