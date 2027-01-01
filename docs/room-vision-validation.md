# 房间疑点视觉复核验证

2027-01-01 使用 `langchain-openai` 的 `ChatOpenAI` 调用已配置的 Responses 网关。每次均核对网关返回的模型标识 `gpt-6.3-astra`。本次只验证疑似误分层对象的用途，房间定位、墙线闭合、尺寸和面积仍由几何流程负责。

## 对照结果

同一张[已配准图纸](room-reference-validation.md)上的小包厢茶几 `4E46` 位于 WALL 层。只看矩形时模型放弃判断，显示邻近座椅后，模型依据沙发前方的位置、平行长边和侧方单椅判断为茶几，同时保留“可能是其他矮桌”的疑点。三个方向均出现这一差异。

| 本地样本 | 原方向 | 逆时针 90° | 180° | 核验依据 |
| --- | --- | --- | --- | --- |
| 4E46 仅轮廓 | 不确定 | 不确定 | 不确定 | 证据不足时应放弃判断 |
| 4E46 附近家具可见 | 茶几 | 茶几 | 茶几 | 用户已确认 |
| 4EBB 大包厢 | 茶几 | 茶几 | 茶几 | 未标注，不评分 |
| 2074 门旁方形 | 柱 | 柱 | 柱 | 原层为 COLUMN，也可能是墙垛，未标注，不评分 |
| 合成十字交接方柱 | 柱 | 柱 | 柱 | 合成对照 |
| 合成分隔墙 | 墙 | 墙 | 墙 | 合成对照 |
| 合成带门小房间 | 房间 | 房间 | 房间 | 合成对照 |

共 7 个视图，各请求 3 个方向。15 次有预期的判断符合预期，6 次仅记录建议。单次串行调用耗时中位数 3.47 秒，范围 2.77～5.88 秒，不含本地解析。此前用于连通性验证的合成图不计入本表。

只有一个经用户确认的真实对象。旋转复用同一图像，不能当成新增样本。提示中列出了茶几等候选类别，尚未验证开放式命名能力、跨项目准确率或实际节省的人工时间。下一轮应补充人工确认的墙、柱、井道、小房间、其他矮桌及紧贴墙体的家具，分别记录误判为家具、未判定、正确识别和人工复核耗时。对结构和房间的误判须逐项复盘。

## 正式复核流程离线验收

2027-01-01，M2.1.11.3.2。离线验收时服务环境尚未配置可用网关，该轮没有向外部模型发送图纸，也没有新增模型准确率样本。

