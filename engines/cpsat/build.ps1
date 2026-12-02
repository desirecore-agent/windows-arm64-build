param(
    [Parameter(Mandatory)][string]$SourceDir,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$WorkDir,
    [Parameter(Mandatory)][string]$ArtifactDir
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$expectedCommit = '551ad10d94835c99e5e1e684500d3db398c0e345'
$source = (Resolve-Path -LiteralPath $SourceDir).Path
$work = (New-Item -Path $WorkDir -ItemType Directory).FullName
$artifact = (New-Item -Path $ArtifactDir -ItemType Directory).FullName
$python = (Resolve-Path -LiteralPath $Python).Path
$build = Join-Path $work 'build'

if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() -ne 'Arm64') {
    throw '要求 Windows ARM64 运行环境'
}
& $python -c 'import sys, sysconfig; assert sys.version_info[:3] == (3, 13, 9); assert sysconfig.get_platform() == "win-arm64"'
if ((& git -C $source rev-parse HEAD) -ne $expectedCommit -or (& git -C $source status --porcelain)) {
    throw 'OR-Tools 源码提交或工作区状态异常'
}
$swig = (Get-Command swig -CommandType Application | Select-Object -First 1).Source
& $swig -version
& cmake --version
$generator = 'Visual Studio 18 2026'

function Update-Source([string]$relativePath, [string]$old, [string]$new) {
    $path = Join-Path $source $relativePath
    $contents = [IO.File]::ReadAllText($path).Replace("`r`n", "`n")
    $old = $old.Replace("`r`n", "`n")
    $new = $new.Replace("`r`n", "`n")
    if ([regex]::Matches($contents, [regex]::Escape($old)).Count -ne 1) {
        throw "源码替换点数量异常 $relativePath"
    }
    [IO.File]::WriteAllText($path, $contents.Replace($old, $new))
}

# SWIG 只在构建时生成代码，直接用 ARM64 机器上的工具，免去上游的 HTTP 下载。
Update-Source 'cmake/dependencies/CMakeLists.txt' "if(WIN32`n   AND (BUILD_PYTHON" "if(WIN32`n   AND NOT SWIG_EXECUTABLE`n   AND (BUILD_PYTHON"
# 以提交固定上游源码中指向 master 的 BZip2，保留上游 CMake 补丁。
$before = @'
    GIT_TAG "master"
    # GIT_TAG "bzip2-1.0.8" # CMake support not available
    GIT_SHALLOW TRUE
'@
$after = @'
    GIT_TAG "66c46b8c9436613fd81bc5d03f63a61933a4dcc3"
'@
Update-Source 'cmake/dependencies/CMakeLists.txt' $before $after

# 关闭 MathOpt 时，只跳过复制命令不够，CMake 还会解析命令参数里的目标。
$optionalTargets = [ordered]@{
    math_opt_core_pybind11 = 'BUILD_MATH_OPT'
    math_opt_elemental_pybind11 = 'BUILD_MATH_OPT'
    math_opt_io_pybind11 = 'BUILD_MATH_OPT'
    status_py_extension_stub = 'BUILD_MATH_OPT'
    pdlp_pybind11 = 'USE_PDLP'
}
foreach ($entry in $optionalTargets.GetEnumerator()) {
    if ($entry.Value -eq 'BUILD_MATH_OPT') {
        $copyTarget = '$<TARGET_FILE:{0}>' -f $entry.Key
        Update-Source 'cmake/python.cmake' $copyTarget ('$<$<BOOL:${BUILD_MATH_OPT}>:' + $copyTarget + '>')
    }
    $wheelTarget = '''$<TARGET_FILE_NAME:{0}>''' -f $entry.Key
    $optionalWheelTarget = '$<$<BOOL:@{0}@>:{1}$<COMMA>>' -f $entry.Value, $wheelTarget
    Update-Source 'ortools/python/setup.py.in' ($wheelTarget + ',') $optionalWheelTarget
}

# v9.15 的 ModelBuilder 仍会无条件链接 Gurobi，按构建选项禁用这两处调用。
$optionalGurobiPatch = Join-Path $PSScriptRoot 'model-builder-disable-gurobi.patch'
& git -C $source apply --check $optionalGurobiPatch
& git -C $source apply $optionalGurobiPatch
$patchFile = Join-Path $artifact 'ortools-arm64.patch'
& git -C $source diff --binary "--output=$patchFile"

