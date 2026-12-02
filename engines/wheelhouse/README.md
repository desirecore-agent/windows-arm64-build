# Windows ARM64 原生求解器离线包

`wheels/` 包含两个求解器及其锁定依赖。环境为 Windows ARM64 和 CPython 3.13.9。包中的原生组件已核对为 ARM64 PE32+。构建来源、许可、补丁和引擎验证记录在 `sources/`，联合验收结果在 `NATIVE-SMOKE.json`。

在解包目录使用原生 ARM64 Python 创建干净环境并离线安装。

```powershell
python -I -m venv .venv
$python = '.\.venv\Scripts\python.exe'
$wheels = @(Get-ChildItem -LiteralPath '.\wheels' -Filter '*.whl' | ForEach-Object FullName)
& $python -I -m pip --isolated install --no-index --no-deps @wheels
& $python -I -m pip check
& $python -I .\audit_wheels.py native
```

从其他应用随包分发时，保留 wheel 的原始字节及第三方许可，并按 `WHEELHOUSE.json` 分别核对大小和 SHA-256。
