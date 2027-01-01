"""FastAPI / Starlette 上游兼容适配层。

本模块是框架中**唯一**集中访问 FastAPI 内部路由结构的地方。
目的：
1. 上游（FastAPI 0.141 起 include_router 改为 ``_IncludedRouter`` 包装；
   0.168.5 又重构了 included router 的缓存与候选路径）再次调整内部结构时，
   只需要改这一个文件，而不是在 auth_middleware / CLI / 测试里到处找；
2. ``tests/test_wave14.py`` 对这里依赖的内部属性做契约测试——上游一旦变化，
   测试立刻失败并提示升级适配层，而不是线上悄悄算错路由前缀。

当前适配约定（FastAPI 0.170.x / Starlette 1.11.x 实测）：
- ``app.routes`` 中出现的是 ``_IncludedRouter`` 包装对象；
- 真实子路由在 ``original_router``（一个 APIRouter）的 ``routes`` 上；
- 本次 include 的 URL 前缀在 ``include_context.prefix``；
- 旧版本（0.115 ~ 0.140）没有该包装，路由本身就是扁平的，本模块同样兼容。
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

# 私有属性名集中声明，便于上游升级时快速定位与修改
_ATTR_ORIGINAL_ROUTER = "original_router"
_ATTR_INCLUDE_CONTEXT = "include_context"
_ATTR_PREFIX = "prefix"


def _unwrap_included_router(route: Any) -> tuple[Any, str] | None:
    """若 route 是 FastAPI 的嵌套路由包装器，返回 (original_router, prefix)。

    非包装器返回 None，由调用方当作普通叶子路由处理。
    """
    original = getattr(route, _ATTR_ORIGINAL_ROUTER, None)
    if original is None:
        return None
    ctx = getattr(route, _ATTR_INCLUDE_CONTEXT, None)
    prefix = getattr(ctx, _ATTR_PREFIX, "") or ""
    return original, prefix


def iter_flat_routes(routes: Any, prefix: str = "") -> Iterator[tuple[Any, str]]:
    """递归展平路由列表（兼容 FastAPI 新旧版本的嵌套路由结构）

    Args:
        routes: 路由列表（如 ``app.routes``）
        prefix: 递归过程中累积的 URL 前缀（外部调用无需传参）

    Yields:
        ``(route, prefix)``：路由对象与其累积前缀，完整访问路径为 ``prefix + route.path``
    """
    for route in routes:
        unwrapped = _unwrap_included_router(route)
        if unwrapped is not None:
            original, sub_prefix = unwrapped
            yield from iter_flat_routes(original.routes, prefix + sub_prefix)
        else:
            yield route, prefix