- 使用[实图对照](room-reference-validation.md#混合识别接入点评估)的 58,546 个图元预览复算小包厢点位，得到内环 `4E46`。裁图为 640 × 640 像素、102,310 字节的 PNG。本地预测器返回 `unknown`，第一次、重复复核和手动刷新依次得到 `miss`、`hit`、`refresh`，共推断两次。复核前后点选结果一致，仍有 `POINT_CONFLICT`，未生成面积。
- [服务与接口测试](../backend/tests/test_room_vision_flow.py)使用隔离 PostgreSQL 与米制样图 `room_metric.dwg`，覆盖单间、批量和框选共用建议、无权限、分组版本、比例冲突、伪造目标及等待期间换图。另用正式模型工厂和本地 HTTP 替身核对发送的 PNG，验证并发合并、取消等待、刷新失败、超时、繁忙与缓存隔离。数据库用例按[集成测试说明](../README.md#postgresql-集成测试)启用。
- [Chrome 回归](../frontend/tests/projects.spec.ts)使用本地接口替身验证批量列表按需复核、刷新和无结论提示。单间复核期间仍能人工排除图元，迟到建议不会覆盖新草稿。

## 正式复核接口联网验收

2027-01-01，在临时 PostgreSQL、测试账号和隔离文件目录中，通过应用的正式 ASGI 接口上传[程序生成的米制 DWG](../backend/tests/fixtures/generate_rooms.py)，调用点选、批量识别和 `/rooms/review-vision`。当时的默认 OpenAI 地址为 HTTP，旧版模型工厂在发送前拒绝，复核返回 `unavailable`，外发请求为零。仅在测试进程中切换至 DeepSeek HTTPS 网关，未改动本机配置。

| 合成内环 3C | 复核结果 | 接口耗时 | 新增网关请求 |
| --- | --- | --- | --- |
| 0.6 × 1.2 米矩形，单间首次复核 | 不确定 · miss | 3.152 秒 | 1 |
| 批量清单中复核同一内环 | 不确定 · hit | 0.041 秒 | 0 |
| 手动刷新 | 不确定 · refresh | 4.373 秒 | 1 |
| 再次读取刷新结果 | 不确定 · hit | 0.047 秒 | 0 |
| 另生成一份样图，矩形长边旁加三人沙发，短边旁加单椅 | 茶几 · miss | 3.578 秒 | 1 |
| 批量清单中复核带座椅的内环 | 茶几 · hit | 0.046 秒 | 0 |

三次 HTTPS 请求均返回 200，请求名 `deepseek-v4-pro`，实际模型 `deepseek-v4.1-flash-1214`。每次都有可见依据与疑点。复核前后的几何结果一致，没有新增已保存房间。普通点选、批量识别均未触发模型调用。只发送匿名合成线稿，未发送真实项目图纸。本次验证确认调用流程和缓存行为，两个合成场景不足以衡量真实图纸的识别准确率。

### OpenAI 指定 HTTP 地址复测

2027-01-01，在当时的单地址许可机制下复测 OpenAI HTTP 网关。此限制已取消。复测使用默认提供方配置和前述两份合成样图。三次网关请求均返回 200，实际模型均为 `gpt-6.3-astra`，每次均提供可见依据及疑点。

| 合成内环 3C | 复核结果 | 接口耗时 | 新增网关请求 |
| --- | --- | --- | --- |
| 孤立矩形首次复核 | 不确定 · miss | 4.304 秒 | 1 |
| 批量清单复核同一内环 | 不确定 · hit | 0.034 秒 | 0 |
| 手动刷新 | 不确定 · refresh | 4.369 秒 | 1 |
| 读取刷新结果 | 不确定 · hit | 0.045 秒 | 0 |
| 补充三人沙发和单椅 | 茶几 · miss | 4.863 秒 | 1 |
| 批量清单复核带座椅的内环 | 茶几 · hit | 0.035 秒 | 0 |

复核前后几何结果一致，未保存房间。只通过指定网关发送匿名合成线稿。HTTP 明文传输凭据和图像，部署时优先使用 HTTPS。

### HTTP 与 HTTPS 离线回归

2027-01-01，取消单地址许可后，在隔离 PostgreSQL 和本地模拟传输下运行[模型工厂](../backend/tests/test_ai.py)、[命令行与模型请求](../backend/tests/test_room_vision.py)和[视觉复核流程](../backend/tests/test_room_vision_flow.py)共 29 项测试，全部通过。两种协议均按配置地址发送，切换协议、路径或提供方后缓存隔离，客户端仍禁止自动重定向。本轮未连接外部模型。

## 输入与复测

[样本生成](../scripts/room_vision_samples.py)仅接受固定 SHA-256 的毫米制 DWG。以目标中心裁取 4.8 m × 4.8 m，重绘为 640 × 640 像素的 RGB 线稿。橙色定位目标，灰色显示周边几何。跳过文字、标注、图层名和填充。每次只发一张新绘 PNG 和统一问题，文件名、源坐标、图元编号与预期答案留在本机。旋转仅改变方向。图像丢失了原始填充和部分上下文，判断必须允许不确定。

在项目根目录执行。Pillow 已纳入项目依赖，正式接口与实验脚本共用[裁图实现](../backend/adapters/cad/vision_crop.py)。默认只生成三张合成图，增加 `--dwg` 才会读取原件，使用项目现有 DWG 转换环境。

```powershell
uv run --locked python -m scripts.verify_room_vision --output-dir .\tmp\vision-controls
$source = "修正平面方案.dwg"
uv run --locked python -m scripts.verify_room_vision --dwg $source --output-dir .\tmp\vision-preview
```

核对裁图后，按需执行以下联网命令。示例显式选择本机 TOML 中的当前模型、提供方地址和凭据，HTTP 和 HTTPS 的命令参数相同。也可省略 `--codex-config`，按 [.env.example](../.env.example) 设置 `AI_PROVIDER` 及该提供方对应的模型、地址与凭据。

```powershell
$config = Join-Path $HOME ".codex/config.toml"
uv run --locked python -m scripts.verify_room_vision --dwg $source --output-dir .\tmp\vision-original --live --codex-config $config
uv run --locked python -m scripts.verify_room_vision --dwg $source --output-dir .\tmp\vision-rotated --live --codex-config $config --rotated
```

[验证入口](../scripts/verify_room_vision.py)每次重新生成测试图，只读取内存中的图片。联网完整运行后，输出目录的 `results.json` 保存本地编号、预期、分类、依据、疑点和耗时。`match=null` 表示未评分。退出码 0 表示生成成功或所有有预期的结果一致，1 表示存在不一致，2 表示配置、输入或请求失败。请为各轮选择独立目录，避免混用旧报告。

离线回归使用本地 HTTP 替身检查真实请求格式、单图隔离、错误模型及异常输出，另核验重绘时移除文字和编号、默认离线运行及评分逻辑。

```powershell
uv run --locked python -m pytest backend/tests/test_room_vision.py backend/tests/test_room_vision_flow.py -q
```

## DeepSeek 网关兼容性

2027-01-01 对指定网关单独运行 Chat Completions 试验，使用 `langchain-openai 1.8.11` 的 `ChatOpenAI.with_structured_output` 和项目 [VisionFinding](../backend/schemas/room_vision.py)。只发合成隔墙描述和一张合成线稿，共 9 次请求。未改动现有 Responses 适配器，通过 TOML 指定的复测命令仍针对 Astra。

**本地网关转发已确认。** 请求使用路由名 `deepseek-v4-pro`，9 次响应均返回 `deepseek-v4.1-flash-1214`，符合本地网关的转发配置。以下结果适用于该路由。复测时分别记录请求名和响应标识，便于对比不同批次。

| 方法 | Pydantic 解析 | 合成隔墙判断 |
| --- | --- | --- |
| `json_schema`，`strict=True` | 3/3 | 两次简短提示返回茶几，其中一次依据为空。增加字段说明和类别释义后一次返回墙 |
| `function_calling`，`strict=True` | 4/4 | 三次文本、一次合成图均返回墙，每次产生一个工具调用 |
| `json_mode` | 2/2 | 两次文本均返回墙，提示中显式说明输出字段。此模式单独不保证符合 Schema |

两个严格模式各有两次试验在 `VisionFinding` 上增加必填字段，唯一允许的随机值只在 Schema 中出现。四次均匹配，说明 Schema 信息在此次链路中生效，无法证明网关强制执行了全部约束。格式正确仍可能出现空依据或错误分类。不同提示和少量重复请求不足以比较模型准确率，一张合成图也不足以验证真实 CAD 看图能力。后续使用相同提示和成组对照图复测，继续检查分类结果及判断依据是否有效。

## 双提供方模型工厂复测

2027-01-01 通过[统一工厂](architecture.md#模型创建与复用)分别选择两个提供方，复用同一 `VisionFinding` 契约、提示词和三张合成图。使用环境变量注入对应凭据，命令行未指定 TOML。此轮没有向任一网关发送项目图纸。

| 请求模型 | 响应模型 | 合成方柱 | 合成隔墙 | 带门小房间 |
| --- | --- | --- | --- | --- |
| `gpt-6.3-astra` | `gpt-6.3-astra` | 柱，3.81 秒 | 墙，3.09 秒 | 房间，2.96 秒 |
| `deepseek-v4-pro` | `deepseek-v4.1-flash-1214` | 柱，3.24 秒 | 墙，4.99 秒 | 房间，2.97 秒 |

六次均通过结构校验、非空依据检查与本地评分。报告顶层记录 `provider` 和请求的 `model`，每项记录实际 `response_model`。本次验证覆盖协议切换及合成图分类，尚未验证 DeepSeek 对真实误分层家具的识别精度。使用[配置说明](../README.md#局部线稿视觉验证)的命令切换模型复测，分别指定输出目录。
