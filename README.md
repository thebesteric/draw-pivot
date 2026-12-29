# Draw Pivot

室内施工图绘制的第一条本地流程。Python 校验毫米制绘图计划并计算坐标，AutoCAD 插件在工作副本上生成闭合墙体多段线和原生对齐标注。项目不依赖 COM。

## 目录与启动

| 目录 | 内容 |
|---|---|
| `backend/` | FastAPI 服务和绘图 CLI |
| `backend/connector/`、`backend/shared/` | 本地连接器、绘图模型和通信协议 |
| `backend/plugins/`、`backend/tests/` | C# 与 AutoLISP 插件、自动化测试 |
| `frontend/` | Vue 3、TypeScript 和 Vite，页面组件在 `src/components/`，接口调用在 `src/api.ts` |
| `examples/`、`docs/` | 示例数据和技术方案 |

从项目根目录执行以下命令。Python 使用 3.13 和 uv，前端构建使用 Node.js 24 和 npm。Python 依赖和测试配置统一放在根目录的 `pyproject.toml` 中。后端和本地连接器共用根目录的 `uv.lock` 和 `.venv`。

```sh
uv sync --frozen
npm --prefix frontend ci
npm --prefix frontend run build
uv run --frozen python -m backend.server
```

FastAPI 在 [本地工作区](http://127.0.0.1:8765) 提供 `frontend/dist/` 中的构建结果。开发 Vue 页面时，保持后端运行，在另一个终端执行 `npm --prefix frontend run dev`。访问 Vite 输出的地址，默认是 [开发工作台](http://127.0.0.1:5173)。Vite 将 `/api` 的 HTTP 和 WebSocket 请求转发到 8765 端口。单独使用连接器或绘图 CLI 时无需安装 Node.js。

## Web 工作区与本地连接器

首版提供单工作区的设备配对、CAD 环境检测、任务排队、文件回传和结果下载。Web 服务与 Connector 是两个进程，可以在同一台电脑上试运行。以下命令均在项目根目录执行，使用 Python 3.13 和 uv。

1. 按上面的步骤启动本地工作区，打开 [本地工作区](http://127.0.0.1:8765)，输入终端显示的临时工作区密钥。服务重启会生成新的登录密钥，已配对的设备继续有效。也可通过 `DRAW_PIVOT_KEY` 配置自己的随机密钥，至少 24 个字符。
2. 点击「配对设备」。在 CAD 工作站的另一个终端运行 `uv run --frozen python -m backend.connector pair`，按提示输入五分钟内有效的一次性配对码。设备令牌保存在系统凭据库，无需把工作区密钥交给连接器。
3. 用 `uv run --frozen python -m backend.connector run` 启动连接器并保持运行。可单独运行 `uv run --frozen python -m backend.connector detect` 检查平台、默认安装目录、CAD 进程和 Windows 插件近期心跳。自定义安装路径可能未被检测到。连接器在线与 CAD 就绪分开显示。
4. 在网页选择设备、独立的毫米制空白 DWG 和 [示例计划](examples/room.json)，提交一次即可。请勿同时使用下方独立 CLI 提交同一任务。
5. Windows 使用下文的 `NETLOAD` 和 `DPSTART` 开启自动绘制。macOS 使用 `APPLOAD` 加载 LSP，按网页或本地日志提示打开 `~/.drawpivot/connector/jobs` 下的工作副本，运行 `DPDRAW`，复核并 `QSAVE` 后执行 `DPSEND` 才会回传。放弃时使用 `DPREJECT`。上述两个确认命令仅对 Connector 工作副本生效。
6. 在绘图记录中下载已完成的 DWG。连续提交时同一工作站按顺序处理，等待 CAD 或人工确认会暂停后续任务。断线或重启后，使用同一凭据重新运行连接器即可继续检查原任务。

**数据位置与边界**　服务端的设备、任务、原图和结果保存在 `~/.drawpivot/server`，本地任务映射与轮转日志位于 `~/.drawpivot/connector`。Windows 工作副本进入现有插件队列。首版不自动清理历史图纸。解绑会禁止后续访问，无法撤回已交给本地 CAD 的操作。

默认只监听回环地址。跨机器部署需要先配置支持 WebSocket 的 HTTPS 反向代理，然后在 `pair` 和 `run` 两条命令中使用同一 `--server https://你的域名`。连接器主动发起连接，不开放入站端口。当前为单工作区开发版本，不包含多租户账号体系、外网部署或无人值守安装。Web 任务的底图和结果都会经过该工作区服务器。

## 独立命令行绘图

以下方式无需配对服务器，与上面的 Web 任务流程二选一。

| 运行方式 | 适用环境 | 使用方式 |
|---|---|---|
| AutoLISP | macOS、Windows 的完整 AutoCAD | 在工作副本中运行 `DPDRAW`，检查后保存 |
| C# | Windows x64 完整 AutoCAD 2025/2026，按 2025 API 编译 | `DPSTART` 开启本机队列，自动另存结果。用 `DPSTOP` 停止 |

默认按运行 Python 的电脑选择插件。macOS 生成 AutoLISP 工作副本，Windows 提交到本地 C# 队列。平台判断不检查 AutoCAD 是否已安装或已启动。支持范围参考 [Autodesk 平台对照表](https://help.autodesk.com/view/ACD/2026/ENU/?guid=GUID-E6429154-36DF-4D84-8ABC-9FCA15B66158)。尚未在真实 AutoCAD 环境验收。Mac 版 LT 不适用。

## 准备

1. 在仓库根目录用 Python 3.13 和 uv 运行 `uv sync --frozen`。绘图命令只需 Pydantic，无需模型密钥、Redis 或数据库。
2. 在 CAD 新建空白毫米图，确认 `INSUNITS=4`，使用世界坐标和模型空间，保存为 `blank.dwg`。第一次测试请用独立无外部参照的空白图，不要在客户图上运行示例。
3. 示例 [room.json](examples/room.json) 使用世界坐标，固定绘制四段厚 200 mm 的墙，外包尺寸为 6000 × 4200 mm。它只验证绘图接口，不会从底图推断房间。正偏移沿线段起点到终点方向的左侧，负值在右侧。

## 自动选择插件

```sh
uv run --frozen python -m backend blank.dwg examples/room.json
```

两端使用同一条命令。macOS 按下节操作，Windows 见「Windows 自动处理」。只执行一次即可。Windows 未启动插件时，任务会留在队列中等待处理。

需要手动切换时，`--autolisp` 强制导出工作副本，`--output 目录` 也会使用该模式。`--submit` 显式提交到 Windows 队列，不能与前两者组合。其他系统可以用 `--autolisp` 导出后复制到 CAD 工作站。

## AutoLISP 手动审阅

打开终端提示的 `jobs/dp-…/dp-….dwg` 工作副本。同目录、同名的 `.dpp` 是纯数字绘图计划，移动副本时需要一同移动。用 AutoCAD 的 `APPLOAD` 加载 [DrawPivot.lsp](backend/plugins/autolisp/DrawPivot.lsp)，执行 `DPDRAW`。如被安全设置拦截，将已审查的插件放在受信任的插件目录，保持 CAD 安全设置开启。

在模型空间缩放至全部对象，检查示例的四个闭合多段线和两个尺寸。可用一次 `U` 撤销这一组绘制操作，或用 `QSAVE` 保存副本。遇到错误时请检查副本，必要时放弃保存。已有 `DP-WALL` 或 `DP-DIM` 图层时拒绝执行，避免重复落图。

## Windows 自动处理

使用 .NET 8 SDK 构建插件。首次还原从 NuGet 读取 AutoCAD 编译引用，运行时使用 AutoCAD 自带程序集。

```powershell
dotnet build backend/plugins/windows/DrawPivot.csproj -c Release
```

在 AutoCAD 打开任意空白文档，运行 `NETLOAD` 加载 `backend/plugins/windows/bin/Release/net8.0-windows/DrawPivot.dll`，执行 `DPSTART`。如已运行上面的命令，无需再次提交。

Python 复制原图和绘图计划到当前用户的 `%LOCALAPPDATA%\DrawPivot\jobs\dp-…`。插件在 CAD 空闲时领取一个任务，在独立图形数据库中执行事务。当前文档不会被编辑。成功时任务目录出现 `result.dwg` 和 `status.json`，失败时检查 `status.json` 的 `error` 字段。输出使用宿主当前 DWG 格式。执行 `DPSTOP` 可停止领取新任务。

任务状态从 `ready` 变为 `running`，最后以 `status.json` 为准。插件退出后不会自动重放执行中的任务。若异常退出，请检查该目录和结果，确认后再提交新任务。仅将可信任的本地任务放入队列。工作副本和结果由用户保留管理。

## 验证与范围

运行 `uv run --frozen python -m pytest -q backend/tests`。若 PATH 中有 .NET 8 SDK，会同时运行 Python 与 C# 队列互操作测试。测试使用模拟文件和模拟绘制回调，无需安装 AutoCAD。

安装 Chrome 的开发机还可运行 `uv run --frozen --with playwright python -m pytest -q backend/tests/browser_check.py`，在临时工作区验证登录、配对、任务提交、下载和窄屏布局。浏览器用例使用模拟设备与文件。

真机验收时，在两端使用同一张底图和同一份 JSON。检查原图未变化、图层正确、四面墙闭合、标注实测值为 6000 和 4200、保存重开后仍可编辑。再测试非毫米图、同名图层和损坏的计划。图纸沿用底图的尺寸样式，实际显示文字、大小和单位也需核对。

当前输入为人工指定的结构化计划，只处理独立二维 DWG。暂未接入 Agent 自动识图、复杂外参打包、打印合册或云端处理。后续规划见[架构评估](docs/interior-cad-architecture.md)。
