# Draw Pivot

室内施工图工作台。登录后可新建、搜索和管理项目，进入工作台保存原始资料、补件与项目留言，查看项目阶段、待回复问题和完成记录。支持 DWG 诊断、预览、多房间识别校正与分组统计，自动出图与 AI 回复尚未接入。

[业务需求](docs/requirements.md) · [技术架构](docs/architecture.md) · [开发计划与验收进度](docs/plan.md)

## 本地启动

使用 Python 3.13、uv、Node.js 24 和 npm。在仓库根目录用 PowerShell 执行以下命令。

```powershell
uv sync --locked
npm --prefix frontend ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

如果后端运行在 macOS 或 Linux 上，首次预览 DWG 前请在仓库根目录执行 `uv run --locked python -m scripts.install_libredwg`。`uv sync` 不会编译图纸转换器。所需的编译工具和系统安装方式见 [DWG 图纸预览](#dwg-图纸预览)。

将 PostgreSQL 服务的连接信息填入根目录 `.env`。首次配置时，运行以下命令为留空的 `JWT_SECRET_KEY` 生成独立随机密钥，已有密钥会保留。多实例部署时，同一环境的 API 实例需要使用相同密钥。

```powershell
uv run python -c "from pathlib import Path; import re, secrets; p = Path('.env'); data = p.read_bytes(); p.write_bytes(re.sub(rb'(?m)^JWT_SECRET_KEY=(?=\r?$)', b'JWT_SECRET_KEY=' + secrets.token_urlsafe(48).encode(), data))"
```

首次部署时，在项目根目录运行以下命令创建超级管理员。命令会先检查数据库结构，可在启动服务前执行。

```powershell
uv run python -m backend.create_user root
```

在交互式终端中输入两次密码，长度为 8 至 256 个字符，输入过程不回显。命令只接受用户名参数。服务启动不会创建、提权或重置任何账号，已有同名账号时命令会拒绝覆盖。

分别在两个终端中启动后端和前端。

```powershell
uv run python -m backend.main
```

```powershell
npm --prefix frontend run dev
```

默认打开 [工作台](http://localhost:5173/)，使用 `root` 登录。还可查看 [API 文档](http://127.0.0.1:8000/docs) 和 [进程健康检查](http://127.0.0.1:8000/api/v1/health)。后端在数据库初始化成功后开始接受请求。

## 账号与权限

1. 使用创建账号时设置的密码登录。要修改本人密码，点击右上角头像，选择「修改密码」。
2. 管理员可在头像菜单中点击「Admin 管理后台」进入 `/admin`。在「用户管理」中创建普通账号，也可运行 `uv run python -m backend.create_user designer`。
3. 只有 `root` 可以点击「设为管理员」或「撤销管理员」。普通管理员可以给其他普通用户授权和重置密码，不能管理本人、`root` 或其他管理员。身份变更、重置密码及本人改密都会注销目标账号的全部会话。
4. 服务启动时自动补齐[业务资源清单](backend/domain/resources.py)中的菜单和按钮。管理员可在「资源管理」中登记其他资源，按业务需要在「角色管理」中创建角色并勾选资源，再到「用户管理」点击「授权」分配角色和直接资源。

**升级提示**　已有账号、业务角色和授权关系保持原样。如旧版 `root` 仍在使用原来的默认密码，请登录后立即改密。管理员身份由 `is_admin` 标记，系统不预置任何角色，角色名称也不影响管理身份。

角色和直接授权取并集。当前仅登记工作台功能并提供授权配置，未将这些资源作为项目操作的额外门槛。项目仍按所有者及成员关系隔离，管理员也不能直接读取其他用户的私有项目。接口和数据结构见[技术架构](docs/architecture.md#51-身份与项目权限)。

## 项目管理

登录后点击「新建项目」，提交名称后进入项目详情。已有项目可以点击列表中的名称进入。搜索、完成状态和页码保存在地址栏中，刷新页面或从详情返回时可恢复原列表。只读成员可以查看详情和完成记录。

「标记完成」与「重新打开」可在列表和详情中操作，不改变设计阶段或图纸修订。项目版本用于检查并发修改，遇到版本冲突时页面会读取最新数据，请核对后再提交。

## 项目工作台

进入项目后，宽屏从左到右展示项目资料、文件预览和对话，窄屏通过顶部标签切换。可以先留言，后续再上传主图及补充资料。已完成项目和只读成员仍可查阅资料、下载原件和翻阅对话。

- 点击「上传资料」或资料栏的加号，每次追加一份主图、文档、效果图或补件。同名文件分别保存，每次上传都有独立编号。
- 选中文件可下载原件，或点击「引用到对话」。留言框的回形针可直接上传新附件。文件在上传后立即保存，取消引用只会从草稿中移除它。点击「发送」或按 Ctrl + Enter 保存留言。
- 点击留言里的文件名可打开相应原件。选中文件后点击「关联留言」可查看引用记录。通过「全部对话」返回项目历史，点击刷新图标读取其他成员的最新留言。
- 支持 DWG，文档 PDF、DOCX、XLSX、PPTX、TXT、MD、CSV，以及 PNG、JPEG、WebP 图片。DWG、图片及不超过 1 MiB 的 UTF-8 文本可在线预览，其他格式请下载查看。

### DWG 图纸预览

服务端通过 [LibreDWG 0.15](https://github.com/LibreDWG/libredwg/releases/tag/0.15) 转换图纸副本，再用 ezdxf 提取几何。Git 管理 [Windows x64 运行文件和 macOS、Linux 构建源码](libs/README.md)。客户端无需安装 CAD。

在仓库根目录执行以下命令。Windows x64 直接验证随仓库提供的程序。macOS 和 Linux 首次运行需要本机 C 编译器、Make 和 `pkg-config`，会从仓库源码构建，之后只校验版本和双向转换。macOS 可使用 Xcode Command Line Tools 和 `brew install pkgconf` 准备构建环境。

```powershell
uv sync --locked
uv run --locked python -m scripts.install_libredwg
```

也可直接使用系统安装的 LibreDWG。例如 macOS 可执行 `brew install libredwg`，确保启动后端的环境能通过 PATH 找到 `dwg2dxf`。

若提示「图纸解析服务不可用，请检查服务端 LibreDWG 配置」，仍可保存和下载原件。请在运行后端的机器上检查以下两项。

- 运行上面的安装命令，确认双向转换验证通过。若只是缺少项目内的转换器，补装后直接点击「重试解析」即可，无需重新上传。
- 检查 `CAD_DWG2DXF_PATH`。显式路径优先于自动查找。Mac 上请移除指向 Windows `.exe` 的配置。Windows x64 上可将旧路径 `libs/libredwg/dwg2dxf.exe` 更新为 `libs/libredwg/windows-x64/dwg2dxf.exe`。修改配置后重启后端。

1. 选择「上传主图」，可用 [餐厅示例](backend/tests/fixtures/dining.dwg) 试用。打开 DWG 时自动预检，点「诊断」检查版本、图层、布局、外参和未显示对象。补充 DWG 可单独预览，正式评估仍需主图。
2. 滚轮缩放，拖动平移，点击图元查看源句柄和图层。用放大镜按句柄、图层、类型或文字查找。点「框选」后向任意方向拖动，选区边缘可吸附外框。示例整图为 6000 × 4200 mm。
3. [无单位示例](backend/tests/fixtures/unitless.dwg) 初始只显示图形单位。可选择源图单位，或定位直线 `36` 并点「标定」，输入门扇实际长度 900 mm。选区和换算比例按账号、项目、原件保存在当前浏览器，清除站点数据会重置。

4. 在「诊断」查看模型空间和块展开后的数量，以及正常省略、近似显示和失败统计。如果图纸有 Defpoints 定义点，勾选「显示定义点」可查看、查找和框选这些辅助点。
5. 点「图层」搜索、隐藏或单独查看某层。「全部显示」包含原图关闭或冻结的图层和定义点，「恢复原图层」回到初始显隐状态。查找、框选计数和适应窗口都只考虑当前可见图元。
6. 点「原图配色」在浅底统一配色和深底原色间切换。可在「图层」中分别开关线型、线宽，查看字体映射或指定中文字体。显示设置仅影响本次预览，原件保持不变。
7. 通过「查找图元」输入线型名或内嵌文字，例如 `TG_BC`。选中匹配项后点「查看线型」，可直接放大到文字标记。缩小时会隐藏过小的标记。复杂线型中的形文件符号仍只显示线段和间隔。

#### 多房间管理与逐间校正

1. 打开最新「主图」DWG，核实底部单位，或先用已知长度的直线标定。点「房间管理 → 新增房间 → 点选房间」，在房间内部单击或轻触即可预览。拖动平移，滚轮缩放，Esc 或「取消点选」返回。未确认前不写入房间记录。
2. 如提示墙带、候选冲突或向四周搜索 24 米仍未闭合，换个室内点，或使用「框选房间」框住四周墙线及门窗，让选区中心落在室内，再点「开始识别」。可用 [餐厅样图](backend/tests/fixtures/dining.dwg) 点选室内，核对净面积 22.23 m²、门洞宽度 900 mm。
   出现「本次点选待核对」或「原图复核」时，点「定位」查看红色标记和图元编号，点「查看全区」返回。点选失败会保留原草稿。确认原图后可点「在此范围手动描边」。当前只保存单一外轮廓，若内部闭环确实需要扣减，请先保留待复核状态。
3. 绿色为边界，橙色为门洞，蓝色为窗洞。收起面板后拖动顶点，或在「边界校正」里输入源坐标。识别不到闭合边界时可点「手动描边」，依次点墙角再点「闭合」。重画会清空原来的洞口，请重新添加。
4. 核对房名、分组与洞口。起止距离从所选边的第一个顶点起算，单位毫米。点「确认保存」写入服务端。若尚无分组，首次保存自动建立「未指定楼层 · 默认区域 · 方案 A」，之后可在「分组管理」中改名。
5. **再加一间**请点「返回列表 → 新增房间」，再点选或框选。每间有独立编号。点列表中的「编辑」后重新识别或校正只更新这一间。「删除」需二次确认，所有操作均保留原始 DWG。
6. 在「分组管理」新建楼层、区域、方案的组合。可以把房间改到其他分组，只能删除空组。同组内的房间使用相同比例，必要时点「使用分组标定」。同层同方案内的房间跨区也会检测重叠，共墙不提示。
7. 按楼层、区域或方案筛选，勾选多间后可统一定位、显示、隐藏。合计按筛选范围内的净面积求和，隐藏不扣减，另列已选面积。**重叠部分重复计入，比较备选方案请分别筛选。** 勾选和显隐仅在当前面板生效。

新上传的主图有独立的房间列表，历史主图保留原确认供查看。只读成员和已完成项目不能写入。临时校正请在切换文件、刷新或离开页面前保存。

首次识别会建立房间空间索引。已确认比例时，自动识别可连接不超过 1 mm 的水平或垂直共线墙缝。看到提示后请核对边界。超过阈值的缺口需要匹配门窗证据，否则请调整选区或手动描边。原图和已保存的房间不会自动改动。

#### 批量房间识别

1. 在最新主图的「房间管理」打开「批量识别」，选择目标楼层、区域与方案。已有分组可点「使用分组标定」。首次使用时，确认第一间房才会建立默认分组。
2. 打开后自动显示分区编号。在图上点编号或下拉选择平面，核对原图图名和房名线索，点「识别此平面」。若范围不合适，仍可点「框选范围 → 识别选区」。「识别整图」扫描整个模型空间，与缩放无关。分区不会自动指定楼层或方案。
3. 在「候选」看编号、房名和净面积，在「待复核」核查未闭合、内部冲突和重叠。点「定位」查看原图，点「校正」进入独立草稿，可单独排除误分层图元。点「返回清单」继续下一间。
4. 扫描不改 DWG 和已确认记录。同楼层、同方案跨区域去重，其他楼层或方案允许识别相同轮廓。逐间点「确认保存」后返回清单会重新比对。若提示超过上限，请按区域分开扫描。无可用墙线和房名的位置仍需人工检查。

可用[共墙样图](backend/tests/fixtures/room_partition.dwg)按毫米复测。整图应出现会议室 20 m²、办公室 16 m² 和一处未闭合区域。

#### 墙体与门窗闭合复核

- 输入源图单位或标定已知直线后，在「批量识别」查看候选的核对提示。点「校正」后可逐项定位墙柱、门框、窗框和侧壁证据，核对来源图元、洞宽与房间净面积。单间点选和框选使用相同规则。
- 柱边向室内凸出时沿真实柱边转折。厚墙开口若两侧墙面和门洞侧壁证据完整，采用房间一侧的墙面计算净面积，门槛部分可能不再计入。
- 门窗类型冲突、内部隔墙不完整或同时出现多个房名时，请对照原图核查。系统保留可定位的线索，允许逐间修改或暂缓。原始 DWG 和已确认快照不会因重新扫描发生变化。
- 运行 `uv run pytest backend/tests/test_room_closure.py -q` 验证已知尺寸和拒绝场景，详见[真实图纸复测](docs/room-reference-validation.md#墙柱与门窗闭合复测)。

#### 平面分区与图名复核

- 查看「图名待核对」及下拉列表中的重名、缺图名、归属待核提示。不同位置的同名平面会保留各自编号。点「定位原文」核对原图，点「查看范围」回到对应平面。
- 同名合理可分别点「确认图名」。标注有误时输入修正名称后确认。归属不明时可暂留空，继续核查房间。对已确认名称可再次修正或「撤回确认」。这些操作只更新当前主图版本下的项目记录，不会修改 DWG、已有房间或楼层分组。
- 在「待复核」中按位置检查内部闭环、断口和重叠等线索。图名重复、边界无法闭合都只能说明需要核查，不能直接判定设计出错。按需要逐间校正。
- 同一平面内重复指向同一异常的定位点会合并显示，待复核数量和图上编号按区域计算。看到「同一区域」时，可在下拉框切换原始坐标，逐点定位、查看内环或校正。保存只作用于当前校正的房间。详见[相邻疑点合并验证](docs/room-reference-validation.md#相邻疑点合并)。
- 看到「疑似井道」「柱体与房间轮廓重叠」或「疑似不规则墙带」时，点「校正」核对原图。小于 1 m² 的带房名小间，以及具备净宽和门洞证据的小间也会保留在待复核中。确认是独立房间时，可框选或手动描边。详见[实图对照](docs/room-reference-validation.md#非房间与小空间筛查)。

#### 人工排除误分层图元

点选或框选后，如果家具画在墙层上导致「内部闭环」或「内部墙段未闭合」，可只在当前房间排除该图元。

对单个图元形成的内环，点「视觉复核」可查看模型依据。若模型判断为茶几或其他家具且未发现结构连接线索，系统会在内存副本中试排除这一个实例，列出前后角点、净面积、门窗宽度和剩余疑点。原识别没有净面积时无法计算面积差。试算闭合仍需核对物件用途。批量清单点「进入单间核对」或单间点「高亮并核对试算图元」，只会高亮目标。确认前不会改变排除清单。

1. 点复核区的「核对并排除」和对应编号，例如小包厢的 `4E46`。也可点「图上选取」，再点一条蓝色墙线。
2. 核实红色高亮的全部墙段。多段线会按整个图元实例处理，若还包含真实墙边或柱子，请返回全区改用手动描边。
3. 点「排除并重新识别」，核对面积、门窗和房名。可依次排除多个实例。误选时点「已排除」中的图元编号，再点「恢复并重新识别」。
4. 点「确认保存」才会把清单写入房间。下次编辑可继续定位和恢复。原图、图层可见性及其他房间不变。重新点选其他位置或另行框选时从原始证据开始。

当前支持每间房最多 32 个直墙图元实例。楼层、图纸和图块之间不按同名句柄自动套用排除规则。详见[小包厢复测](docs/room-reference-validation.md#小包厢内部闭环)。

#### 附件缓存与刷新

在附件标题栏点「刷新」可绕过缓存，重新读取当前选中的文件。DWG 会重新解析并使用当前字体模式下的最新字体，预检里的「重新检测」效果相同。同名上传会创建新的附件编号，需要在资料列表中选中那一版。原件摘要异常时，先重新上传正确的图纸。

再次打开 DWG、图片、Markdown 或小型文本时会先向后端核验权限及版本，内容未变时仅返回 HTTP 304。浏览器在当前标签页内存中暂存预览，退出登录时清空。重新打开未变化的图纸可恢复上次的缩放、位置、图层和配色。后端另外缓存 DWG 解析结果，重启后仍可读取有效的磁盘副本。

缓存目录含图纸内容，应放在仅服务端可访问的独立目录，勿作为静态资源公开。缓存可以重建，无需随原件备份。响应头 `X-Preview-Cache` 与后端日志可用来区分首次解析、内存命中、磁盘命中、合并请求、主动刷新和关闭缓存。

#### CAD 字体配置

「诊断 → 字体依赖」分别列出图纸引用的主字体、大字体和线型字体。未入库表示服务器字体库没有匹配项，浏览器仍可能通过本机字体显示。引用数量按关联文字段统计，线型按样式计数，同一段可能同时引用主字体和大字体。补齐后点击「重新检测」即可，无需重新上传图纸。

登录后从右上角「账号菜单 → 我的字体库」批量上传、搜索、启停或删除个人字体，也可查看只读的系统字体。个人字体仅对自己生效。

在「项目资料」或图纸诊断中打开「项目字体库」。项目成员共享字体，有编辑权限的成员可在项目未完成时上传、启停或移除。预览按项目、个人、系统的顺序匹配同名启用项。勾选「仅用系统字体」会同时跳过项目和个人字体。

当前页面和同源标签页在字体操作后通知预览复核，页面重新可见或获得焦点时也会检查。可见页面每 30 秒检查一次以同步其他设备。只有有效字体目录版本改变才自动更新底图，保留缩放、位置、配色、图层和未保存的房间校正。临时失败会重试，原件摘要变化时请先核对草稿。

管理员在「管理后台 → 字体库」管理系统字体。管理员停用的文件无法通过个人或项目库中的相同内容重新启用。上传前需确认使用授权，支持 SHX、TTF、TTC、OTF，每个文件单独校验，最大 32 MiB。个人和项目各自默认 256 MiB，停用项仍占容量。所有上传字体保存在 `CAD_FONT_UPLOAD_DIR`，默认使用 `data/fonts/uploads`，相同内容只保留一份。

服务端启动时从 `.env` 的 `CAD_FONT_DIR` 顶层登记新文件，默认使用 `data/fonts/system`。只在此目录部署可信且有权使用的字体，保留原文件名。目录登记默认启用，授权状态待管理员确认。如果原上传副本缺失，将内容相同的原件放入预置目录并重启后端，可恢复文件关联，已有授权和启停状态保留。停用状态跨重启保留，已登记文件发生内容变化时不会自动信任新摘要。字体文件不随代码仓库分发。

两个字体目录必须分开，并与数据库一起备份。迁移目录时，按来源分别移动文件并保留磁盘文件名，更新配置后重启后端。`s_cad_fonts` 只保存来源和文件定位键，目录变化无需修改数据库记录。

「图层 → 字体映射」中可查看各字体的使用数量。优先按原文件名匹配，缺字时尝试目录内的同类矢量字体、宋体或微软雅黑，最后交给浏览器显示。手动指定中文字体后使用本机字体，选「按原图自动映射」可恢复矢量显示。未配置字体文件时仍可预览。缺字时预检和导出报告列出每种字体最多 8 个样例。常规 GBK 大字体支持横排，竖排按固定字格近似。扩展组合字、列距及字体集合中首个字面之外的字形仍需核对。详见[实图对照及偏差记录](docs/cad-diagnostics-validation.md)。

预览支持实体填充、双色线性渐变、图案线、孔洞和遮罩，按 CAD 重绘顺序显示二维模型空间。过密图案可能仅显示轮廓，特殊渐变可能以实色显示。曲线、文本锚点、字体和外参仍需对照原件核实。生产环境需另行验证实际图纸兼容性，并使用低权限、限制网络和文件访问的隔离环境运行转换器。

## 试用项目管理 API

启动服务后，打开 [Swagger UI](http://127.0.0.1:8000/docs)，调用 `POST /api/v1/auth/login` 提交用户名和密码。所有 JSON 接口都返回 `agile.web.R`。从登录响应的 `data` 中读取 `user`、`access_token`、`refresh_token` 和两个到期时间。

1. 点击 **Authorize**，粘贴 `access_token` 原文。Swagger 会自动添加 `Bearer` 前缀。自行调用接口时使用请求头 `Authorization: Bearer <access_token>`。
2. 访问令牌过期后，将 **Authorize** 中的值换成 `refresh_token`，调用 `POST /api/v1/auth/refresh`。成功返回 200 和新双令牌，旧刷新令牌立即失效。保存新刷新令牌，再切回新访问令牌。工作台会自动完成这些步骤。
3. 使用任一当前有效令牌调用 `POST /api/v1/auth/logout` 撤销本次登录，成功返回 200，`succeed` 为 `true`，`data` 为 `null`。Swagger 的 **Logout** 只清除本地授权。

下表省略统一前缀 `/api/v1`。

| 接口 | 操作 |
| --- | --- |
| `POST /projects` | 提交 `{"name":"客厅改造"}`，保存响应中的 `data.id` 和 `data.version` |
| `GET /projects?q=客厅&is_completed=false&page=1&page_size=20` | 按名称搜索自己的未完成项目。省略 `is_completed` 可查看全部可访问项目 |
| `GET /projects/{id}` | 查看项目阶段、活动修订和未解决的问题 |
| `PATCH /projects/{id}` | 用 `{"expected_version":1,"name":"客厅改造一期","is_completed":true}` 改名并标记完成。两个修改项可单独提交 |
| `GET /projects/{id}/events` | 分页查看完成和重新打开的记录，包括操作人、操作时间和前后状态 |
| `POST /projects/{id}/files` | 使用 multipart 表单提交 `file` 和 `category`，类别取 `main_dwg`、`document`、`render` 或 `supplement` |
| `GET /projects/{id}/files` | 用 `page` 和 `page_size` 分页读取原件信息 |
| `GET /projects/{id}/files/{file_id}` | 携带访问令牌下载原始字节，成功响应为二进制附件 |
| `GET /projects/{id}/files/{file_id}/preview` | 读取 DWG 预检报告、字体依赖、图层、样式和 SVG 图元 |
| `GET /projects/{id}/files/{file_id}/rooms` | 读取分组、房间摘要和主图状态 |
| `POST /projects/{id}/files/{file_id}/rooms/detect-plans` | 按摘要和单位或标定获取建议范围、图名文字来源、疑点及已确认名称 |
| `PUT /projects/{id}/files/{file_id}/rooms/plan-review` | 提交同一摘要和标定、分区 `key`、`expected_version`、`title`，首次版本为 0，传 `null` 撤回图名确认 |
| `POST /projects/{id}/files/{file_id}/rooms/recognize-batch` | 按 `sha256`、`unit`、可选 `calibration` 和目标 `group_id` 批量预览，省略 `selection` 时扫描整图，无分组时省略 `group_id` |
| `POST /projects/{id}/files/{file_id}/rooms/recognize-point` | 提交 `sha256`、源图坐标 `point: [x, y]`、`unit` 和可选 `calibration`，返回候选、搜索范围及提示，不保存 |
| `POST /projects/{id}/files/{file_id}/rooms/review-vision` | 提交原识别依据 `scope`、内环实例 `source`、已有分组的 `group_id` 与 `group_version`，可用 `refresh: true` 刷新。返回复核状态、建议、缓存来源及可选的家具排除试算 `trial`，不写房间 |
| `POST /projects/{id}/files/{file_id}/rooms/recognize` | 按主图摘要、选区、单位和标定依据分析候选房间 |
| `POST /projects/{id}/files/{file_id}/rooms` | 新增房间，初始 `expected_version` 为 0 |
| `GET / PUT / DELETE /projects/{id}/files/{file_id}/rooms/{room_id}` | 单间读取、校正或删除，写入校验版本 |
| `POST /projects/{id}/files/{file_id}/room-scopes` | 创建楼层、区域和方案分组 |
| `PUT / DELETE /projects/{id}/files/{file_id}/room-scopes/{group_id}` | 修改分组或删除空组，写入校验版本 |
| `GET /cad-fonts`、`POST /cad-fonts` | 管理员查看目录或上传字体，上传字段为 `file` 和 `license_confirmed` |
| `PUT /cad-fonts/{id}` | 管理员更新 `is_enabled`，首次确认使用授权时传 `license_confirmed=true` |
| `GET /projects/{id}/cad-fonts`、`POST /projects/{id}/cad-fonts` | 查看项目字体及配额、上传已获授权的项目字体 |
| `PUT /projects/{id}/cad-fonts/{font_id}`、`DELETE /projects/{id}/cad-fonts/{font_id}` | 启停或移除当前项目的字体归属 |
| `GET /projects/{id}/cad-fonts/revision` | 获取当前字体目录版本，可传 `system_fonts_only=true` |
| `POST /projects/{id}/messages` | 提交 `{"client_request_id":"msg_001","content":"补充客厅说明","file_ids":[]}`。重试同一消息请沿用请求编号 |
| `GET /projects/{id}/messages` | 可带 `limit`、`before` 和 `file_id`，返回 `data.items` 和 `data.has_more` |

重新打开时将 `is_completed` 设为 `false`，`expected_version` 使用最新响应中的 `data.version`。如收到 HTTP 409 且 `data.code` 为 `PROJECT_VERSION_CONFLICT`，先重新读取项目，核对变更后再提交。未解决的问题和仍在处理的设计任务也会返回 409，详见[接口说明](docs/architecture.md)。

## 响应与日志

响应中的 `code` 和 `http_status` 与 HTTP 状态码一致，`succeed` 表示是否成功。工作台的 Axios 客户端统一提取成功响应的 `data`，错误响应保留原结构。健康检查返回示例为

```json
{"code":200,"message":"OK","data":{"status":"ok"},"http_status":200,"succeed":true,"track_id":null}
```

日志由 `agile.utils.LogHelper` 读取 [agile-logger.yaml](agile-logger.yaml) 配置。默认写入控制台和 `logs/draw-pivot.log`，错误另写入 `logs/draw-pivot_error.log`，按天轮转并保留 7 份历史文件。

## 数据库

[schema.py](backend/storage/schema.py) 定义 ORM 模型、索引和约束。[database.py](backend/storage/database.py) 管理引擎、会话和审计事件。[sync.py](backend/storage/sync.py) 提供统一初始化入口 `init_db_schema`，FastAPI 启动和创建账号时都会调用。

表名前缀按用途划分，系统表用 `s_`，业务表用 `b_`，关系表用 `r_`，日志表用 `l_`，配置表预留 `c_`。Python 模型名和 HTTP 路径保留业务名称。

1. 先连接 `DB_NAME`。仅当目标库不存在时才连接维护库 `postgres` 并创建目标库，此时账号需要 `CREATEDB` 权限。连接或认证失败会直接报错。
2. [sync.py](backend/storage/sync.py) 在事务内检查结构，补建缺少的表、列及新增列对应的索引、唯一约束和外键，并同步中文注释。数据库账号需要建表和修改目标表的权限。任一步失败都会回滚本次结构变更。
3. 新增业务表时，在 `schema.py` 中继承抽象类 `BaseEntity`，为表和每个字段填写中文 `comment`。基类提供 UUIDv7 主键和四个审计字段。外键使用 `Mapped[UUID]` 或 `Mapped[UUID | None]`，业务唯一性由唯一约束保证。

SQLAlchemy 在插入时通过 `uuid_utils.compat.uuid7` 生成主键，调用 `await db.flush()` 后即可读取新记录的 `id`。PostgreSQL 用原生 `UUID` 存储主键和外键。直接执行 SQL 插入时需要自行提供 UUIDv7。API 和前端使用标准 UUID 字符串。

新增列建议使用可空字段或声明 `server_default`。非空列也可用可编译为 SQL 的常量 `default` 回填旧记录。表内有数据且无法确定必填值时，启动会报出表名和列名。此时需要确定历史数据的取值，或先增加可空字段再分步处理。

启动时检查主键、字段类型及可空性。遇到与模型不兼容的结构会中止启动，不自动转换原有主键。本次升级会在首次同步时删除 `s_resources.parent_id` 和 `s_resources.order_index`，如需保留旧菜单结构请事先备份。其他未在 ORM 中声明的表和列会保留。

每个请求或后台任务使用独立的数据库会话。用户通过认证后，服务端将用户名写入 `db.info["audit_actor"]`。Agent 任务使用 `async_sessionmaker` 创建会话时传入 `info={"audit_actor": "agent"}`。未指定操作人的系统任务和账号创建命令使用 `system`。通过 SQLAlchemy ORM 新增记录会写入创建人和最后更新人，后续更新只自动写入最后更新人。直接执行原生 SQL 不经过 ORM 审计事件。

文件上传人和项目完成状态的操作人由 `created_by` 记录。写入上传记录和项目事件时要使用已认证的用户会话，异步执行时需传递原操作人。项目所有者、消息发送者、决定人和定稿确认人使用用户 UUID，便于按账号关联。

## 配置

[backend/core/config.py](backend/core/config.py) 通过 Pydantic Settings 加载根目录 `.env`。系统环境变量优先于文件值，未提供的字段使用代码默认值。修改后重启对应服务。只提交 [.env.example](.env.example)，本机的 `.env` 已由 Git 忽略。

| 变量 | 用途 |
| --- | --- |
| `APP_HOST`、`APP_PORT` | FastAPI 监听地址和端口，默认 `127.0.0.1:8000` |
| `WEB_PORT` | Vite 开发端口，默认 `5173` |
| `DB_HOST`、`DB_PORT`、`DB_NAME` | PostgreSQL 地址、端口和数据库名 |
| `DB_USER`、`DB_PASSWORD` | 数据库账号和原始密码，含空格或 # 时可用单引号包裹 |
| `FILE_STORAGE_ROOT` | 原件根目录，默认 `data/projects`，相对路径以仓库根目录为准 |
| `CAD_FONT_DIR` | 系统预置字体目录，默认 `data/fonts/system` |
| `CAD_FONT_UPLOAD_DIR` | 管理员、项目及个人上传字体目录，默认 `data/fonts/uploads` |
| `CAD_PROJECT_FONT_MB` | 每个项目的共享字体容量上限，默认 256 MiB |
| `CAD_PERSONAL_FONT_MB` | 每个账号的个人字体容量上限，默认 256 MiB |
| `MAX_UPLOAD_MB` | 单个文件的最大大小，单位 MiB，默认 100 |
| `CAD_DWG2DXF_PATH` | 可选，预览转换程序。省略时依次查找 `libs/libredwg/<系统>-<架构>/` 和 PATH |
| `CAD_DXF2DWG_PATH` | 可选，生成测试图纸的转换程序，查找顺序同上 |
| `CAD_TIMEOUT_SECONDS`、`CAD_MEMORY_MB` | 单次转换和提取总时限默认 45 秒，每个子进程内存监测上限默认 768 MiB |
| `CAD_MAX_ENTITIES`、`CAD_MAX_POINTS` | 单张图默认允许 80,000 个可见图元及 800,000 个路径端点、控制点和文字锚点 |
| `CAD_PREVIEW_MB` | 几何提取结果的大小上限，默认 40 MiB |
| `CAD_CACHE_ENABLED` | 是否缓存 DWG 预览，默认 `true` |
| `CAD_CACHE_DIR` | DWG 预览专用缓存目录，默认 `data/cache/cad` |
| `CAD_CACHE_MEMORY_MB` | 每个后端进程的预览内存估算预算，默认 256 MiB，0 关闭内存层 |
| `CAD_ROOM_INDEX_MEMORY_MB` | 每个后端进程额外的房间空间索引缓存预算，默认 64 MiB。设为 0、关闭预览缓存或关闭内存层均不留存索引 |
| `CAD_CACHE_DISK_MB` | 磁盘缓存预算，默认 5120 MiB，0 关闭磁盘层 |
| `CAD_CACHE_TTL_HOURS` | DWG 缓存有效期，默认 168 小时，访问不续期 |
| `JWT_SECRET_KEY` | 必填的随机签名密钥，至少 32 个字符，生成方法见本地启动 |
| `JWT_ALGORITHM` | 签名和验签算法，当前限定为 `HS256` |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | JWT 访问令牌有效分钟数，默认 15 |
| `JWT_REFRESH_TOKEN_EXPIRE_MINUTES` | 单次登录的总有效分钟数，默认 480，刷新不会延长此期限 |

原件目录须可写并持久保存，不能作为静态资源目录公开。多实例应共用原件目录，备份时同时保存 PostgreSQL 数据和文件。变更目录时需要一起迁移原件。部署时请在反向代理设置请求体上限，给 multipart 表单元数据预留空间。

Vite 开发服务器从根目录读取服务地址和端口，将 `/api` 代理到 FastAPI。工作台把访问令牌保存在内存中，刷新令牌放在当前标签页的 `sessionStorage` 中，刷新页面后自动恢复登录。切换到 Bearer 版本后需重新登录。生产部署应使用 HTTPS，反向代理需转发 `Authorization` 并避免记录凭据，前端路由应回退到 `index.html`。同源脚本可以读取刷新令牌，应严格防范跨站脚本注入。

从旧版本升级时，将 `SESSION_TTL_MINUTES` 改为 `JWT_REFRESH_TOKEN_EXPIRE_MINUTES`，在 `.env` 新增一行 `JWT_SECRET_KEY=` 并按上方步骤生成密钥。重启后原会话需要重新登录，无需重建数据库。

## 验证

```powershell
uv run pytest -q
npm --prefix frontend run build
```

### 房间识别精度自动化验证

修改 DWG 解析、单位标定、墙线处理、门窗识别或房间面积计算后，在项目根目录运行以下命令。需要可用的 `dwg2dxf`，无需启动服务或数据库。

```powershell
uv run python -X utf8 -m scripts.verify_room_accuracy
```

当前基准为 4 份 DWG、6 组房间。通过时末行显示 `精度通过 18 / 18，预期拒绝验证通过 8 项`。附加 `--json` 可查看未舍入的测量值。详见[自动化验证流程与异常排查](docs/room-accuracy-validation.md#自动化验证)。

### 真实图纸识别与校正对照

[包厢对照记录](docs/room-reference-validation.md)列出两间房的点选、框选及复核描边差异。持有同版原件时可按[运行方式](docs/room-reference-validation.md#运行方式)离线复测。本版小包厢的 `4E46` 已确认为茶几，复核净面积不扣减。离线复测不保存到项目。

### 局部线稿视觉验证

普通预览和房间识别无需模型凭据。批量清单出现“定位内环”时，可直接查看图元和尺寸。此操作只改变视野。

升级后执行 `uv sync --locked` 安装裁图依赖并重启后端。正式复核默认允许按需调用，设置 `AI_ROOM_VISION_ENABLED=false` 可关闭。启用时需要配置支持图像输入的模型网关。未完成项目的编辑者在单间疑点或批量清单点击「视觉复核」后，系统自动重绘并发送一张匿名局部线稿。建议可在当前进程复用一小时，点击「刷新视觉建议」可重新请求。模型不可用时仍可人工核对，系统不会自动排除图元。

OpenAI 和 DeepSeek 均可直接填写 HTTP 或 HTTPS 根地址。普通模型调用、房间视觉复核和命令行验证使用相同规则，无需额外开关。HTTP 会明文传输密钥和请求内容，跨不可信网络建议使用 HTTPS。

[模型工厂](docs/architecture.md#模型创建与复用)使用项目根目录 [.env.example](.env.example) 中的配置项。将选用提供方的接口根地址和密钥填入本机 `.env` 或通过环境变量注入。两套配置可同时保留，通过 `AI_PROVIDER` 切换，新建模型时生效。

| AI_PROVIDER | 模型配置 | 地址配置 | 密钥配置 |
| --- | --- | --- | --- |
| `openai` | `AI_OPENAI_MODEL` | `AI_OPENAI_BASE_URL` | `AI_OPENAI_API_KEY` |
| `deepseek` | `AI_DEEPSEEK_MODEL` | `AI_DEEPSEEK_BASE_URL` | `AI_DEEPSEEK_API_KEY` |

`AI_TIMEOUT_SECONDS` 默认 60 秒。OpenAI 新地址和新密钥均为空时允许沿用旧版 `VISION_BASE_URL` 与 `VISION_API_KEY`。旧版模型和超时配置继续兼容。使用 `--codex-config` 时会显式覆盖环境配置并选用 TOML 对应的 OpenAI Responses 网关。

```powershell
# 默认离线，只生成三张合成对照图
uv run --locked python -m scripts.verify_room_vision --output-dir .\tmp\vision-controls
# 使用所选提供方联网，输出仅写入指定目录
uv run --locked python -m scripts.verify_room_vision --output-dir .\tmp\vision-live --live
```

命令行仅在指定 `--live` 时联网。详见[各提供方复测记录](docs/room-vision-validation.md#双提供方模型工厂复测)。

### 浏览器回归测试

[Playwright 用例](frontend/tests/projects.spec.ts) 会在测试账号中创建并保留项目。请使用连接到独立测试库的前后端服务，准备两个密码相同、用户名不同的测试账号，分别填入下方变量。首次运行需安装 Chromium。

```powershell
npm --prefix frontend exec -- playwright install chromium
$env:TEST_URL = "http://127.0.0.1:5173"
$env:TEST_USER = "designer"
$env:TEST_OTHER = "observer"
$env:TEST_PASSWORD = Read-Host "测试账号密码" -MaskInput
npm --prefix frontend run test:e2e
```

要同时运行[后台管理用例](frontend/tests/rbac.spec.ts)，在运行 Playwright 前用 `$env:TEST_ROOT_PASSWORD = Read-Host "测试库 root 密码" -MaskInput` 配置独立测试库管理员密码。该用例会创建并保留测试管理员、普通用户、角色和资源。

### PostgreSQL 集成测试

默认跳过 PostgreSQL 集成测试。要验证并发初始化、项目权限、版本冲突和登录会话，请在单独的终端中将 `DB_*` 指向独立测试库。测试会自动补建数据库和表。项目接口测试使用独立的临时 schema，测试账号需有创建 schema 的权限。

```powershell
$env:RUN_DB_TESTS = "1"
uv run pytest -q
```
