param([Parameter(Mandatory=$true)][string[]]$Model)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = 'python.exe' }
& $python -X utf8 (Join-Path $PSScriptRoot 'install_model.py') @Model
if ($LASTEXITCODE) {throw 'Не удалось установить модель. Повторный запуск продолжит загрузку.'}
