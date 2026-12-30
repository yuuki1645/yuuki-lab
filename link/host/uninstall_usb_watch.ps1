#requires -Version 5.1
# 新監視には終了を依頼する。手動起動した Hub やブリッジは終了しない。
$ErrorActionPreference = "Continue"

$startup = [Environment]::GetFolderPath("Startup")
$lnkPath = Join-Path $startup "yuuki-lab USB Hub.lnk"
if (Test-Path -LiteralPath $lnkPath) {
    Remove-Item -LiteralPath $lnkPath -Force
    Write-Output "スタートアップから外した"
    Write-Output $lnkPath
} else {
    Write-Output "スタートアップには無かった"
}

$watchHome = Join-Path $HOME ".yuuki-lab\usb-watch"
if (Test-Path -LiteralPath $watchHome) {
    New-Item -ItemType File -Force -Path (Join-Path $watchHome "quit") | Out-Null
    Write-Output "監視に終了を依頼しました。操作・記録中はトルクOFFと記録終了後にトレイから終了してください。"
}

# 旧版の PowerShell トレイのみ対象
$watchers = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -eq "powershell.exe" -and $_.CommandLine -and $_.CommandLine -like "*usb_hub_watch.ps1*"
})
foreach ($proc in $watchers) {
    Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Output ("監視を止めた PID " + $proc.ProcessId)
}
if ($watchers.Count -eq 0) {
    Write-Output "旧版の監視なし"
}
