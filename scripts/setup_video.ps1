param([switch]$EnvironmentOnly)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$basePython = Join-Path $projectRoot '.venv/Scripts/python.exe'
$videoPython = Join-Path $projectRoot '.venv-video/Scripts/python.exe'
$readyMarker = Join-Path $projectRoot '.venv-video/manxiang-video-ready.json'
$requirements = Join-Path $projectRoot 'backend/requirements-video.txt'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$installTemp = Join-Path ([IO.Path]::GetTempPath()) ('manxiang-video-pip-' + [Guid]::NewGuid())
[IO.Directory]::CreateDirectory($installTemp) > $null
$previousTemp = $env:TEMP
$previousTmp = $env:TMP
Push-Location $projectRoot
try {
    if (-not (Test-Path -LiteralPath $basePython)) {
        throw '请先运行 start.cmd，创建普通运行环境后再安装视频功能。'
    }
    if (-not (Test-Path -LiteralPath $videoPython)) {
        & $basePython -m venv .venv-video
        if ($LASTEXITCODE -ne 0) { throw '创建独立视频环境失败。' }
    }
    $env:TEMP = $installTemp
    $env:TMP = $installTemp
    $requirementsHash = (Get-FileHash -LiteralPath $requirements -Algorithm SHA256).Hash.ToLowerInvariant()
    $installedHash = ''
    if (Test-Path -LiteralPath $readyMarker) {
        try { $installedHash = (Get-Content -LiteralPath $readyMarker -Raw | ConvertFrom-Json).requirements_sha256 }
        catch { $installedHash = '' }
    }
    if ($installedHash -ne $requirementsHash) {
        & $videoPython -m pip install --no-cache-dir --no-compile -r $requirements
        if ($LASTEXITCODE -ne 0) { throw '视频依赖安装失败，请检查网络后重新运行。' }
    }
    if (-not $EnvironmentOnly) {
        & $basePython -B scripts/video_assets.py
        if ($LASTEXITCODE -ne 0) { throw '视频资源准备失败；已有模型文件已保留。' }
    }
    @'
import hashlib
import json
import sys
from pathlib import Path
import cv2
import imageio_ffmpeg
import numpy
import onnxruntime
import scipy
import torch
import yaml
from rich.console import Console
root = Path.cwd()
ffmpeg = Path(imageio_ffmpeg.get_ffmpeg_exe())
if not ffmpeg.is_file():
    raise RuntimeError('FFmpeg unavailable')
marker = {
    'version': '1.0.0',
    'ready': True,
    'requirements_sha256': hashlib.sha256((root / 'backend/requirements-video.txt').read_bytes()).hexdigest(),
    'manifest_sha256': hashlib.sha256((root / 'backend/models/video-manifest.json').read_bytes()).hexdigest(),
    'python_version': sys.version.split()[0],
    'torch_version': torch.__version__,
    'cuda_available': torch.cuda.is_available(),
}
(root / '.venv-video/manxiang-video-ready.json').write_text(json.dumps(marker, indent=2) + '\n', 'utf-8')
print('视频环境已校验。CUDA 可用：' + str(marker['cuda_available']))
'@ | & $videoPython -B -
    if ($LASTEXITCODE -ne 0) { throw '视频环境校验失败。' }
    Write-Host '视频功能准备完成。关闭旧服务后重新运行 start.cmd。'
} finally {
    $env:TEMP = $previousTemp
    $env:TMP = $previousTmp
    Pop-Location
    $resolvedInstallTemp = [IO.Path]::GetFullPath($installTemp)
    $resolvedTempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if ($resolvedInstallTemp.StartsWith($resolvedTempRoot, [StringComparison]::OrdinalIgnoreCase) -and
        (Split-Path $resolvedInstallTemp -Leaf).StartsWith('manxiang-video-pip-')) {
        Remove-Item -LiteralPath $resolvedInstallTemp -Recurse -Force -ErrorAction SilentlyContinue
    }
}
