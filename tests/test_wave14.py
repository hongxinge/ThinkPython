"""Wave 14 回归测试：上游兼容护栏。

1. 路由展平结果必须与 FastAPI 自己生成的 OpenAPI 路径集合一致（以公开契约为锚）；
2. 嵌套多层 include_router（含多级 prefix）必须正确累积前缀；
3. 对 FastAPI 内部结构做强假设检测——上游一旦改动，本测试立即失败并提示升级
   ``router/compat.py``；
4. 兼容旧版本扁平路由（无包装器的普通对象）。
"""
from types import SimpleNamespace

from fastapi import APIRouter, FastAPI

from router import iter_flat_routes


def _flatten_paths(app: FastAPI) -> set[str]:
    paths = set()
    for route, prefix in iter_flat_routes(app.routes):
        if hasattr(route, "methods"):
            paths.add(f"{prefix}{route.path}")
    return paths


def test_nested_included_router_flattening_matches_openapi():
    app = FastAPI()
    inner = APIRouter(prefix="/inner")
    inner.add_api_route("/leaf", lambda: None, methods=["GET"])

    middle = APIRouter(prefix="/middle")
    middle.include_router(inner)

    app.include_router(middle, prefix="/root")

    assert "/root/middle/inner/leaf" in _flatten_paths(app)
    assert set(app.openapi()["paths"]) == {"/root/middle/inner/leaf"}


def test_real_app_flattened_paths_cover_openapi():
    from main import create_app

    app = create_app()
    flat = _flatten_paths(app)
    openapi_paths = set(app.openapi()["paths"])
    missing = openapi_paths - flat
    assert not missing, f"iter_flat_routes 漏掉这些 OpenAPI 路径: {missing}"
    assert len(flat) > 0


def test_fastapi_internal_router_contract():
    """FastAPI 内部结构哨兵：变化时需同步更新 router/compat.py。"""
    app = FastAPI()
    router = APIRouter()
    router.add_api_route("/y", lambda: None, methods=["GET"])
    app.include_router(router, prefix="/x")

    included = [r for r in app.routes if getattr(r, "original_router", None) is not None]
    assert included, (
        "FastAPI 路由结构已变化：app.routes 中不再有带 original_router 的包装器，"
        "请检查 router/compat.py 并同步本测试"
    )
    wrapper = included[0]
    assert hasattr(wrapper, "include_context"), "FastAPI 移除了 include_context，请更新 router/compat.py"
    assert wrapper.include_context.prefix == "/x", "include_context.prefix 语义变化，请更新 router/compat.py"


def test_iter_flat_routes_supports_legacy_flat_routes():
    legacy = [SimpleNamespace(path="/a"), SimpleNamespace(path="/b")]
    assert list(iter_flat_routes(legacy)) == [(legacy[0], ""), (legacy[1], "")]
