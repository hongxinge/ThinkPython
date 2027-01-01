"""Wave 18 回归测试：mypy 清零过程中的运行时守卫

类型收窄引入了三处显式运行时守卫，未初始化时抛出明确异常
（此前是 AttributeError / TypeError 等隐式崩溃）：

1. BaseService 未设置 model_class → AppException（含 500 错误码）
2. DatabaseInspector 未调用 connect() → RuntimeError
3. RateLimitMiddleware 未调用 init_limiter() → RuntimeError
"""

import pytest

from core.base_service import BaseService
from core.exception import AppException
from core.inspector import DatabaseInspector
from middleware.ratelimit import RateLimitMiddleware


class _FakeModel:
    """仅用于触发 _require_model 的最小占位类型"""


class TestBaseServiceModelGuard:
    """BaseService.model_class 守卫（对应历史缺陷：user_service 未设 model_class）"""

    def _service(self) -> BaseService:
        service = BaseService.__new__(BaseService)  # 跳过 __init__ 的 db 校验
        service.db = None
        return service

    def test_get_by_id_raises(self):
        import asyncio

        service = self._service()
        with pytest.raises(AppException, match="model_class"):
            asyncio.run(service.get_by_id(1))

    def test_get_all_raises(self):
        import asyncio

        service = self._service()
        with pytest.raises(AppException, match="model_class"):
            asyncio.run(service.get_all())

    def test_create_raises(self):
        import asyncio

        service = self._service()
        with pytest.raises(AppException, match="model_class"):
            asyncio.run(service.create({"name": "x"}))

    def test_update_raises(self):
        import asyncio

        service = self._service()
        with pytest.raises(AppException, match="model_class"):
            asyncio.run(service.update(1, {"name": "x"}))


class TestInspectorConnectionGuard:
    """DatabaseInspector 未连接时给出明确错误"""

    def test_require_connected_raises_runtime_error(self):
        inspector = DatabaseInspector()
        with pytest.raises(RuntimeError, match="connect"):
            inspector._require_connected()

    @pytest.mark.asyncio
    async def test_get_tables_without_connect_raises(self):
        inspector = DatabaseInspector()
        with pytest.raises(RuntimeError, match="connect"):
            await inspector.get_tables()


class TestRateLimiterGuard:
    """RateLimitMiddleware 限流器延迟初始化守卫"""

    @pytest.mark.asyncio
    async def test_check_without_init_raises(self):
        middleware = RateLimitMiddleware(rules={"global": {"requests": 10, "period": 60}})
        with pytest.raises(RuntimeError, match="init_limiter"):
            await middleware._check("key:test", rate=1.0, capacity=10)
