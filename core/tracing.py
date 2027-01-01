"""OpenTelemetry 链路追踪（可选能力，默认关闭）

定位（对齐 ADR D0：面向客户端 API 的排障能力）：
- ``TRACE_ENABLED=false``（默认）时零开销、零依赖，行为与 2.0 完全一致；
- ``TRACE_ENABLED=true`` 时为每个请求产生一个 span，span 名使用**路由模板**
  （如 ``/api/v1/users/{user_id}``）而非具体路径，避免高基数；
- 基础设施端点（/metrics、/health、/docs 等）不产生 span；
- span 属性携带 ``thinkpython.request_id``，与日志、错误响应、慢 SQL 日志
  的 request_id 互相印证，客户端报障时可一站式串联。

依赖与导出：
- 需要安装可选 extra：``pip install 'thinkpython[observability]'``
  （包含 opentelemetry-sdk 与 OTLP/HTTP 导出器）；
- 导出目标按 OpenTelemetry 标准环境变量 ``OTEL_EXPORTER_OTLP_ENDPOINT``
  自动选择：设置了端点走 OTLP/HTTP，否则走 Console 导出器（本地开发用）；
- 采样比例 ``TRACE_SAMPLE_RATIO``（0.0 ~ 1.0，默认 1.0，全量采样）。

使用示例::

    # .env
    TRACE_ENABLED=true
    TRACE_SAMPLE_RATIO=0.1
    OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318/v1/traces
"""
from __future__ import annotations

import os
from typing import Any

from config.app import APP_CONFIG

# 全局 tracer；init_tracing() 成功后非 None
_TRACER: Any | None = None

# 不产生 span 的基础设施端点（与 Prometheus / OpenAPI 文档等高频低价值路径）
_SKIP_PATHS = frozenset({
    "/metrics",
    "/health",
    "/health/ready",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/favicon.ico",
})


def get_tracer() -> Any | None:
    """返回全局 tracer；未初始化（未安装依赖或未开启）时为 None"""
    return _TRACER


def init_tracing(exporter: Any | None = None, processor: Any | None = None) -> bool:
    """初始化全局 TracerProvider

    Args:
        exporter: 测试可注入自定义导出器（如 InMemorySpanExporter）；
            不传时按 OTEL_EXPORTER_OTLP_ENDPOINT 自动选择 OTLP/HTTP 或 Console。
        processor: 测试可注入自定义 SpanProcessor（如 SimpleSpanProcessor，
            同步落盘便于断言）；不传时用 BatchSpanProcessor 包装 exporter。

    Returns:
        bool: 是否初始化成功；未安装 opentelemetry-sdk 时返回 False（不抛错）。
    """
    global _TRACER
    if _TRACER is not None:
        return True
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
    except ImportError:
        return False

    ratio = float(APP_CONFIG.get("tracing_sample_ratio", 1.0))
    ratio = max(0.0, min(ratio, 1.0))
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": os.getenv("OTEL_SERVICE_NAME", "thinkpython")}
        ),
        sampler=ParentBased(TraceIdRatioBased(ratio)),
    )

    if exporter is None:
        endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter()
        else:
            # 未配置采集端点：走 Console 导出器，便于本地开发直接观察 span
            from opentelemetry.sdk.trace.export import ConsoleSpanExporter

            exporter = ConsoleSpanExporter()

    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider.add_span_processor(processor or BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _TRACER = trace.get_tracer("thinkpython")
    return True


def shutdown_tracing() -> None:
    """应用关闭时调用：flush 并释放 provider（幂等）"""
    global _TRACER
    if _TRACER is None:
        return
    try:
        from opentelemetry import trace

        provider = trace.get_tracer_provider()
        shutdown = getattr(provider, "shutdown", None)
        if callable(shutdown):
            shutdown()
    finally:
        _TRACER = None


class TraceMiddleware:
    """纯 ASGI 追踪中间件（无 BaseHTTPMiddleware 流包装开销）

    span 语义：
    - span 名：路由模板（scope["route"].path），未匹配记 unmatched；
    - 状态：4xx/5xx 或异常时标记 ERROR；
    - 异常：record_exception 后原样向上抛出，不吞异常。
    """

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or _TRACER is None:
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path in _SKIP_PATHS:
            await self.app(scope, receive, send)
            return

        from opentelemetry.trace import SpanKind, Status, StatusCode

        from core.context import get_request_id

        with _TRACER.start_as_current_span(
            "unmatched", kind=SpanKind.SERVER, attributes={
                "http.request.method": scope.get("method", ""),
                "url.path": path,
                "thinkpython.request_id": get_request_id() or "",
            }
        ) as span:
            status_code: int | None = None
            try:
                async def send_wrapper(message: dict) -> None:
                    nonlocal status_code
                    if message["type"] == "http.response.start":
                        status_code = message["status"]
                    await send(message)

                await self.app(scope, receive, send_wrapper)

                # 下游路由完成后，scope["route"] 由 Starlette 写入（路由模板）
                route = scope.get("route")
                template = getattr(route, "path", None)
                if template:
                    span.update_name(template)
                    span.set_attribute("http.route", template)
                else:
                    span.update_name("unmatched")

                if status_code is not None:
                    span.set_attribute("http.response.status_code", status_code)
                    if status_code >= 400:
                        span.set_status(Status(StatusCode.ERROR))
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(
                    Status(StatusCode.ERROR, description=str(exc))
                )
                route = scope.get("route")
                template = getattr(route, "path", None)
                if template:
                    span.update_name(template)
                    span.set_attribute("http.route", template)
                raise


__all__ = ["TraceMiddleware", "get_tracer", "init_tracing", "shutdown_tracing"]
