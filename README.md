# Windows ARM64 打包验证工具

`arm64-package-check.exe` 检查 Windows 安装目录中的 EXE、DLL 或 NODE 文件是否为 ARM64 PE32+，并计算文件的 SHA-256。工具使用 Go 标准库，可在 Windows ARM64 上直接运行。

## 使用

从 Releases 下载 `arm64-package-check-windows-arm64.zip`，先按 `SHA256SUMS.txt` 校验 ZIP，再解包并运行。

```powershell
Get-FileHash -Algorithm SHA256 .\arm64-package-check-windows-arm64.zip
Expand-Archive .\arm64-package-check-windows-arm64.zip -DestinationPath .\check
.\check\arm64-package-check.exe --file .\install-dir\MyApp.exe --json
```

指定 `--sha256 <64 位小写十六进制摘要>` 会额外校验文件是否与受信清单一致。成功时 `--json` 输出文件基础名、`architecture` 和 `sha256`。退出码 1 表示校验或读取失败，2 表示参数错误，`--version` 查看工具版本。

检查安装器时，请将 `--file` 指向解包或安装后的应用主程序。NSIS 引导程序的 PE 架构可能与安装目录内的应用架构不同。应用启动、签名和功能可用性需要在发布流程中另行核验。

## 构建和发布

```sh
go test ./...
GOOS=windows GOARCH=arm64 CGO_ENABLED=0 go build -trimpath -o arm64-package-check.exe .
```

GitHub Actions 在原生 Windows ARM64 上测试、打包，然后解压并实际运行 ZIP 中的程序。推送 `vX.Y.Z` tag 后，Release 发布已验过的 ZIP 及 SHA-256 清单。

## Windows ARM64 原生求解器

`engines/` 下的独立流水线使用 GitHub 原生 Windows ARM64 runner 构建 PySCIPOpt 和 OR-Tools CP-SAT。产物是 CPython 3.13 的 `win_arm64` wheel。联合验收使用固定的 CPython 3.13.9、13 个锁定依赖、全新虚拟环境和离线安装，逐个读取 PE 架构，并实际运行线性规划、整数规划、二次约束、不可行诊断和 CP-SAT 全局约束。

独立构建的 wheel 使用随附的上游许可和可复查的源码来源。发布清单记录资产大小、SHA-256、构建 run ID 和原生求解回执。运行成功的离线验收是发布前提。

对已下载的离线包，在 Windows ARM64 的 CPython 3.13.9 新虚拟环境中安装全部 wheel。

```powershell
$wheels = @(Get-ChildItem .\wheels -Filter '*.whl' | ForEach-Object FullName)
python -I -m pip --isolated install --no-index --no-deps @wheels
python -I -m pip check
python -I .\audit_wheels.py native
```
