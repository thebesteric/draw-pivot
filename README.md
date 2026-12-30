# Draw Pivot

室内施工图工作台。后端已支持会话登录和项目管理。前端登录后进入项目列表占位页，项目管理可通过 API 文档试用。CAD 适配器只提供模拟预检，无法处理真实 DWG。

[业务需求](docs/requirements.md) · [技术架构](docs/architecture.md) · [开发任务](docs/TODO.md)

## 本地启动

使用 Python 3.13、uv、Node.js 24 和 npm。在仓库根目录用 PowerShell 执行以下命令。

```powershell
uv sync --locked
npm --prefix frontend ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

将 PostgreSQL 服务的连接信息填入根目录 `.env`。首次配置时，运行以下命令为留空的 `JWT_SECRET_KEY` 生成独立随机密钥，已有密钥会保留。多实例部署时，同一环境的 API 实例需要使用相同密钥。

```powershell
uv run python -c "from pathlib import Path; import re, secrets; p = Path('.env'); data = p.read_bytes(); p.write_bytes(re.sub(rb'(?m)^JWT_SECRET_KEY=(?=\r?$)', b'JWT_SECRET_KEY=' + secrets.token_urlsafe(48).encode(), data))"
```

首次使用时运行以下命令创建工作台账号。命令会先自动检查数据库并补齐表结构。

```powershell
uv run python -m backend.create_user designer
```

分别在两个终端中启动后端和前端。

```powershell
uv run python -m backend.main
```

```powershell
npm --prefix frontend run dev
```

默认打开 [工作台](http://localhost:5173/)，使用创建的账号登录。还可查看 [API 文档](http://127.0.0.1:8000/docs) 和 [进程健康检查](http://127.0.0.1:8000/api/v1/health)。后端在数据库初始化成功后开始接受请求。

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

启动时检查主键、字段类型及可空性。遇到与模型不兼容的结构会中止启动，不自动转换原有主键。删列、重命名、调整原有约束等变更需单独审核执行。未在 ORM 中声明的表和列会保留。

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
| `JWT_SECRET_KEY` | 必填的随机签名密钥，至少 32 个字符，生成方法见本地启动 |
| `JWT_ALGORITHM` | 签名和验签算法，当前限定为 `HS256` |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | JWT 访问令牌有效分钟数，默认 15 |
| `JWT_REFRESH_TOKEN_EXPIRE_MINUTES` | 单次登录的总有效分钟数，默认 480，刷新不会延长此期限 |

Vite 开发服务器从根目录读取服务地址和端口，将 `/api` 代理到 FastAPI。工作台把访问令牌保存在内存中，刷新令牌放在当前标签页的 `sessionStorage` 中，刷新页面后自动恢复登录。切换到 Bearer 版本后需重新登录。生产部署应使用 HTTPS，反向代理需转发 `Authorization` 并避免记录凭据，前端路由应回退到 `index.html`。同源脚本可以读取刷新令牌，应严格防范跨站脚本注入。

从旧版本升级时，将 `SESSION_TTL_MINUTES` 改为 `JWT_REFRESH_TOKEN_EXPIRE_MINUTES`，在 `.env` 新增一行 `JWT_SECRET_KEY=` 并按上方步骤生成密钥。重启后原会话需要重新登录，无需重建数据库。

## 验证

```powershell
uv run pytest -q
npm --prefix frontend run build
```

默认跳过 PostgreSQL 集成测试。要验证并发初始化、项目权限、版本冲突和登录会话，请在单独的终端中将 `DB_*` 指向独立测试库。测试会自动补建数据库和表。项目接口测试使用独立的临时 schema，测试账号需有创建 schema 的权限。

```powershell
$env:RUN_DB_TESTS = "1"
uv run pytest -q
```
