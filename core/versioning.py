"""API 版本化（路径段 + 弃用信号）

设计目标（面向客户端 API）：
1. 同一业务接口可同时服务多个版本（如 ``/api/v1/...`` 与 ``/api/v2/...``），
   客户端按版本升级，服务端渐进迁移；
2. 旧版本可标记弃用：响应自动带 ``Deprecation`` / ``Sunset`` / ``Link`` 头，
   OpenAPI 对应 operation 标记 ``deprecated: true``，客户端 SDK 可据此告警；
3. 未开启时不改变任何现有路径（默认 ``API_VERSIONING_ENABLED=false``），
   已有 1.x 路由行为完全不变。

用法（装饰器必须紧贴函数，放在路由装饰器内层）::

    class UserController(BaseController):
        def _setup_routes(self):
            @self.router.get("/users")
            @api_version("1", "2")
            async def list_users(): ...

            @self.router.get("/users")
            @api_version("1", deprecated=True, sunset="2027-06-30")
            async def list_users_v1(): ...

开启后，多模块模式的 ``/api`` 模块 + 上述路由会注册为 ``/api/v1/users``、
``/api/v2/users``；未标注版本的路由自动归入 ``API_DEFAULT_VERSION``。
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from fastapi import APIRouter, Request, Response
from fastapi.routing import APIRoute

from config.app import APP_CONFIG

_META_ATTR = "__api_version_meta__"


@dataclass(frozen=True)
class ApiVersionMeta:
    """路由版本元数据（由 ``@api_version`` 写入 endpoint 函数属性）"""

    versions: tuple[str, ...]
    deprecated: bool = False
    sunset: str | None = None
    link: str | None = None


def api_version(
    *versions: str,
    deprecated: bool = False,
    sunset: str | None = None,
    link: str | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """声明路由所属的 API 版本。

    Args:
        *versions: 一个或多个版本号（字符串，如 ``"1"``、``"2"``）
        deprecated: 该路由是否已弃用（响应带 ``Deprecation: true``，OpenAPI 标记 deprecated）
        sunset: 计划下线日期（``Sunset`` 响应头原样输出，建议用 HTTP-date 或 ISO 日期）
        link: 迁移文档地址（写入 ``Link: <url>; rel="deprecation"``）

    Raises:
        ValueError: 未提供任何版本号
    """
    if not versions:
        raise ValueError("api_version 至少需要一个版本号，例如 @api_version('1')")
    meta = ApiVersionMeta(
        versions=tuple(str(v) for v in versions),
        deprecated=deprecated,
        sunset=sunset,
        link=link,
    )

    def decorator(endpoint: Callable[..., Any]) -> Callable[..., Any]:
        setattr(endpoint, _META_ATTR, meta)
        return endpoint

    return decorator


def _versioning_enabled() -> bool:
    return bool(APP_CONFIG.get("api_versioning"))


def _default_version() -> str:
    return str(APP_CONFIG.get("api_default_version") or "1")


def _versioned_path(version: str, path: str) -> str:
    """把路径改挂到 /v{version} 前缀下"""
    if not path.startswith("/"):
        path = "/" + path
    if path == "/":
        return f"/v{version}"
    return f"/v{version}{path}"


def _headers_for(version: str, meta: ApiVersionMeta) -> dict[str, str]:
    headers = {"API-Version": version}
    if meta.deprecated:
        headers["Deprecation"] = "true"
        if meta.sunset:
            headers["Sunset"] = meta.sunset
        if meta.link:
            headers["Link"] = f'<{meta.link}>; rel="deprecation"'
    return headers


class VersionedRoute(APIRoute):
    """带版本响应头的 APIRoute。

    由 :class:`VersionedRouter` 在注册时写入 ``api_version_headers``；
    为空时与原 APIRoute 行为一致。
    """

    api_version: str | None = None
    api_version_headers: dict[str, str] = {}

    def get_route_handler(self) -> Callable[[Request], Any]:
        original_handler = super().get_route_handler()
        headers = dict(getattr(self, "api_version_headers", None) or {})
        if not headers:
            return original_handler

        async def handler(request: Request) -> Response:
            response = await original_handler(request)
            for key, value in headers.items():
                response.headers[key] = value
            return response

        return handler


class VersionedRouter(APIRouter):
    """支持 API 版本化的 APIRouter。

    开启 ``API_VERSIONING_ENABLED`` 后：
    - 带 ``@api_version(...)`` 的 endpoint 会按每个版本各注册一条路由（前缀 ``/v{n}``）；
    - 未标注的 endpoint 归入 ``API_DEFAULT_VERSION``；
    - 关闭时与原 APIRouter 完全一致。
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("route_class", VersionedRoute)
        super().__init__(*args, **kwargs)

    def add_api_route(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        if not _versioning_enabled():
            super().add_api_route(path, endpoint, **kwargs)
            return

        meta: ApiVersionMeta | None = getattr(endpoint, _META_ATTR, None)
        if meta is None:
            meta = ApiVersionMeta(versions=(_default_version(),))

        for version in meta.versions:
            route_kwargs = dict(kwargs)
            if meta.deprecated:
                route_kwargs["deprecated"] = True
            super().add_api_route(_versioned_path(version, path), endpoint, **route_kwargs)
            route = cast(Any, self.routes[-1])  # 动态挂载版本元数据
            route.api_version = version
            route.api_version_headers = _headers_for(version, meta)


__all__ = ["api_version", "ApiVersionMeta", "VersionedRoute", "VersionedRouter"]
