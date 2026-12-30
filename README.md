# Draw Pivot

室内施工图工作台。当前已接通 FastAPI、Vue、PostgreSQL 自动初始化与会话登录。登录后进入项目列表占位页。CAD 适配器只提供模拟预检，无法处理真实 DWG。

[业务需求](docs/requirements.md) · [技术架构](docs/architecture.md) · [开发任务](docs/TODO.md)

## 本地启动

使用 Python 3.13、uv、Node.js 24 和 npm。在仓库根目录用 PowerShell 执行以下命令。

```powershell
uv sync --locked
npm --prefix frontend ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

将 PostgreSQL 服务的连接信息填入根目录 `.env`。首次使用时运行以下命令创建工作台账号。命令会先自动检查数据库并补齐表结构。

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
| `SESSION_TTL_MINUTES` | 登录会话有效分钟数，默认 480 |
| `COOKIE_SECURE` | 本地 HTTP 开发设为 `false`，HTTPS 部署设为 `true` |

Vite 开发服务器从根目录读取服务地址和端口，将 `/api` 代理到 FastAPI。浏览器通过同源 Cookie 维持会话。生产部署需要同源反向代理和前端路由回退到 `index.html`。

## 验证

```powershell
uv run pytest -q
npm --prefix frontend run build
```

默认跳过 PostgreSQL 集成测试。要验证并发初始化、项目外键和登录会话，请在单独的终端中将 `DB_*` 指向独立测试库。测试会自动补建数据库和表。

```powershell
$env:RUN_DB_TESTS = "1"
uv run pytest -q
```
