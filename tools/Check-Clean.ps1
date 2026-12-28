#requires -Version 7.0
<# Проверка установки из исходников на Windows x64. Рабочее дерево не меняется. #>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or -not [Environment]::Is64BitProcess) { throw 'Нужна Windows x64.' }
$source = Split-Path -Parent $PSScriptRoot
$system = [Environment]::SystemDirectory
$bins = @($system, $env:SystemRoot, $PSHOME)
foreach ($program in 'py.exe', 'npm.cmd', 'node.exe') {
    $bin = (Get-Command $program -CommandType Application -ErrorAction Stop).Source
    $bins += Split-Path -Parent $bin
}
$manifest = @{
    '.' = 'run.py install_model.py requirements.txt Setup.ps1 models.json'
    'docs/preview' = '24-U.pdf'
    'examples' = '01-discrepancies.json 02-clean.json 03-ambiguous.json'
    'frontend' = 'index.html package.json package-lock.json'
    'evaluation/stage9' = 'current-results.json current.py'
    'evaluation/series_x' = 'first-pass.json'
    'evaluation/series_y' = 'first-pass.json evidence.json SHA256SUMS verify.py protocol.md'
    'evaluation/series_z' = 'first-pass.json evidence.json SHA256SUMS verify.py protocol.md'
    'evaluation/defense' = 'previous-code.zip trial-code.zip freeze.txt evidence.json first-y.json first-y-4b.json remote-y.json paired-y.json remote.py direct.py score.py numbering.py z-code.zip first-z.json first-z-4b.json direct-z.json numbering-api.json numbering-local.json metrics.json combined-z.json protocol-z.md evidence-final.json'
    'evaluation/finance' = '__main__.py model.py assumptions.json scenarios.csv scenarios.md cost.svg'
    'tests' = 'test_defense_final.py test_access_control.py test_accounts.py test_amendments.py test_approval.py test_auto_backup.py test_consistency.py test_contract_comments.py test_control_v22.py test_course_isolation.py test_database_encryption.py test_disputa.py test_documents.py test_drafts.py test_encrypted_backup.py test_engine_v2.py test_engine.py test_evaluation.py test_exports_v2.py test_finance_defense.py test_import_limits.py test_inspection.py test_install_model.py test_integration.py test_isolated_import.py test_local_models.py test_local_privacy.py test_logout_others.py test_measurement_v21.py test_mfa.py test_migration_v2.py test_negation.py test_notifications.py test_pilot.py test_policies.py test_qualifiers_v23.py test_redaction.py test_retention.py test_retrieval_v2.py test_season_preferences.py test_server.py test_sharing.py test_windows_keys.py test_workspace.py'
    'review' = '__init__.py accounts.py amendments.py amounts.py approval.py assistant.py auto_backup.py backup.py comments.py database.py disputa.py documents.py drafts.py engine.py isolated_import.py llm.py mfa.py notifications.py policies.py preview.py redaction.py retention.py retrieval.py roles.json numbering.py run_modes.py scope.py semantics.py server.py storage.py validation.py windows_keys.py worker.mjs workspace.py'
    'frontend/src' = 'account.css Account.jsx amendments.css approval.css Approval.jsx assessment.css Assessment.jsx Assistant.jsx auth.css Auth.jsx common.jsx Comparison.jsx contract-comments.css ContractComments.jsx DataSettings.jsx difference.mjs Document.jsx drafts.css Drafts.jsx economics.mjs Editor.jsx holidayMotion.mjs horizon.css Horizon.jsx inspector.css Inspector.jsx intake.css intake.mjs library.css Library.jsx main.jsx mfa.css MfaSettings.jsx motion-festive.css motion-flowers.css motion-history.css motion.css notifications.css Notifications.jsx Overview.jsx policies.css Policies.jsx privacy.css product.css RedactDialog.jsx Review.jsx ReviewStart.jsx season.css season.mjs style.css theme.css tools.css UnityPanorama.jsx useArtwork.js WaitCost.jsx workspace.css WorkspaceTools.jsx'
    'frontend/public/assets' = 'april-cap.svg april.svg defender-cap.svg defender.svg easter-cap.svg easter.svg halloween-cap.svg halloween.svg knowledge-cap.svg knowledge.svg leaves.svg march-cap.svg march.svg mark.svg maslenitsa-cap.svg maslenitsa.svg petals.svg russia-cap.svg russia.svg space-cap.svg space.svg stars.svg theme.js unity-cap.svg unity.svg valentine-cap.svg valentine.svg victory-cap.svg victory.svg winter-cap.svg winter.svg'
    'frontend/tests' = 'access.mjs approval.mjs browser.mjs closed.mjs current-quality.mjs difference.test.mjs economics.test.mjs editor.mjs horizon.mjs intake.test.mjs interior.mjs mfa.mjs privacy.mjs season-browser.mjs season-motion.mjs season.test.mjs serve.py workspace.mjs'
    'evaluation/v1' = 'challenge-results.json engine.py.txt results.json'
    'evaluation/v2' = 'blind-v2-results.json context.json engine.py.txt qwen4b-control.json'
    'evaluation/v2/models' = 'gemma4-e4b-6t-16.json qwen3-1.7b-6t-16.json qwen3.5-4b-6t-16.json qwen3.5-9b-6t-16.json'
    'evaluation/v21' = 'blind-v2-results.json context.json engine.py.txt fresh-v21-results.json'
    'evaluation/v22' = 'blind-v2-results.json context.json engine.py.txt final-v22-results.json fresh-v21-results.json'
    'evaluation/v23' = 'blind-v2-results.json context.json engine.py.txt final-v22-results.json fresh-v21-results.json independent-v23-results.json'
    'evaluation/v231' = 'archive.py blind-v2-results.json context.json final-v22-results.json fresh-v21-results.json independent-v23-results.json'
    'evaluation/v231/source' = 'amounts.py engine.py llm.py retrieval.py worker.mjs'
    'evaluation/prior' = 'engine.py.txt llm.py.txt worker.mjs.txt'
    'evaluation' = 'audit.py blind-v2.json challenge-results.json challenge.json compare.py context_check.py final-v22.json fresh-v21.json golden.json holdout-results.json holdout.json independent-v23.json metrics.py pilot.py results.json run.py'
}
# Новые файлы не подхватываем автоматически. Нельзя молча пропускать новые проверки.
$testDir = Join-Path $source 'tests'
if ([IO.File]::GetAttributes($testDir) -band [IO.FileAttributes]::ReparsePoint) { throw 'Ссылка вместо tests.' }
$tests = Get-ChildItem -LiteralPath $testDir -File -Filter 'test_*.py' | Select-Object -ExpandProperty Name
if (Compare-Object -ReferenceObject ($manifest.tests.Split(' ')) -DifferenceObject @($tests)) {
    throw 'Обновите список tests в tools/Check-Clean.ps1 после проверки новых файлов.'
}
function Copy-CheckedSource([string]$folder, [string]$name) {
    $parent = $source
    foreach ($segment in $folder.Split('/')) {
        $parent = Join-Path $parent $segment
        if ([IO.File]::GetAttributes($parent) -band [IO.FileAttributes]::ReparsePoint) {
            throw "В пути есть ссылка. Остановлено на $folder."
        }
    }
    $origin = Join-Path $parent $name
    if ([IO.File]::GetAttributes($origin) -band [IO.FileAttributes]::ReparsePoint) {
        throw "Копирование ссылок запрещено. Остановлено на $name."
    }
    $directory = Join-Path $copy $folder
    [void][IO.Directory]::CreateDirectory($directory)
    [IO.File]::Copy($origin, (Join-Path $directory $name))
}

