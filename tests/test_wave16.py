"""Wave 16 回归测试：可观测性指标（Prometheus 文本格式）"""
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from config.app import APP_CONFIG
from core.metrics import MetricsMiddleware, get_metrics, render_metrics


@pytest.mark.asyncio
async def test_metrics_disabled_returns_404(monkeypatch):
    monkeypatch.setitem(APP_CONFIG, "metrics_enabled", False)
    from main import create_app

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/metrics")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_metrics_middleware_labels_and_format():
    get_metrics().reset()
    app = FastAPI()

    @app.get("/things/{item_id}")
    async def get_thing(item_id: int):
        return {"id": item_id}

    app.add_middleware(MetricsMiddleware)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/things/1")).status_code == 200
        assert (await client.get("/things/2")).status_code == 200
        assert (await client.get("/nope")).status_code == 404

    text = render_metrics()
    assert 'thinkpython_http_requests_total{method="GET",route="/things/{item_id}",status="200"} 2' in text
    assert 'route="unmatched",status="404"' in text
    assert "thinkpython_http_request_duration_seconds_bucket{" in text
    assert 'le="+Inf"' in text
    assert 'thinkpython_http_request_duration_seconds_count{method="GET",route="/things/{item_id}"} 2' in text
    assert "thinkpython_http_requests_in_flight 0" in text
    # 低基数约束：原始路径（含具体 id）不得成为标签值
    assert "/things/1" not in text


@pytest.mark.asyncio
async def test_create_app_exposes_metrics_endpoint(monkeypatch):
    monkeypatch.setitem(APP_CONFIG, "metrics_enabled", True)
    get_metrics().reset()
    from main import create_app

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/health")).status_code == 200
        resp = await client.get("/metrics")

    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    assert 'route="/health"' in resp.text
    assert 'status="200"' in resp.text


def test_rate_limit_and_slow_query_counters():
    get_metrics().reset()
    get_metrics().inc_rate_limited()
    get_metrics().inc_slow_query()
    text = render_metrics()
    assert "thinkpython_rate_limit_hits_total 1" in text
    assert "thinkpython_db_slow_queries_total 1" in text
    assert "# TYPE thinkpython_http_requests_total counter" in text
