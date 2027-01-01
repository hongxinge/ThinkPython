# 从 1.x 升级到 2.0

2.0.0 是框架的代际升级版本：**发行基线（Python 3.12+、依赖上界、pyproject/uv）**、**质量门禁（ruff/mypy/coverage/CI）**与**两项客户端 API 平台能力（API 版本化、Prometheus 指标）**。

好消息：**默认行为保持不变**——`API_VERSIONING_ENABLED`、`METRICS_ENABLED` 默认均为 `false`；`{code, message, data}` 响应契约、认证头、错误码、路由前缀规则均未改动。升级的主要成本是运行环境与依赖版本。

## 1. 升级前检查清单

| 项目 | 1.x | 2.0 | 需要做什么 |
|---|---|---|---|
| Python | 3.8+（名义） | **3.12+** | 升级运行环境 / CI 镜像 |
| 依赖声明 | `requirements.txt` | `pyproject.toml` + `uv.lock`（`requirements*.txt` 为导出） | 改用 `uv sync` 或重新 `pip install -r requirements-dev.txt` |
| pytest 配置 | `pytest.ini` | `pyproject.toml` | 若你有自定义 `pytest.ini`，把配置合并到 `pyproject.toml` |
| 测试客户端 | httpx | httpx2（dev） | 无需改代码；安装 dev 依赖后不再出现 StarletteTestClient 告警 |
| FastAPI / SQLAlchemy 等 | 任意 0.115+ / 2.0+ | 最新实测线 + 上界 | 重新安装依赖，勿手工混用旧版本 |

## 2. 升级步骤

```bash
# 1) 确认 Python 版本 >= 3.12
python --version

# 2) 方式一：uv（推荐，按 uv.lock 精确复现）
uv sync --extra dev

# 方式二：pip
pip install -r requirements-dev.txt      # 生产：pip install -r requirements.txt -r requirements-prod.txt

# 3) 全量验证（框架自带测试可作基线）
pytest -q
ruff check .

# 4) 启动并做健康检查
python think.py list-routes
python think.py run
curl http://127.0.0.1:8000/health
```

> 若你的项目是从本仓库克隆的模板，直接按上面安装即可；若把框架代码内嵌到自有工程，请同步 `pyproject.toml` 中的依赖版本约束。

## 3. 代码兼容性说明

以下接口在 2.0 中保持向后兼容，**无需改业务代码**：

- `from router import iter_flat_routes` 仍然可用（实现迁至 `router/compat.py` 并 re-export）；
- `BaseController.router` 变为 `VersionedRouter`，它是 `APIRouter` 的子类；默认开关关闭时行为与原 `APIRouter` 完全一致；
- 所有控制器路由、中间件顺序、认证/限流/幂等/响应契约均未变化；
- `make-crud` 生成代码的模板修复属于缺陷修复，不改变接口契约。

如自行扩展过以下内容，请留意：

- 自定义了 `pytest.ini`：已被移除，请把 `[pytest]` 段落合并进 `pyproject.toml` 的 `[tool.pytest.ini_options]`；
- 自行覆盖过 FastAPI 内部路由结构（`original_router` / `include_context`）：统一改用 `router.compat.iter_flat_routes`；
- 在代码里 `import` 过 `core.base_controller` 的 router 类型做 `isinstance` 判断：`VersionedRouter` 是子类，无需改。

## 4. 可选能力（按需开启）

### 4.1 API 版本化

```env
API_VERSIONING_ENABLED=true
API_DEFAULT_VERSION=1
```

```python
from core.versioning import api_version

@self.router.get("/profile")
@api_version("1", "2")
async def get_profile(): ...
```

- 多模块模式下注册为 `/api/v1/profile`、`/api/v2/profile`；单模块模式为 `/v1/profile`、`/v2/profile`；
- 弃用旧版本：`@api_version("1", deprecated=True, sunset="2027-06-30")`，响应自动带 `Deprecation` / `Sunset` 头，OpenAPI 标 `deprecated: true`。

详见 [config.md](config.md) 的「API 版本化」。

### 4.2 Prometheus 指标

```env
METRICS_ENABLED=true
```

- 暴露 `GET /metrics`（`text/plain; version=0.0.4`）；
- 指标按路由模板聚合（低基数）：`thinkpython_http_requests_total`、`thinkpython_http_request_duration_seconds`、`thinkpython_http_requests_in_flight`、`thinkpython_rate_limit_hits_total`、`thinkpython_db_slow_queries_total`；
- **生产环境请由网关限制 `/metrics` 仅内网访问**。

## 5. 回退

- 未开启新能力时，回退到 1.x 只需恢复旧依赖清单与 Python 环境，无数据迁移；
- 开启了版本化/指标：关闭对应环境变量并移除 `@api_version` 装饰器 即可回到原路径；`/metrics` 随开关关闭而消失。

## 6. 已知限制

- ~~mypy 目前为基线报告（43 errors）~~ **已在 2.1.0 清零并升为 CI 阻断门禁**（Wave 18）；
- API 版本化仅支持路径段方式（`/v{n}`），不支持 Header / 媒体类型协商；OpenAPI 同时列出所有版本路径（Header 协商经 D0 判据评估后暂不实现，见 ADR Wave 19）；
- ~~指标为进程内统计，不含 trace / OpenTelemetry 导出~~ **trace 已在 2.1.0 以可选 extra 补齐**（`pip install 'thinkpython[observability]'`，默认关闭）；指标仍为进程内统计（多 worker 各自计数）；
- SQL Server 仍未实机验证，驱动保持可选安装。
