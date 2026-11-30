param([int]$Port = 8000, [switch]$Rebuild)
$ErrorActionPreference = 'Stop'
# Use the built-in commands for this PowerShell version, even with an inherited module path.
Import-Module -Name (Join-Path $PSHOME 'Modules/Microsoft.PowerShell.Utility/Microsoft.PowerShell.Utility.psd1')
$projectRoot = Split-Path $PSScriptRoot -Parent
$pythonExe = Join-Path $projectRoot '.venv/Scripts/python.exe'
$requirementsStamp = Join-Path $projectRoot '.venv/manxiang-requirements.sha256'
$address = "http://127.0.0.1:$Port"
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath $pythonExe)) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw '创建环境失败，请安装 Python 3.12 或 3.13 并加入 PATH。' }
    }
    $currentHash = (Get-FileHash -LiteralPath 'backend/requirements.txt' -Algorithm SHA256).Hash
    $installedHash = if (Test-Path -LiteralPath $requirementsStamp) { (Get-Content -LiteralPath $requirementsStamp -Raw).Trim() } else { '' }
    if ($installedHash -ne $currentHash) {
        Write-Host '正在安装或更新项目运行依赖…'
        & $pythonExe -m pip install --no-cache-dir -r backend/requirements.txt
        if ($LASTEXITCODE -ne 0) { throw '安装后端依赖失败，请检查网络，然后重新运行。' }
        Set-Content -LiteralPath $requirementsStamp -Value $currentHash -Encoding ascii
    }
    if ($Rebuild -or -not (Test-Path -LiteralPath 'frontend/dist/index.html')) {
        Push-Location frontend
        try {
            npm ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw '安装前端失败，请安装 Node.js 22 LTS。' }
            npm run build
            if ($LASTEXITCODE -ne 0) { throw '前端构建失败。' }
        } finally { Pop-Location }
    }
    Push-Location backend
    try {
        $probe = [Net.Sockets.TcpClient]::new()
        try { $probe.Connect('127.0.0.1', $Port); $occupied = $true }
        catch [Net.Sockets.SocketException] { $occupied = $false }
        finally { $probe.Dispose() }
        if ($occupied) {
            $expected = & $pythonExe -c 'from app.config import Settings; print(Settings().instance_id)'
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            $conflict = "端口 $Port 已被占用。请关闭占用端口的程序，或用 start.cmd -Port 8001 尝试其他端口。"
            try {
                $running = Invoke-WebRequest "$address/api/health" -UseBasicParsing -TimeoutSec 3 -MaximumRedirection 0
            } catch { throw $conflict }
            if ($running.StatusCode -ne 200 -or (@($running.Headers['X-Manxiang-Instance'])[0] -cne $expected)) {
                throw $conflict
            }
            Write-Host "漫像交融已运行，正在打开 $address"
            Start-Process $address
            return
        }
        Write-Host "漫像交融工作台：$address"
        Write-Host '按 Ctrl+C 停止服务。默认仅本机访问，文件保留，删除需在工作台确认。'
        if ($env:MANXIANG_AUTO_CLEANUP -eq '1') { Write-Host '提示：MANXIANG_AUTO_CLEANUP=1 已启用自动删除到期文件。' }
        & $pythonExe -m app.models
        if ($LASTEXITCODE -ne 0) { throw '模型校验失败，请检查仓库根目录 models 下的模型文件；已有文件不会被自动删除。' }
        & $pythonExe -m app.cli --port $Port
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    finally { Pop-Location }
} finally { Pop-Location }