& $python -m pip install --disable-pip-version-check --only-binary=:all: 'mypy-protobuf==3.7.0' 'setuptools==80.9.0' 'wheel==0.45.1'
& $python -m pip install --disable-pip-version-check --only-binary=:all: -r (Join-Path $PSScriptRoot 'requirements-runtime.txt')
$env:OR_TOOLS_PATCH = '6755'
# 限制并发，避免重型 C++ 编译导致托管机器内存不足。
$env:_CL_ = '/MP2'

$config = @(
    '-S', $source, '-B', $build, '-G', $generator, '-A', 'ARM64',
    '-DCMAKE_CONFIGURATION_TYPES=Release', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5',
    '-DBUILD_PYTHON=ON', '-DBUILD_DEPS=ON', '-DBUILD_TESTING=OFF',
    '-DBUILD_EXAMPLES=OFF', '-DBUILD_SAMPLES=OFF', '-DBUILD_FLATZINC=OFF', '-DBUILD_MATH_OPT=OFF',
    '-DBUILD_VENV=OFF', '-DFETCH_PYTHON_DEPS=OFF', '-DGENERATE_PYTHON_STUB=OFF',
    # v9.15 的 Gurobi 适配器会链接已关闭的 MathOpt proto。
    '-DUSE_SCIP=OFF', '-DUSE_HIGHS=OFF', '-DUSE_COINOR=OFF', '-DUSE_PDLP=OFF', '-DUSE_GUROBI=OFF',
    "-DPython3_EXECUTABLE=$python", "-DSWIG_EXECUTABLE=$swig"
)
& cmake @config
& cmake --build $build --config Release --target python_package --parallel 2

$wheelName = 'ortools-9.15.6755-cp313-cp313-win_arm64.whl'
$wheel = Join-Path $build "python/dist/$wheelName"
if (-not (Test-Path -LiteralPath $wheel -PathType Leaf)) {
    Get-ChildItem (Join-Path $build 'python/dist')
    throw "缺少预期的 ARM64 wheel $wheelName"
}

# 验收时预取固定版本依赖，新环境只从本地目录安装。
$closure = (New-Item -Path (Join-Path $work 'wheelhouse') -ItemType Directory).FullName
& $python -m pip download --disable-pip-version-check --only-binary=:all: --no-deps -d $closure -r (Join-Path $PSScriptRoot 'requirements-runtime.txt')
$venv = Join-Path $work 'test-venv'
& $python -m venv $venv
$testPython = Join-Path $venv 'Scripts/python.exe'
& $testPython -m pip install --disable-pip-version-check --no-index --find-links $closure $wheel
& $testPython -m pip check
& $testPython -I (Join-Path $PSScriptRoot 'verify.py') $wheel (Join-Path $artifact 'verification.json')

Copy-Item -LiteralPath $wheel -Destination $artifact
$licenses = (New-Item -Path (Join-Path $artifact 'licenses') -ItemType Directory).FullName
$depReport = [ordered]@{}
$dependencies = [ordered]@{ 'or-tools' = $source }
Get-ChildItem (Join-Path $build '_deps') -Directory -Filter '*-src' | ForEach-Object {
    $dependencies[$_.Name -replace '-src$'] = $_.FullName
}
foreach ($entry in $dependencies.GetEnumerator()) {
    $depPath = $entry.Value
    $depName = $entry.Key
    $depReport[$depName] = [ordered]@{
        origin = & git -C $depPath remote get-url origin
        commit = & git -C $depPath rev-parse HEAD
    }
    $destination = (New-Item -Path (Join-Path $licenses $depName) -ItemType Directory).FullName
    Get-ChildItem -LiteralPath $depPath -File | Where-Object {
        $_.Name -match '^(LICENSE|NOTICE|COPYING|COPYRIGHT|AUTHORS)([._-].*)?$'
    } | Copy-Item -Destination $destination
}
$metadata = [ordered]@{
    buildRepositorySha = $env:GITHUB_SHA
    version = '9.15.6755'
    python = '3.13.9'
    platform = 'win_arm64'
    generator = $generator
    configuration = 'Release'
    cmakeFlags = $config[8..($config.Length - 3)]
    nativeSources = $depReport
    wheel = $wheelName
    sha256 = (Get-FileHash -LiteralPath $wheel -Algorithm SHA256).Hash.ToLowerInvariant()
    size = (Get-Item -LiteralPath $wheel).Length
}
$metadata | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $artifact 'artifact.json') -Encoding utf8
Get-Content -LiteralPath (Join-Path $artifact 'verification.json')
