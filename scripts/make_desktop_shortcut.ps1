# pm-platform 桌面快捷方式生成（幂等，可重跑）
# 目标：桌面「平台验证.lnk」→ wscript.exe 静默跑 scripts\open_platform.vbs（缺服务自动拉起 → 开浏览器）
# 注意：本文件须带 UTF-8 BOM（Windows PowerShell 5.1 无 BOM 会按 GBK 读，中文文件名会乱码）
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop '平台验证.lnk'

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = Join-Path $env:WINDIR 'System32\wscript.exe'
$sc.Arguments = '"' + (Join-Path $root 'scripts\open_platform.vbs') + '"'
$sc.WorkingDirectory = $root
$sc.IconLocation = (Join-Path $env:WINDIR 'System32\shell32.dll') + ',13'
$sc.Description = 'pm-platform 一键入口：确保 8000/5173 服务在跑，打开 http://localhost:5173'
$sc.Save()

Write-Output ('created: ' + $lnk)
