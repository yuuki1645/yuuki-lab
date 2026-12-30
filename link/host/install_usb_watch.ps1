#requires -Version 5.1
param([ValidatePattern('^(COM[0-9]+)?$')][string]$Port = "")
$ErrorActionPreference = "Stop"

$script = Join-Path $PSScriptRoot "usb_watch.py"
$pythonw = python -c "import json, sys, pathlib; print(json.dumps(str(pathlib.Path(sys.executable).with_name('pythonw.exe'))))" | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $pythonw)) {
    throw "pythonw.exe がありません。Python の Windows 版を確認してください。"
}
$enroll = @("-X", "utf8", $script, "--register")
if ($Port) { $enroll += @("--port", $Port) }
python @enroll
if ($LASTEXITCODE -ne 0) { throw "登録できません。接続機器と requirements-watch.txt を確認してください。" }

$startup = [Environment]::GetFolderPath("Startup")
$link = Join-Path $startup "yuuki-lab USB Hub.lnk"
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = '-X utf8 "' + $script + '"'
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.Save()
Start-Process -FilePath $link
Write-Output "監視を登録しました。タスクトレイの Yuuki Lab を確認してください。"
