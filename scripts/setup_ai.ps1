param([switch]$EnvironmentOnly, [ValidateSet('all','advanced','restoration')][string]$Group = 'all')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$basePython = Join-Path $projectRoot '.venv/Scripts/python.exe'
$aiPython = Join-Path $projectRoot '.venv-ai/Scripts/python.exe'
$requirementsStamp = Join-Path $projectRoot '.venv-ai/manxiang-requirements.sha256'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$installTemp = Join-Path ([IO.Path]::GetTempPath()) ('manxiang-ai-install-' + [Guid]::NewGuid())
[IO.Directory]::CreateDirectory($installTemp) > $null
$originalTemp = $env:TEMP
$originalTmp = $env:TMP
Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath $aiPython)) {
        & $basePython -m venv .venv-ai
        if ($LASTEXITCODE -ne 0) { throw '创建独立 AI 环境失败。' }
    }
    $env:TEMP = $installTemp
    $env:TMP = $installTemp
    $currentHash = (Get-FileHash -LiteralPath 'backend/requirements-ai.txt' -Algorithm SHA256).Hash
    $installedHash = if (Test-Path -LiteralPath $requirementsStamp) { (Get-Content -LiteralPath $requirementsStamp -Raw).Trim() } else { '' }
    if ($installedHash -ne $currentHash) {
        & $aiPython -m pip install --no-cache-dir --no-compile -r backend/requirements-ai.txt
        if ($LASTEXITCODE -ne 0) { throw 'AI 依赖安装失败，请检查网络后重试。' }
        Set-Content -LiteralPath $requirementsStamp -Value $currentHash -Encoding ascii
    }
    if (-not $EnvironmentOnly) {
        $groups = if ($Group -eq 'all') { @('advanced','restoration') } else { @($Group) }
        foreach ($modelGroup in $groups) {
            & $basePython scripts/model_assets.py --group $modelGroup
            if ($LASTEXITCODE -ne 0) { throw 'AI 模型准备失败，请检查网络后重试。' }
        }
    }
    Write-Host 'AI 环境已就绪，关闭旧服务后重新运行 start.cmd。'
} finally {
    $env:TEMP = $originalTemp
    $env:TMP = $originalTmp
    Pop-Location
    $resolvedInstallTemp = [IO.Path]::GetFullPath($installTemp)
    $resolvedTempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($resolvedInstallTemp.StartsWith($resolvedTempRoot, [StringComparison]::OrdinalIgnoreCase) -and
        (Split-Path $resolvedInstallTemp -Leaf).StartsWith('manxiang-ai-install-')) {
        Remove-Item -LiteralPath $resolvedInstallTemp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
