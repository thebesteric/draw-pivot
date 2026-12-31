# 第三方运行依赖

## LibreDWG 0.15

后端用 `dwg2dxf` 预览 DWG，测试数据生成器用 `dxf2dwg` 从 DXF 生成样例。下表的目录均相对于 `libs/libredwg/`。Git 保存 [LibreDWG 0.15 发布包](https://github.com/LibreDWG/libredwg/releases/tag/0.15) 中的 Windows 运行文件和原始源码归档。可查阅[上游说明](libredwg/windows-x64/README.txt)和[许可文本](licenses/)。

| 系统 | 目录 | 获取方式 |
| --- | --- | --- |
| Windows x64 | `windows-x64/` | 随仓库提供两个 EXE、两个 DLL 及说明 |
| macOS Apple Silicon | `macos-arm64/` | 使用本机编译器构建 |
| macOS Intel | `macos-x64/` | 使用本机编译器构建 |
| Linux x86_64 | `linux-x64/` | 使用本机编译器构建 |
| Linux ARM64 | `linux-arm64/` | 使用本机编译器构建 |

### 首次部署与检查

在仓库根目录使用 Python 3.13 或更高版本执行以下命令。脚本仅使用标准库，不读取数据库、登录密钥和 `.env`，也不会访问网络。

```sh
python3 -m scripts.install_libredwg
```

- Windows 可将 `python3` 换成 `python`。已配置 uv 的项目可使用 `uv run --locked python -m scripts.install_libredwg`。
- macOS 可用 `xcode-select --install` 安装命令行开发工具，再用 `brew install pkgconf` 提供 `pkg-config`。
- Debian 或 Ubuntu 可用 `sudo apt install build-essential pkg-config` 准备构建环境。

在 macOS 和 Linux 上，脚本校验 `libredwg-0.15.tar.xz` 的 SHA-256，解包并静态链接 LibreDWG，再将两个工具复制到独立位置验证。检查通过后会将程序放入对应的平台目录。不要把生成的文件复制到另一种架构的机器。再次运行只检查本机目录里的版本和 DWG → DXF → DWG 转换。需要重建时，先将现有平台目录移到备份位置。Windows 缺失文件可运行 [PowerShell 恢复脚本](../scripts/install-libredwg.ps1) 从官方发布包补齐。

### 使用系统工具

已有系统安装时可以跳过本机构建。macOS 也可以通过 [Homebrew](https://formulae.brew.sh/formula/libredwg) 安装，执行 `brew install libredwg`。使用 `command -v dwg2dxf` 和 `command -v dxf2dwg` 确认路径。后端使用的账号需要有执行权限。

程序按显式配置、平台目录、PATH 的顺序查找。需要指定其他版本时，将实际路径填入根目录 `.env` 的 `CAD_DWG2DXF_PATH` 和 `CAD_DXF2DWG_PATH`，相对路径从仓库根目录解析。显式指定的文件不可用时直接报错。只做预览时无需提供 `dxf2dwg`。

### 版本维护

升级时同步更新源码归档、两个安装脚本的版本与校验值、Windows 程序及 DLL、许可说明和 Git 忽略规则。[跨平台验证工作流](../.github/workflows/libredwg.yml) 支持手动触发，在各平台连续执行两次安装检查，分别验证首次安装和复用。
