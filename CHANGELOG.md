# 更新日志

本项目遵循[语义化版本](https://semver.org/lang/zh-CN/)。

## [2.1.0] - 2027-01-01

遗留项收尾与实机验证：PostgreSQL 升为一等、可选 OpenTelemetry 链路追踪、mypy 阻断门禁。

### 新增

- **可选 OpenTelemetry 链路追踪**（`core/tracing.py`）：
  - 新增 `observability` extra（`opentelemetry-sdk` + OTLP/HTTP 导出器），默认不安装；
  - `TRACE_ENABLED=true` 开启后每个请求产生一个 span，按路由模板命名防高基数；基础设施端点（`/metrics`、`/health`、`/docs` 等）不产生 span；
  - span 属性携带 `thinkpython.request_id`，与日志、错误响应、慢 SQL 日志互相印证；
  - 导出端点遵循标准环境变量 `OTEL_EXPORTER_OTLP_ENDPOINT`（未设置时输出到控制台）；采样比例 `TRACE_SAMPLE_RATIO`（默认 1.0）；
  - 默认关闭时零依赖、零开销。
- 新增配置项：`TRACE_ENABLED`、`TRACE_SAMPLE_RATIO`。

### 修复

- `core/inspector.py`：表结构反射改用独立同步引擎。原实现借 `AsyncEngine.sync_engine` 做反射，其连接池要求 greenlet 上下文，在真实 PostgreSQL / MySQL 上会抛 `MissingGreenlet`（SQLite 未暴露此问题）。该缺陷由 PostgreSQL 实机集成测试发现，已加回归用例覆盖。

### 变更

- **PostgreSQL 升为一等数据库**：实机验证（PostgreSQL 18.6）通过 DDL + CRUD + 元数据反射 + 异步/同步双链路；MySQL 实机回归同步通过。
- 集成测试扩展：`tests/test_database_matrix.py` 新增真实库 DDL/CRUD/反射用例（独立表 `tp_itest_items`，自建自清理，不污染外部库）。
- mypy `core` + `config` 45 errors 清零并升为 CI 阻断门禁（Wave 18，详见 ADR）。

### 决策

- Header / 媒体类型版本协商经 D0 判据评估后**暂不实现**：路径段版本化已覆盖主流客户端场景，Header 协商的契约复杂度（406 语义、OpenAPI 表达受限、排障成本）超过收益。复评条件见 ADR Wave 19。

## [2.0.0] - 2027-01-01

框架代际升级：发行基线现代化、质量门禁、以及面向客户端 API 的两项平台能力（API 版本化、可观测性指标）。

### 破坏性变更

- **Python 最低版本提升至 3.12**（3.10 已于 2026-10 停止支持，3.11 将于 2027-10 停止支持）；CI 覆盖 3.12 / 3.13 / 3.14 / 3.15。
- **依赖基线整体抬升并显式加上界**：FastAPI `>=0.170.9,<1.0`、Starlette `>=1.11.2,<2.0`、SQLAlchemy `>=2.1.10,<2.2`、Pydantic `>=2.14.4,<3.0`、Alembic `>=1.20.1,<2.0`、Uvicorn `>=0.58.0,<1.0`、Redis `>=8.2.1,<9.0`。
- **依赖真源改为 `pyproject.toml` + `uv.lock`**；`requirements*.txt` 保留为兼容导出文件。
- **pytest 配置迁入 `pyproject.toml`**，移除根目录 `pytest.ini`；自定义过的项目需把本地配置合并进 `pyproject.toml` 或自行恢复。
- 开发依赖新增 `httpx2`（Starlette 1.11 TestClient 已弃用 httpx 并产生告警）。

### 新增

- **路由级 API 版本化**（`core/versioning.py`）：
  - `@api_version("1", "2")` 同一接口多版本并存（`/v1/...`、`/v2/...`），未标注路由归入 `API_DEFAULT_VERSION`；
  - 响应带 `API-Version`；弃用版本返回 `Deprecation` / `Sunset` / `Link` 响应头，OpenAPI 标记 `deprecated: true`；
  - 由 `API_VERSIONING_ENABLED` 控制（默认关闭，关闭时行为与原路径完全一致）。
- **可选 Prometheus 指标**：`METRICS_ENABLED=true` 时暴露 `GET /metrics`（文本格式 0.0.4），含请求量、延迟直方图、在途请求、限流命中、慢 SQL 计数；按路由模板聚合避免高基数，零第三方依赖。
- **质量门禁**：`ruff check .` 全仓库零告警；mypy 渐进基线（非阻断）；coverage 回归底线 70%（当前 73%）；GitHub Actions CI（3.12–3.15 × Ubuntu/Windows）；每周上游 canary 工作流。
- **上游兼容护栏**：`router/compat.py` 集中封装 FastAPI 内部路由结构（`_IncludedRouter`），配套内部结构哨兵测试。
- **可安装发行包**：`pyproject.toml`（PEP 621）支持 `uv sync --extra dev` 与 `pip install -e ".[dev]"`；新增 `thinkpython` 控制台入口（等价于 `python think.py`）。

### 修复

- `think.py make-crud` 生成的 Service 模板中 f-string 未转义，生成时抛 `NameError: name 'k' is not defined`。

### 其他

- 400+ 处代码按 ruff 现代化（`typing.List/Optional` → PEP 585/604、移除未使用导入、异常链 `raise ... from`、`zip(strict=)` 等）。
- README、入门与部署文档同步 Python 3.12+ / uv 安装方式；`docs/config.md`、`docs/api-contract.md` 补充版本化与可观测性说明。
- 新增迁移指南：[docs/migration-2.0.md](docs/migration-2.0.md)。

## [1.0.0]

1.x 系列的最终形态（无独立 CHANGELOG 记录；能力与决策见 `docs/architecture-decisions.md` 的 Wave 0–11）。
