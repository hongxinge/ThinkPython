"""Wave 15 回归测试：API 版本化（路径段 + 弃用信号）"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from config.app import APP_CONFIG
from core.base_controller import BaseController
from core.versioning import VersionedRouter, api_version


@pytest.fixture
def versioning(monkeypatch):
    """切换版本的开关；在注册路由之前调用。"""

    def _set(enabled: bool = True, default: str = "1") -> None:
        monkeypatch.setitem(APP_CONFIG, "api_versioning", enabled)
        monkeypatch.setitem(APP_CONFIG, "api_default_version", default)

    return _set


def test_disabled_keeps_original_path(versioning):
    versioning(False)
    router = VersionedRouter()

    @router.get("/items")
    @api_version("2")
    async def items():
        return {"ok": True}

    app = FastAPI()
    app.include_router(router, prefix="/api")

    with TestClient(app) as client:
        resp = client.get("/api/items")
        assert resp.status_code == 200
        assert "api-version" not in resp.headers
        assert client.get("/api/v2/items").status_code == 404


def test_multi_version_and_unmarked_default(versioning):
    versioning(True)
    router = VersionedRouter()

    @router.get("/profile")
    @api_version("1", "2")
    async def profile():
        return {"ok": True}

    @router.get("/default")
    async def default_route():
        return {"ok": True}

    app = FastAPI()
    app.include_router(router, prefix="/api")

    with TestClient(app) as client:
        r1 = client.get("/api/v1/profile")
        r2 = client.get("/api/v2/profile")
        assert r1.status_code == 200 and r1.headers["api-version"] == "1"
        assert r2.status_code == 200 and r2.headers["api-version"] == "2"
        assert client.get("/api/profile").status_code == 404

        default_resp = client.get("/api/v1/default")
        assert default_resp.status_code == 200
        assert default_resp.headers["api-version"] == "1"


def test_deprecated_version_headers_and_openapi(versioning):
    versioning(True)
    router = VersionedRouter()

    @router.get("/legacy")
    @api_version("1", deprecated=True, sunset="2027-06-30", link="https://example.com/migrate")
    async def legacy():
        return {"ok": True}

    app = FastAPI()
    app.include_router(router, prefix="/api")

    with TestClient(app) as client:
        resp = client.get("/api/v1/legacy")

    assert resp.status_code == 200
    assert resp.headers["Deprecation"] == "true"
    assert resp.headers["Sunset"] == "2027-06-30"
    assert resp.headers["Link"] == '<https://example.com/migrate>; rel="deprecation"'
    assert resp.headers["api-version"] == "1"

    schema = app.openapi()
    assert schema["paths"]["/api/v1/legacy"]["get"]["deprecated"] is True


def test_base_controller_routes_participate(versioning):
    versioning(True)

    class DemoController(BaseController):
        def __init__(self):
            super().__init__()
            self._setup_routes()

        def _setup_routes(self):
            @self.router.get("/demo")
            @api_version("1", "2")
            async def demo():
                return self.success(data={"ok": True})

    app = FastAPI()
    app.include_router(DemoController().router, prefix="/api")

    with TestClient(app) as client:
        v1 = client.get("/api/v1/demo")
        v2 = client.get("/api/v2/demo")
    assert v1.status_code == 200 and v1.json()["code"] == 200
    assert v2.status_code == 200 and v2.json()["code"] == 200


def test_api_version_requires_at_least_one_version():
    with pytest.raises(ValueError):
        api_version()
