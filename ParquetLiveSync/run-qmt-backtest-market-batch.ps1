# Preview, or explicitly run one immutable SHA-pinned 20-stock QMT SH/SZ catch-up.
# Default is readonly: four offline suites, SHA-backed coverage, sector plan.
# -Mode run makes one QMT 1m+1d batch cache download and writes private shards;
# -Mode recover never downloads and does not redo completed batches.
param(
    [ValidateSet('plan','run','recover')][string]$Mode = 'plan',
    [string]$RepositoryRoot = 'D:\ChatGPT\AStockDataTools',
    [string]$MarketRoot = 'D:\stock',
    [string]$StartDate = '2026-10-14',
    [string]$EndDate = '2026-11-27',
    [int]$StartBatch = 0,
    [ValidateRange(1,5)][int]$MaxBatches = 1
)
$ErrorActionPreference = 'Stop'
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$w = Split-Path -Parent $src
$py = Join-Path $RepositoryRoot '.venv\Scripts\python.exe'
$work = Join-Path $RepositoryRoot 'ParquetLiveSync\work\qmt_backtest_bulk'
$coverage = Join-Path $src 'qmt_backtest_stockday_coverage.py'
$catchup = Join-Path $src 'qmt_backtest_catchup.py'
if (-not(Test-Path -LiteralPath $py -PathType Leaf)) { throw 'PYTHON_MISSING' }
if (@(git -C $w status --porcelain).Count -ne 0) { throw 'WORKTREE_DIRTY' }
foreach ($test in @('test_qmt_backtest_bulk_private.py','test_qmt_backtest_calibrated_overlay.py','test_qmt_backtest_catchup.py','test_qmt_backtest_stockday_coverage.py')) {
    & $py -B (Join-Path (Join-Path $src 'tests') $test)
    if ($LASTEXITCODE -ne 0) { throw ('QMT_CATCHUP_TEST_FAILED_NO_DOWNLOAD=' + $test) }
}
Write-Host 'QMT_BACKTEST_94_SYNTHETIC_TESTS_PASS'
$cv = @(& $py -B $coverage --work $work --start $StartDate --end $EndDate --stocks '600000.SH,000001.SZ,688001.SH')
if ($LASTEXITCODE -ne 0) { $cv; throw 'EXISTING_THREE_ANCHOR_STOCKDAY_COVERAGE_FAILED_NO_DOWNLOAD' }
$cl = @($cv | Where-Object { $_ -like 'QMT_BACKTEST_STOCKDAY_COVERAGE=*' })
if ($cl.Count -ne 1) { throw 'COVERAGE_REPORT_MISSING' }
$cr = $cl[0].Substring('QMT_BACKTEST_STOCKDAY_COVERAGE='.Length) | ConvertFrom-Json
if (-not $cr.calendar_proven -or $cr.market_files_written -ne $false -or $cr.qmt_history_download_called -ne $false) { throw 'COVERAGE_NOT_PROVEN' }
Write-Host ('QMT_ANCHOR_COVERAGE_EXPECTED='+$cr.expected_stockdays_if_continuously_listed+' RAW_1MIN='+$cr.native_1m_complete_stockdays+' CALIBRATED_1MIN='+$cr.calibrated_overlay_1min_stockdays+' QMT_1DAY='+$cr.qmt_1d_observed_stockdays+' QMT_DAY_GAPS='+$cr.qmt_1d_gap_stockdays)
$p = @(& $py -B $catchup --root $MarketRoot --work $work --start $StartDate --end $EndDate --action plan)
if ($LASTEXITCODE -ne 0) { $p; throw 'QMT_CURRENT_SECTOR_PLAN_FAILED_NO_DOWNLOAD' }
$pl = @($p | Where-Object { $_ -like 'QMT_BACKTEST_CATCHUP_PLAN=*' })
if ($pl.Count -ne 1) { $p; throw 'MARKET_PLAN_REPORT_MISSING' }
$plan = $pl[0].Substring('QMT_BACKTEST_CATCHUP_PLAN='.Length) | ConvertFrom-Json
if ($plan.stocks -lt 4000 -or $plan.batches -le 0 -or [string]$plan.plan_sha256 -notmatch '^[0-9a-f]{64}$' -or $plan.market_files_written -ne $false) { throw 'MARKET_PLAN_NOT_SAFE' }
Write-Host ('QMT_FULL_MARKET_PLAN_STOCKS='+$plan.stocks+' BATCHES='+$plan.batches+' SHA256='+$plan.plan_sha256+' FIRST_BATCH='+($plan.first_batch -join ','))
if ($Mode -eq 'plan') { Write-Host 'QMT_FULL_MARKET_READONLY_PLAN_PASS_NO_DOWNLOAD'; return }
$a = @('--root',$MarketRoot,'--work',$work,'--start',$StartDate,'--end',$EndDate,'--action',$Mode,'--start-batch',"$StartBatch",'--max-batches',"$MaxBatches",'--expected-plan-sha256',([string]$plan.plan_sha256))
if ($Mode -eq 'run') { $a += @('--download','--allow-qmt-cache-mutation') }
$run = @(& $py -B $catchup @a)
$exit = $LASTEXITCODE
$run | Where-Object { $_ -like 'QMT_BACKTEST_CATCHUP_BATCH_START=*' -or $_ -like 'QMT_BACKTEST_CATCHUP_BATCH_COMPLETE=*' -or $_ -like 'QMT_BACKTEST_CATCHUP_BATCH_REUSED=*' -or $_ -like 'QMT_BACKTEST_CATCHUP_STOP_REVIEW_REQUIRED=*' -or $_ -like 'QMT_BACKTEST_CATCHUP_REVIEW_REQUIRED=*' -or $_ -like 'QMT_BACKTEST_CATCHUP_COMPLETE=*' } | ForEach-Object { Write-Host $_ }
if ($exit -ne 0) { throw 'CATCHUP_STOP_REVIEW_REQUIRED_DO_NOT_RERUN_DOWNLOAD_USE_RECOVER' }
$rl = @($run | Where-Object { $_ -like 'QMT_BACKTEST_CATCHUP_COMPLETE=*' })
if ($rl.Count -ne 1) { throw 'CATCHUP_COMPLETION_REPORT_MISSING_NO_AUTORETRY' }
$rr = $rl[0].Substring('QMT_BACKTEST_CATCHUP_COMPLETE='.Length) | ConvertFrom-Json
if ($rr.status -ne 'PRIVATE_CATCHUP_BATCHES_PROCESSED' -or $rr.market_files_written -ne $false) { throw 'CATCHUP_COMPLETION_NOT_ADMITTED' }
Write-Host ('QMT_FULL_MARKET_'+$Mode.ToUpperInvariant()+'_PRIVATE_BATCH_PASS START_BATCH='+$StartBatch+' MAX_BATCHES='+$MaxBatches+' PLAN_SHA256='+$plan.plan_sha256)
