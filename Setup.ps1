param([switch]$WithoutModel)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
        & py.exe -3.10 -m venv .venv
        if ($LASTEXITCODE) {throw 'Нужен Python 3.10.'}
    }
    & .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    if ($LASTEXITCODE) {throw 'Проверьте установку зависимостей Python.'}
    & npm.cmd --prefix frontend ci --ignore-scripts --no-audit --no-fund
    if ($LASTEXITCODE) {throw 'Ошибка установки зависимостей интерфейса.'}
    & npm.cmd --prefix frontend run build
    if ($LASTEXITCODE) {throw 'Ошибка сборки интерфейса.'}
    if (-not $WithoutModel) {
        & npm.cmd ci --ignore-scripts --no-audit --no-fund
        if ($LASTEXITCODE) {throw 'Ошибка установки локального движка модели.'}
        & .\Install-Model.ps1 -Model @('qwen3-1.7b','qwen3.5-4b')
    }
    & .\.venv\Scripts\python.exe -X utf8 -m pytest -q tests
    if ($LASTEXITCODE) {throw 'Ошибка тестирования.'}
    & npm.cmd --prefix frontend test
    if ($LASTEXITCODE) {throw 'Ошибка тестирования расчётов.'}
    Write-Output 'OK. Start.cmd'
} finally {
    Pop-Location
}
