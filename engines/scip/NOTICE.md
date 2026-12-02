# Windows ARM64 上的 SCIP

本构建使用 CPython 3.13.9、PySCIPOpt 6.2.1、SCIP 10.0.2 与 SoPlex 8.0.2。SoPlex 静态链接进 SCIP，SCIP DLL 随 PySCIPOpt wheel 分发。NumPy 2.5.2 是独立运行依赖，使用其上游 Windows ARM64 wheel。

- SCIP 10.0.2，Apache-2.0，包含 tclique 与 CppAD 等上游组件。许可随构建物附带。 [SCIP 固定源码](https://github.com/scipopt/scip/tree/b8eaf989f9168f966a471b2039ffb75d925d5202)
- SoPlex 8.0.2，Apache-2.0，包含 fmt 和 zstr 的上游许可。 [SoPlex 固定源码](https://github.com/scipopt/soplex/tree/cfadddc47e142fb21e040ff9dc564cbe2e8e3801)
- PySCIPOpt 6.2.1，MIT。 [PySCIPOpt 固定源码](https://github.com/scipopt/PySCIPOpt/tree/6ff33812155e6592e0a681b6a1967322428ac2db)

本构建补丁让 ARM 系 Microsoft 编译器选用 SCIP 既有的可移植浮点取负路径，保留定向舍入。移植来源参见 [OR-Tools 上游适配提案](https://github.com/google/or-tools/pull/5384/files)。最终 wheel 的架构、数值行为与 IIS 结果以 `verification.json` 为准。

为限制安装依赖，本发行构建关闭 GMP/MPFR 精确有理数模式、附加预求解器 PaPILO、Ipopt、ZIMPL、AMPL 和额外的对称性模块。默认的线性松弛仍由 SoPlex 提供。构建开关见 `provenance.json`。