function Invoke-IsolatedCheck([string[]]$Arguments) {
    $spec = [Diagnostics.ProcessStartInfo]::new((Join-Path $PSHOME 'pwsh.exe'))
    $spec.WorkingDirectory = $copy
    $spec.UseShellExecute = $false
    $spec.CreateNoWindow = $true
    $spec.RedirectStandardOutput = $true
    $spec.RedirectStandardError = $true
    $spec.StandardOutputEncoding = [Text.Encoding]::UTF8
    $spec.StandardErrorEncoding = [Text.Encoding]::UTF8
    $spec.Environment.Clear()
    foreach ($name in 'SystemRoot','windir','ComSpec','PATHEXT','ProgramFiles','ProgramFiles(x86)',
                        'CommonProgramFiles','ProgramData','PROCESSOR_ARCHITECTURE','NUMBER_OF_PROCESSORS') {
        if ($value = [Environment]::GetEnvironmentVariable($name)) { $spec.Environment[$name] = $value }
    }
    $spec.Environment['PATH'] = ($bins | Select-Object -Unique) -join ';'
    $spec.Environment['TEMP'] = $scratch
    $spec.Environment['TMP'] = $scratch
    $spec.Environment['USERPROFILE'] = $profileDir
    $spec.Environment['HOME'] = $profileDir
    $spec.Environment['LOCALAPPDATA'] = Join-Path $profileDir 'Local'
    $spec.Environment['APPDATA'] = Join-Path $profileDir 'Roaming'
    $spec.Environment['PIP_CONFIG_FILE'] = 'NUL'
    $spec.Environment['PIP_DISABLE_PIP_VERSION_CHECK'] = '1'
    $spec.Environment['PIP_ONLY_BINARY'] = ':all:'
    $spec.Environment['PYTHONNOUSERSITE'] = '1'
    $spec.Environment['PYTHONUTF8'] = '1'
    $spec.Environment['NPM_CONFIG_REGISTRY'] = 'https://registry.npmjs.org/'
    $spec.Environment['NPM_CONFIG_CACHE'] = Join-Path $scratch 'npm-cache'
    $spec.Environment['NPM_CONFIG_USERCONFIG'] = Join-Path $profileDir 'npmrc'
    $spec.Environment['NPM_CONFIG_GLOBALCONFIG'] = Join-Path $profileDir 'npmrc-global'
    $spec.Environment['POWERSHELL_TELEMETRY_OPTOUT'] = '1'
    foreach ($arg in @('-NoLogo','-NoProfile','-NonInteractive') + $Arguments) { $spec.ArgumentList.Add($arg) }
    $process = [Diagnostics.Process]::Start($spec)
    try {
        $errors = $process.StandardError.ReadToEndAsync()
        while ($null -ne ($line = $process.StandardOutput.ReadLine())) { Write-Output $line }
        $process.WaitForExit()
        $diagnostics = $errors.GetAwaiter().GetResult()
        if ($diagnostics) { Write-Output $diagnostics.TrimEnd() }
        if ($process.ExitCode) { throw "Ошибка изолированной проверки. Код $($process.ExitCode)." }
    } finally { $process.Dispose() }
}

