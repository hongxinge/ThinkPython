"""轻量 Prometheus 指标（零第三方依赖）

为什么自己写而不是引入 prometheus_client：
- 只需要「请求量 / 延迟直方图 / 在途请求 / 限流命中 / 慢 SQL」五组指标，
  避免为可选能力给所有用户增加运行依赖；
- 输出为 Prometheus 文本格式（exposition format 0.0.4），任何 Prometheus /
  VictoriaMetrics / OpenTelemetry Collector 均可直接抓取。

基数控制（关键）：
- 延迟与请求量以「路由模板」为标签（如 ``/api/v1/users/{user_id}``），
  而不是原始路径；未匹配到路由的请求统一记为 ``unmatched``，避免 404 扫描
  制造海量时间序列；
- 不带任何用户输入作为标签值。

默认关闭：``METRICS_ENABLED=false``；开启后由 ``main.create_app`` 挂载
``MetricsMiddleware`` 并暴露 ``GET /metrics``。
"""
from __future__ import annotations

import threading
import time
from typing import Any

# Prometheus 推荐直方图桶（秒），覆盖 5ms ~ 10s
_BUCKETS: tuple[float, ...] = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _escape_label(value: str) -> str:
    """转义 Prometheus 标签值中的特殊字符"""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsRegistry:
    """线程安全的进程内指标注册表

    注意：多 worker（Gunicorn）部署时每个 worker 各自计数，Prometheus 抓取
    时由服务发现分别抓取各 worker 或由网关聚合；这是进程内指标的预期行为。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight = 0
        self._request_counts: dict[tuple[str, str, str], int] = {}
        self._histograms: dict[tuple[str, str], dict[str, Any]] = {}
        self._rate_limit_hits = 0
        self._slow_queries = 0

    def inc_inflight(self) -> None:
        with self._lock:
            self._inflight += 1

    def dec_inflight(self) -> None:
        with self._lock:
            self._inflight -= 1

    def observe(self, method: str, route: str, status: int, duration: float) -> None:
        """记录一次 HTTP 请求的结果与耗时（秒）"""
        with self._lock:
            count_key = (method, route, str(status))
            self._request_counts[count_key] = self._request_counts.get(count_key, 0) + 1

            hist_key = (method, route)
            hist = self._histograms.get(hist_key)
            if hist is None:
                hist = {
                    "count": 0,
                    "sum": 0.0,
                    "buckets": [0] * len(_BUCKETS),
                }
                self._histograms[hist_key] = hist
            hist["count"] += 1
            hist["sum"] += duration
            for index, upper_bound in enumerate(_BUCKETS):
                if duration <= upper_bound:
                    hist["buckets"][index] += 1

    def inc_rate_limited(self) -> None:
        with self._lock:
            self._rate_limit_hits += 1

    def inc_slow_query(self) -> None:
        with self._lock:
            self._slow_queries += 1

    def reset(self) -> None:
        """清空全部指标（主要供测试使用）"""
        with self._lock:
            self._inflight = 0
            self._request_counts.clear()
            self._histograms.clear()
            self._rate_limit_hits = 0
            self._slow_queries = 0

    def render(self) -> str:
        """渲染为 Prometheus 文本格式"""
        with self._lock:
            counts = dict(self._request_counts)
            histograms = {
                key: (item["count"], item["sum"], list(item["buckets"]))
                for key, item in self._histograms.items()
            }
            inflight = self._inflight
            rate_limited = self._rate_limit_hits
            slow_queries = self._slow_queries

        lines: list[str] = []
        lines.append("# HELP thinkpython_http_requests_total HTTP 请求总数（按方法、路由模板、状态码）")
        lines.append("# TYPE thinkpython_http_requests_total counter")
        for (method, route, status), value in sorted(counts.items()):
            labels = (
                f'method="{_escape_label(method)}",'
                f'route="{_escape_label(route)}",'
                f'status="{_escape_label(status)}"'
            )
            lines.append(f"thinkpython_http_requests_total{{{labels}}} {value}")

        lines.append("# HELP thinkpython_http_request_duration_seconds HTTP 请求耗时（秒）")
        lines.append("# TYPE thinkpython_http_request_duration_seconds histogram")
        for (method, route), (count, total, buckets) in sorted(histograms.items()):
            base = f'method="{_escape_label(method)}",route="{_escape_label(route)}"'
            cumulative = 0
            for upper_bound, bucket_value in zip(_BUCKETS, buckets, strict=True):
                cumulative += bucket_value
                lines.append(
                    f"thinkpython_http_request_duration_seconds_bucket"
                    f'{{{base},le="{upper_bound}"}} {cumulative}'
                )
            lines.append(
                f"thinkpython_http_request_duration_seconds_bucket"
                f'{{{base},le="+Inf"}} {count}'
            )
            lines.append(
                f"thinkpython_http_request_duration_seconds_sum{{{base}}} {total}"
            )
            lines.append(
                f"thinkpython_http_request_duration_seconds_count{{{base}}} {count}"
            )

        lines.append("# HELP thinkpython_http_requests_in_flight 当前正在处理的 HTTP 请求数")
        lines.append("# TYPE thinkpython_http_requests_in_flight gauge")
        lines.append(f"thinkpython_http_requests_in_flight {inflight}")

        lines.append("# HELP thinkpython_rate_limit_hits_total 触发限流拒绝的请求总数")
        lines.append("# TYPE thinkpython_rate_limit_hits_total counter")
        lines.append(f"thinkpython_rate_limit_hits_total {rate_limited}")

        lines.append("# HELP thinkpython_db_slow_queries_total 超过阈值的慢 SQL 总数")
        lines.append("# TYPE thinkpython_db_slow_queries_total counter")
        lines.append(f"thinkpython_db_slow_queries_total {slow_queries}")

        return "\n".join(lines) + "\n"


_registry = MetricsRegistry()


def get_metrics() -> MetricsRegistry:
    """获取进程级指标注册表单例"""
    return _registry


def render_metrics() -> str:
    return _registry.render()


def build_route_label_map(app: Any) -> dict[int, str]:
    """构建 ``id(route) -> 路由模板`` 映射（包含所有嵌套 router 的前缀）"""
    from router.compat import iter_flat_routes

    labels: dict[int, str] = {}
    for route, prefix in iter_flat_routes(getattr(app, "routes", [])):
        if not hasattr(route, "methods"):
            continue
        path = getattr(route, "path_format", None) or getattr(route, "path", "")
        labels[id(route)] = f"{prefix}{path}" if prefix else path
    return labels


class MetricsMiddleware:
    """纯 ASGI 指标中间件：覆盖所有 HTTP 请求（含被其他中间件拦截的请求）"""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.registry = get_metrics()
        self._labels: dict[int, str] | None = None

    def _route_label(self, scope: dict[str, Any]) -> str:
        route = scope.get("route")
        if route is None:
            return "unmatched"
        if self._labels is None:
            app = scope.get("app")
            self._labels = build_route_label_map(app) if app is not None else {}
        label = self._labels.get(id(route))
        if label:
            return label
        # 兜底：仍使用路由模板而不是原始 URL，避免高基数
        return getattr(route, "path_format", None) or "unmatched"

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        registry = self.registry
        registry.inc_inflight()
        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message.get("type") == "http.response.start":
                status_code = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration = time.perf_counter() - started
            try:
                registry.observe(
                    method=scope.get("method", "GET"),
                    route=self._route_label(scope),
                    status=status_code,
                    duration=duration,
                )
            finally:
                registry.dec_inflight()


__all__ = [
    "MetricsRegistry",
    "MetricsMiddleware",
    "build_route_label_map",
    "get_metrics",
    "render_metrics",
]
