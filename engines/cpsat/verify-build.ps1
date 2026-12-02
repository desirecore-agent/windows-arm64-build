param(
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$WorkDir,
    [Parameter(Mandatory)][string]$ArtifactDir
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$python = (Resolve-Path -LiteralPath $Python).Path
$work = (New-Item -Path $WorkDir -ItemType Directory).FullName
$artifact = (Resolve-Path -LiteralPath $ArtifactDir).Path
$wheel = Join-Path $artifact 'ortools-9.15.6755-cp313-cp313-win_arm64.whl'

# 验收时预取固定版本依赖，新环境只从本地目录安装。
$closure = (New-Item -Path (Join-Path $work 'wheelhouse') -ItemType Directory).FullName
& $python -m pip download --disable-pip-version-check --only-binary=:all: --no-deps -d $closure -r (Join-Path $PSScriptRoot 'requirements-runtime.txt')
$venv = Join-Path $work 'test-venv'
& $python -m venv $venv
$testPython = Join-Path $venv 'Scripts/python.exe'
& $testPython -m pip install --disable-pip-version-check --no-index --find-links $closure $wheel
& $testPython -m pip check
& $testPython -I (Join-Path $PSScriptRoot 'verify.py') $wheel (Join-Path $artifact 'verification.json')

Get-Content -LiteralPath (Join-Path $artifact 'verification.json')