$temp = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$tag = 'sverka-clean-' + [Guid]::NewGuid().ToString('N')
$base = Join-Path $temp $tag
$copy = Join-Path $base 'project'
$scratch = Join-Path $base 'temp'
$profileDir = Join-Path $base 'profile'
$watch = [Diagnostics.Stopwatch]::StartNew()
[void](New-Item -Path $base -ItemType Directory)
try {
    foreach ($path in $copy, $scratch, "$profileDir\Local", "$profileDir\Roaming") {
        [void][IO.Directory]::CreateDirectory($path)
    }
    foreach ($folder in $manifest.Keys) {
        foreach ($name in $manifest[$folder].Split(' ')) { Copy-CheckedSource $folder $name }
    }
    if ((Get-FileHash -LiteralPath "$copy\docs\preview\24-U.pdf").Hash -ne
            '3D6C9DD6E2C310A5472C396F32BCF6DF8F9957435915D3A80D551015D57D76D0') {
        throw 'Вместо эталонного PDF обнаружен другой файл.'
    }
    foreach ($line in Get-Content -LiteralPath "$copy\requirements.txt") {
        if ($line -notmatch '^[\w.-]+==[0-9.]+(?:; sys_platform == "win32")?$') { throw 'Проверьте requirements.txt.' }
    }
    $lock = Get-Content -LiteralPath "$copy\frontend\package-lock.json" -Raw | ConvertFrom-Json -AsHashtable
    foreach ($item in $lock.packages.Keys) {
        if ($item -and $lock.packages[$item].resolved -notmatch '^https://registry\.npmjs\.org/') {
            throw "Неожиданный источник зависимости $item."
        }
    }
    Write-Output 'Установка без моделей в чистой копии'
    Invoke-IsolatedCheck @('-File', '.\Setup.ps1', '-WithoutModel')
    $smoke = @'
import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from review.server import create_app
from review import llm, disputa
assert not llm.available() and not disputa.available()
assert not any(Path(name).exists() for name in ('models', 'instance', 'node_modules', '.env'))
assert not any(k.upper().endswith(('_TOKEN', '_KEY', '_SECRET')) for k in os.environ)
with TemporaryDirectory() as folder:
    client = create_app(Path(folder) / 'qa.sqlite3').test_client()
    assert client.get('/').status_code == 200
    assert client.get('/api/status').json['model'] is False
    user = dict(email='demo@example.test', name='Сотрудник', password=token_urlsafe(16))
    assert client.post('/api/auth/register', json=user).status_code == 201
    assert client.get('/api/disputa').json['configured'] is False
    assert client.get('/api/reports').json == []
    assert client.get('/api/evaluation?set=current').json['complete']
    assert set(client.get('/api/evaluation?set=study').json['series']) == {'y', 'z'}
    sample = client.get('/api/examples').json[0]
    for mode, actual in (('rules', 'rules'), ('llm', 'fallback')):
        response = client.post('/api/reports', json=dict(inputs=sample, mode=mode))
        assert response.status_code == 201
        report = response.json
        assert report['mode'] == actual and report['decision'] == 'pending'
        assert actual == 'rules' or report['warning']
        assert {f['code'] for f in report['findings']} == {'payment','act','price_change'}
        pdf = client.get('/api/reports/' + report['id'] + '/export/pdf')
        assert pdf.status_code == 200 and pdf.data.startswith(b'%PDF')
print('Чистая установка подтверждена. Проверка без модели, резерв и экспорт PDF работают.')
'@
    [IO.File]::WriteAllText("$copy\check_run.py", $smoke)
    Invoke-IsolatedCheck @('-Command', @'
$ErrorActionPreference = 'Stop'
& .\.venv\Scripts\python.exe -X utf8 -m pip check
if ($LASTEXITCODE) { exit 1 }
& .\.venv\Scripts\python.exe -X utf8 check_run.py
exit $LASTEXITCODE
'@)
} finally {
    $resolved = (Resolve-Path -LiteralPath $base).ProviderPath
    if ($resolved -ne [IO.Path]::GetFullPath((Join-Path $temp $tag)) -or
        (Get-Item -LiteralPath $base -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Временная папка изменилась. Автоматическое удаление отключено.'
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
Write-Output "Временная копия удалена. Прошло $([int]$watch.Elapsed.TotalSeconds) с."
