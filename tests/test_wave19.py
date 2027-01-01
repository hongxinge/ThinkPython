"""Wave 19 回归测试：可选 OpenTelemetry 链路追踪

设计约束：
- opentelemetry-sdk 未安装时整组测试跳过（trace 能力本身是可选 extra）；
- OTel 全局 provider 只允许设置一次，因此测试不调用 init_tracing()，
  而是用局部 TracerProvider + SimpleSpanProcessor + monkeypatch 注入，
  保证用例之间完全隔离、span 同步落盘便于断言；
- 断言核心语义：路由模板命名、状态标记、异常记录、基础设施端点无 span。
"""

import asyncio

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

pytest.importorskip("opentelemetry.sdk")

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

import core.tracing as tracing_mod
from core.tracing import TraceMiddleware


@pytest.fixture()
def exporter(monkeypatch):
    exp = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exp))
    tracer = provider.get_tracer("test")
    monkeypatch.setattr(tracing_mod, "_TRACER", tracer)
    yield exp
    provider.shutdown()
    monkeypatch.setattr(tracing_mod, "_TRACER", None)


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(TraceMiddleware)

    @app.get("/api/users/{user_id}")
    async def get_user(user_id: int):
        return {"id": user_id}

    @app.get("/api/boom")
    async def boom():
        raise ValueError("内部错误")

    @app.get("/health")
    async def health():
        return {"ok": True}

    return app


def test_init_tracing_success_and_idempotent():
    """生产入口：安装了 otel 后 init_tracing 返回 True 且幂等"""
    assert tracing_mod.init_tracing() is True
    assert tracing_mod.init_tracing() is True
    assert tracing_mod.get_tracer() is not None
    # 释放全局 provider，避免 BatchSpanProcessor 在进程退出时向已关闭的
    # stdout 导出（Console 导出器仅用于本用例，未产生 span）
    tracing_mod.shutdown_tracing()


def test_span_named_by_route_template(exporter: InMemorySpanExporter):
    client = TestClient(_app())
    resp = client.get("/api/users/42")
    assert resp.status_code == 200

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]
    # span 名是路由模板，不是具体路径（防高基数）
    assert span.name == "/api/users/{user_id}"
    assert dict(span.attributes)["http.route"] == "/api/users/{user_id}"
    assert dict(span.attributes)["http.request.method"] == "GET"
    assert dict(span.attributes)["http.response.status_code"] == 200
    assert "thinkpython.request_id" in dict(span.attributes)
    assert span.status.status_code is StatusCode.UNSET


def test_error_status_on_client_error(exporter: InMemorySpanExporter):
    app = FastAPI()
    app.add_middleware(TraceMiddleware)

    @app.get("/api/missing")
    async def missing():
        raise HTTPException(status_code=404)

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/api/missing")
    assert resp.status_code == 404

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].status.status_code is StatusCode.ERROR


def test_exception_recorded_and_reraised(exporter: InMemorySpanExporter):
    client = TestClient(_app(), raise_server_exceptions=True)
    with pytest.raises(ValueError, match="内部错误"):
        client.get("/api/boom")

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    span = spans[0]
    assert span.status.status_code is StatusCode.ERROR
    assert span.events, "异常事件未记录"
    assert any(e.name == "exception" for e in span.events)


def test_infra_endpoints_produce_no_span(exporter: InMemorySpanExporter):
    client = TestClient(_app())
    resp = client.get("/health")
    assert resp.status_code == 200
    assert len(exporter.get_finished_spans()) == 0

    resp = client.get("/docs")
    assert resp.status_code == 200
    assert len(exporter.get_finished_spans()) == 0


def test_unmatched_route_uses_low_cardinality_name(exporter: InMemorySpanExporter):
    client = TestClient(_app())
    resp = client.get("/api/definitely-not-exist")
    assert resp.status_code == 404

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "unmatched"


def test_non_http_scope_passthrough(exporter: InMemorySpanExporter):
    """websocket / lifespan scope 直接透传，不产生 span"""

    async def downstream(scope, receive, send):
        pass

    middleware = TraceMiddleware(downstream)
    asyncio.run(middleware({"type": "lifespan"}, None, None))
    assert len(exporter.get_finished_spans()) == 0
