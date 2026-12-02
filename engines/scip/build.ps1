param(
    [Parameter(Mandatory)][string]$BuildRoot,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$PSNativeCommandUseErrorActionPreference = $true
Set-StrictMode -Version Latest

if (-not $IsWindows -or [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -ne 'Arm64') {
    throw '构建及验收必须在 Windows ARM64 原生系统上运行'
}
$checkPython = "import sys, sysconfig; assert sys.version_info[:3] == (3, 13, 9); assert sysconfig.get_platform() == 'win-arm64'"
python -c $checkPython
python --version

$versions = [ordered]@{
    scip = [ordered]@{ repo = 'scipopt/scip'; tag = 'v10.0.2'; commit = 'b8eaf989f9168f966a471b2039ffb75d925d5202' }
    soplex = [ordered]@{ repo = 'scipopt/soplex'; tag = 'v8.0.2'; commit = 'cfadddc47e142fb21e040ff9dc564cbe2e8e3801' }
    pyscipopt = [ordered]@{ repo = 'scipopt/PySCIPOpt'; tag = 'v6.2.1'; commit = '6ff33812155e6592e0a681b6a1967322428ac2db' }
}
$build = (New-Item -ItemType Directory -Path $BuildRoot).FullName
$publish = (New-Item -ItemType Directory -Path $Output).FullName
$prefix = Join-Path $build 'prefix'
$licenses = (New-Item -ItemType Directory -Path (Join-Path $publish 'licenses')).FullName
$patch = Join-Path $PSScriptRoot 'scip-windows-arm64.patch'

foreach ($name in $versions.Keys) {
    $pin = $versions[$name]
    $path = (New-Item -ItemType Directory -Path (Join-Path $build $name)).FullName
    git -C $path init --quiet
    git -C $path config core.longpaths true
    git -C $path config core.autocrlf false
    git -C $path fetch --no-tags --depth 1 "https://github.com/$($pin.repo).git" $pin.commit
    git -C $path checkout --quiet --detach FETCH_HEAD
    if ((git -C $path rev-parse HEAD) -cne $pin.commit) { throw "上游源码版本错误 $name" }
    Copy-Item (Join-Path $path 'LICENSE') (Join-Path $licenses "$name-LICENSE.txt")
}

$scip = Join-Path $build 'scip'
$soplex = Join-Path $build 'soplex'
$pyscipopt = Join-Path $build 'pyscipopt'
# 仅替换固定源码的唯一卫语句。用文本锚点适配 checkout 的 CRLF 差异。
$changes = @(Get-Content -LiteralPath $patch | Where-Object { $_ -match '^[+-]#elif ' })
if ($changes.Count -ne 2 -or -not $changes[0].StartsWith('-') -or -not $changes[1].StartsWith('+')) {
    throw 'ARM64 补丁不是预期的单行修改'
}
$before = $changes[0].Substring(1)
$after = $changes[1].Substring(1)
$intervalSource = Join-Path $scip 'src/scip/intervalarith.c'
$sourceText = [IO.File]::ReadAllText($intervalSource)
if ([Regex]::Matches($sourceText, [Regex]::Escape($before)).Count -ne 1) {
    throw '固定 SCIP 源码缺少唯一的 ARM64 补丁锚点'
}
[IO.File]::WriteAllText($intervalSource, $sourceText.Replace($before, $after), [Text.UTF8Encoding]::new($false))
Copy-Item $patch $publish
Copy-Item (Join-Path $PSScriptRoot 'NOTICE.md') $publish
Copy-Item (Join-Path $PSScriptRoot 'runtime-deps.txt') $publish
Copy-Item (Join-Path $PSScriptRoot 'build-tools.txt') $publish

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vsVersion = & $vswhere -latest -products '*' -property installationVersion
$majorVersion = ($vsVersion -split '\.')[0]
$generator = switch ($majorVersion) {
    '17' { 'Visual Studio 17 2022' }
    '18' { 'Visual Studio 18 2026' }
    default { throw "没有经过适配的 MSVC 版本 $vsVersion" }
}
$cmakeVersion = (cmake --version)[0]
$common = @('-G', $generator, '-A', 'ARM64', '-DCMAKE_CONFIGURATION_TYPES=Release', "-DCMAKE_INSTALL_PREFIX=$prefix", '-DCMAKE_POLICY_VERSION_MINIMUM=3.5')
$spxFlags = @('-DZLIB=OFF', '-DGMP=OFF', '-DMPFR=OFF', '-DBOOST=OFF', '-DPAPILO=OFF', '-DMT=ON')
$scipFlags = @('-DSHARED=ON', '-DAUTOBUILD=OFF', '-DLPS=spx', '-DLPSEXACT=none', '-DEXACTSOLVE=OFF', '-DZLIB=OFF', '-DREADLINE=OFF', '-DGMP=OFF', '-DMPFR=OFF', '-DPAPILO=OFF', '-DZIMPL=OFF', '-DAMPL=OFF', '-DIPOPT=OFF', '-DSYM=none', '-DMT=ON')

$spxBuild = Join-Path $build 'sb'
cmake -S $soplex -B $spxBuild @common @spxFlags
cmake --build $spxBuild --config Release --parallel 4
cmake --install $spxBuild --config Release

$scipBuild = Join-Path $build 'cb'
cmake -S $scip -B $scipBuild @common @scipFlags "-DCMAKE_PREFIX_PATH=$prefix"
cmake --build $scipBuild --config Release --parallel 4
cmake --install $scipBuild --config Release

$upstreamLicenses = Join-Path $prefix 'share/licenses'
if (Test-Path $upstreamLicenses) { Copy-Item -LiteralPath $upstreamLicenses -Destination (Join-Path $licenses 'installed') -Recurse }
$additionalNotices = @(
    'scip/NOTICE', 'scip/src/cppad/README', 'scip/src/cppad/README.md', 'scip/src/cppad/COPYING',
    'scip/src/cppad/LICENSE', 'scip/src/cppad/LICENSE.txt', 'soplex/NOTICE', 'pyscipopt/NOTICE'
)
foreach ($name in $additionalNotices) {
    $source = Join-Path $build $name
    if (Test-Path -LiteralPath $source -PathType Leaf) {
        Copy-Item -LiteralPath $source -Destination (Join-Path $licenses ($name.Replace('/', '-')))
    }
}

$tools = Join-Path $build 'tools'
python -m venv $tools
$toolPython = Join-Path $tools 'Scripts/python.exe'
& $toolPython -m pip install --disable-pip-version-check --only-binary=:all: --require-hashes -r (Join-Path $PSScriptRoot 'build-tools.txt')
$wheelPath = (New-Item -ItemType Directory -Path (Join-Path $build 'w')).FullName
$env:SCIPOPTDIR = $prefix
& $toolPython -m pip wheel --disable-pip-version-check --no-deps --no-build-isolation --wheel-dir $wheelPath $pyscipopt
$raw = @(Get-ChildItem -LiteralPath $wheelPath -Filter 'pyscipopt-*-win_arm64.whl')
if ($raw.Count -ne 1) { throw '未得到唯一 Windows ARM64 原生 wheel' }
& $toolPython -m delvewheel repair --add-path (Join-Path $prefix 'bin') --wheel-dir $publish $raw[0].FullName
Remove-Item Env:SCIPOPTDIR
$wheel = @(Get-ChildItem -LiteralPath $publish -Filter 'pyscipopt-6.2.1-cp313-cp313-win_arm64.whl')
if ($wheel.Count -ne 1) { throw '修复后的产物不是目标 CPython ABI 或架构' }

# 验收环境只使用校验过的 wheel 和干净 venv；构建目录里的 DLL 不能帮助加载。
$wheelHouse = (New-Item -ItemType Directory -Path (Join-Path $build 'r')).FullName
& $toolPython -m pip download --disable-pip-version-check --only-binary=:all: --require-hashes --dest $wheelHouse -r (Join-Path $PSScriptRoot 'runtime-deps.txt')
$venv = Join-Path $build 'verify'
python -m venv $venv
$runtime = Join-Path $venv 'Scripts/python.exe'
Push-Location $venv
try {
    & $runtime -I -m pip install --disable-pip-version-check --no-index --only-binary=:all: --find-links $wheelHouse $wheel[0].FullName
    & $runtime -I -m pip check
    & $runtime -I (Join-Path $PSScriptRoot 'probe.py') $wheel[0].FullName (Join-Path $publish 'verification.json')
} finally {
    Pop-Location
}
$receipt = [ordered]@{
    schema_version = 1
    target = 'windows-arm64'
    abi = 'cp313'
    python = '3.13.9'
    python_archive_sha256 = $env:SCIP_PYTHON_SHA256
    source = $versions
    msvc = $vsVersion
    cmake = $cmakeVersion
    soplex_options = $spxFlags
    scip_options = $scipFlags
    patches = @([ordered]@{
        file = (Split-Path -Leaf $patch)
        sha256 = (Get-FileHash $patch -Algorithm SHA256).Hash.ToLowerInvariant()
        reference = 'https://github.com/google/or-tools/pull/5384'
    })
    wheel = [ordered]@{
        file = $wheel[0].Name
        size = $wheel[0].Length
        sha256 = (Get-FileHash $wheel[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    github_run_id = $env:GITHUB_RUN_ID
    build_commit = $env:GITHUB_SHA
}
$receipt | ConvertTo-Json -Depth 12 | Set-Content -Encoding utf8 (Join-Path $publish 'provenance.json')
