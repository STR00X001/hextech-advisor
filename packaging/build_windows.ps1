# Windows 打包：生成 dist\HextechAdvisor\ 并压成 zip
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
python -m venv .venv-build
.\.venv-build\Scripts\pip install -q -r requirements.txt pyinstaller
.\.venv-build\Scripts\pyinstaller packaging\advisor.spec --noconfirm
Compress-Archive -Path dist\HextechAdvisor\* -DestinationPath dist\HextechAdvisor-windows.zip -Force
Write-Host "done: dist\HextechAdvisor-windows.zip"
