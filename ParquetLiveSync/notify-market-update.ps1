# Log-only completion status (PowerShell 5.1); desktop UI disabled.
# Preserve the existing caller and -DryRun contract. No Windows UI or external delivery.
param(
    [ValidateSet('SUCCESS','PARTIAL','FAILED')][string]$Status='FAILED',
    [string]$Summary='',
    [string]$LogPath='',
    [switch]$DryRun
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$label=switch($Status){'SUCCESS' {'完成'} 'PARTIAL' {'部分失败'} 'FAILED' {'失败'}}
$title='A股每日更新：'+$label
$detail=if($Summary){$Summary}else{'请查看本地运行报告'}
if($detail.Length -gt 620){$detail=$detail.Substring(0,617)+'...'}
$message=$detail
if($LogPath){$message+="`n日志："+$LogPath}
Write-Host ("MARKET_NOTIFICATION_STATUS="+$Status)
Write-Host ("MARKET_NOTIFICATION_TEXT="+$message.Replace("`n",' | '))
if($DryRun){
    Write-Host 'MARKET_NOTIFICATION_DRY_RUN_NO_DESKTOP=TRUE'
    return
}
# The unified runner already persists its full transcript, stage logs and
# JSON verification/summary receipts. Never show a toast or blocking popup.
Write-Host 'MARKET_NOTIFICATION_DESKTOP_DISABLED=TRUE'
Write-Host 'MARKET_NOTIFICATION_METHOD=LOCAL_LOG_ONLY'
