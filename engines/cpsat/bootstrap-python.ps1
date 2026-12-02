param([Parameter(Mandatory)][string]$Directory)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$target = (New-Item -Path $Directory -ItemType Directory).FullName
$url = 'https://github.com/astral-sh/python-build-standalone/releases/download/20251014/cpython-3.13.9%2B20251014-aarch64-pc-windows-msvc-install_only_stripped.tar.gz'
$sha256 = '419cce7a099d21389fca32a9fd4f7364fc61b91a760369c803de57c6ee1ddb99'
$archive = Join-Path $target 'python.tar.gz'

# 固定与随包运行时匹配的独立归档，避免降级安装时与镜像中的 Python 冲突。
& curl.exe --fail --silent --show-error --location --retry 3 --output $archive $url
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $sha256) {
    throw 'CPython ARM64 归档摘要不符'
}
& tar.exe -xzf $archive -C $target
$runtime = Join-Path $target 'python'
$python = Join-Path $runtime 'python.exe'
& $python -c 'import sys, sysconfig; assert sys.version_info[:3] == (3, 13, 9); assert sysconfig.get_platform() == "win-arm64"; print(sys.version, sysconfig.get_platform())'
foreach ($path in @('include/Python.h', 'libs/python313.lib')) {
    if (-not (Test-Path -LiteralPath (Join-Path $runtime $path) -PathType Leaf)) {
        throw "CPython 归档缺少编译输入 $path"
    }
}
$runtime, (Join-Path $runtime 'Scripts') | Add-Content -LiteralPath $env:GITHUB_PATH -Encoding utf8
