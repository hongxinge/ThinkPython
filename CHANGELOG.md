# 更新日志

本项目遵循[语义化版本](https://semver.org/lang/zh-CN/)。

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
