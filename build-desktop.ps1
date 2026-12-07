param([string]$Python = "python")
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
& $Python -m PyInstaller --noconfirm --onedir --windowed --name Folw --add-data 'static;static' --hidden-import webview.platforms.edgechromium --hidden-import webview.platforms.winforms --collect-data webview desktop.py
if ($LASTEXITCODE -ne 0) { throw '桌面应用构建失败。' }
Write-Output (Join-Path $PSScriptRoot 'dist\Folw\Folw.exe')
