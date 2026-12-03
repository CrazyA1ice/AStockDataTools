# QMT paid-format first backtest overlay Windows pilot.
# Default mode is inspection (tests + real cached overlap seal only).
# -Mode download explicitly modifies the user's QMT local cache once;
# -Mode recover never calls a download, even after an interrupted prior run.
# No writes to original purchased Parquet/H5 or legacy market updater state.
param(
    [ValidateSet('inspect','download','recover')][string]$Mode = 'inspect',
    [string]$RepositoryRoot = 'D:\ChatGPT\AStockDataTools',
    [string]$MarketRoot = 'D:\stock',
    [string]$StartDate = '2026-10-14',
    [string]$EndDate = '2026-11-27',
    [string]$Stocks = '600000.SH,000001.SZ,688001.SH'
)
$ErrorActionPreference = 'Stop'
$sourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$worktree = Split-Path -Parent $sourceDir
$python = Join-Path $RepositoryRoot '.venv\Scripts\python.exe'
$private = Join-Path $RepositoryRoot 'ParquetLiveSync\work\qmt_backtest_bulk'
$bulk = Join-Path $sourceDir 'qmt_backtest_bulk_private.py'
$overlay = Join-Path $sourceDir 'qmt_backtest_calibrated_overlay.py'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'PYTHON_MISSING' }
if (@(git -C $worktree status --porcelain).Count -ne 0) { throw 'WORKTREE_DIRTY' }
foreach ($test in @('test_qmt_backtest_bulk_private.py','test_qmt_backtest_calibrated_overlay.py','test_qmt_backtest_catchup.py','test_qmt_backtest_stockday_coverage.py')) {
    $file = Join-Path (Join-Path $sourceDir 'tests') $test
    & $python -B $file
    if ($LASTEXITCODE -ne 0) { throw ('BULK_OFFLINE_TEST_FAILED_NO_DOWNLOAD=' + $test) }
}
Write-Host 'QMT_BACKTEST_94_SYNTHETIC_TESTS_PASS'
& $python -B $overlay --root $MarketRoot --work $private --action seal
if ($LASTEXITCODE -ne 0) { throw 'REAL_ANCHOR_SEAL_FAILED_NO_DOWNLOAD' }
Write-Host 'QMT_BACKTEST_REAL_ANCHOR_SEALED'
if ($Mode -eq 'inspect') {
    Write-Host 'QMT_BACKTEST_INSPECTION_DONE_NO_HISTORY_DOWNLOAD'
    return
}
$arg = @('--root',$MarketRoot,'--work',$private,'--start',$StartDate,'--end',$EndDate,'--stocks',$Stocks)
if ($Mode -eq 'download') {
    Write-Host 'QMT_BACKTEST_EXPLICIT_QMT_CACHE_DOWNLOAD_ONCE'
    & $python -B $bulk @arg --action stage --download --allow-qmt-cache-mutation
} else {
    Write-Host 'QMT_BACKTEST_QMT_CACHE_READONLY_RECOVERY'
    & $python -B $bulk @arg --action stage-cache
}
if ($LASTEXITCODE -ne 0) { throw 'PRIVATE_STAGE_REVIEW_REQUIRED_NO_AUTORETRY_USE_RECOVER' }
$buildLines = @(& $python -B $overlay @arg --action build)
if ($LASTEXITCODE -ne 0) { $buildLines; throw 'CALIBRATED_PRIVATE_BUILD_FAILED' }
$buildLines | ForEach-Object { Write-Host $_ }
$receipts = @($buildLines | Where-Object { $_ -like 'QMT_BACKTEST_OVERLAY=*' })
if ($receipts.Count -ne 1) { throw 'CALIBRATED_RECEIPT_MISSING' }
$report = $receipts[0].Substring('QMT_BACKTEST_OVERLAY='.Length) | ConvertFrom-Json
$qualified = @($report.results | Where-Object { $_.status -eq 'CALIBRATED_PRIVATE_SHARD' -or $_.status -eq 'REUSED_CALIBRATED' })
if ($qualified.Count -lt 1) { throw 'NO_QUALIFIED_CALIBRATED_1MIN_STOCK_USE_READONLY_COVERAGE_REVIEW' }
$stock = [string]$qualified[0].stock
$queryArg = @('--root',$MarketRoot,'--work',$private,'--start',$StartDate,'--end',$EndDate,'--stocks',$stock)
$queryLines = @(& $python -B $overlay @queryArg --action query)
if ($LASTEXITCODE -ne 0) { $queryLines; throw 'BACKTEST_OVERLAY_QUERY_FAILED' }
$queryLines | ForEach-Object { Write-Host $_ }
$queryReceipts = @($queryLines | Where-Object { $_ -like 'QMT_BACKTEST_OVERLAY=*' })
if ($queryReceipts.Count -ne 1) { throw 'QUERY_RECEIPT_MISSING' }
$query = $queryReceipts[0].Substring('QMT_BACKTEST_OVERLAY='.Length) | ConvertFrom-Json
if ($query.calibrated_qmt_rows -lt 241 -or $query.original_purchased_modified -eq $true) {
    throw 'QMT_OVERLAY_BACKTEST_QA_NOT_ADMITTED'
}
Write-Host ('QMT_BACKTEST_FIRST_CALIBRATED_OVERLAY_PASS_STOCK=' + $stock + ' QMT_1MIN_ROWS=' + $query.calibrated_qmt_rows + ' QUALIFIED_STOCKS=' + $qualified.Count)
