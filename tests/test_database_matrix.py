"""数据库支持矩阵回归：连接串正确性、跨方言 DDL、可选真实连接

设计约束：
- 默认测试**不依赖任何外部数据库**，离线即可跑完（方言 DDL 编译 + URL 解析）；
- 真实连接测试由环境变量 ``TP_TEST_DATABASE_URL`` 显式启用，未提供则跳过，
  不引入 Docker / 容器编排，符合项目的裸机部署约定；
- 集成测试使用独立表 ``tp_itest_items``，测前清理残留、测后删除，不污染外部库。
"""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import mssql, mysql, postgresql, sqlite
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateTable

from config.database import default_db_port, get_database_url, get_sync_database_url


def _config(db_type: str, password: str) -> dict:
    return {
        "type": db_type,
        "username": "u#x",
        "password": password,
        "host": "127.0.0.1",
        "port": default_db_port(db_type),
        "database": "demo",
        "charset": "utf8mb4",
    }


# ==================================================================
# 一、P0：密码特殊字符与默认端口
# ==================================================================

@pytest.mark.parametrize("db_type", ["mysql", "postgresql", "mssql"])
@pytest.mark.parametrize("password", ["pass", "P@ss/2026", "a:b#c%d", "中文密码"])
def test_password_special_chars_round_trip(db_type, password):
    """含 @ / : / # / % / 中文的密码必须原样还原，且迁移 URL 同样不丢字符"""
    url = get_database_url(_config(db_type, password))
    assert make_url(url).password == password, url

    sync_url = get_sync_database_url(url)
    assert make_url(sync_url).password == password, sync_url
    # 用户名含 # 也要能还原
    assert make_url(sync_url).username == "u#x"


@pytest.mark.parametrize(
    "db_type, expected",
    [("mysql", 3306), ("mariadb", 3306), ("postgresql", 5432),
     ("mssql", 1433), ("sqlite", 3306), ("oracle", 3306)],
)
def test_default_port_follows_db_type(db_type, expected):
    """切库后不再需要手工改端口；未知类型回落 3306"""
    assert default_db_port(db_type) == expected


def test_sqlite_paths_are_not_percent_encoded():
    """SQLite 不能走 URL.create：盘符冒号与 :memory: 被编码会导致连不上"""
    for path in [":memory:", "G:/ThinkPython/data/database.db", "./data/database.db"]:
        url = get_database_url({"type": "sqlite", "sqlite_path": path})
        assert "%3A" not in url, url
        assert path in url, url


@pytest.mark.parametrize(
    "async_driver, sync_driver",
    [
        ("mysql+aiomysql", "mysql+pymysql"),
        ("postgresql+asyncpg", "postgresql+psycopg2"),
        ("mssql+aioodbc", "mssql+pyodbc"),
        ("sqlite+aiosqlite", "sqlite"),
    ],
)
def test_sync_driver_mapping(async_driver, sync_driver):
    """Alembic 迁移的同步驱动映射覆盖四种方言"""
    url = f"{async_driver}://u:p@127.0.0.1:1/demo"
    converted = get_sync_database_url(url)
    assert make_url(converted).drivername == sync_driver, converted


# ==================================================================
# 二、P2：离线跨方言 DDL 兼容性（始终运行，不需要真实数据库）
# ==================================================================

@pytest.mark.parametrize(
    "dialect_cls",
    [sqlite.dialect, mysql.dialect, postgresql.dialect, mssql.dialect],
    ids=["sqlite", "mysql", "postgresql", "mssql"],
)
def test_user_table_ddl_compiles_on_all_dialects(dialect_cls):
    """核心表结构能在四种方言下编译出 DDL，不依赖方言专属类型"""
    from app.common.model.user_model import User

    ddl = str(CreateTable(User.__table__).compile(dialect=dialect_cls()))
    for column in ("username", "email", "token_version", "role", "status"):
        assert column in ddl, (dialect_cls, column)


# ==================================================================
# 三、P2：可选真实连接集成测试（显式启用，自建自清理）
# ==================================================================

def _external_test_url() -> str:
    url = os.getenv("TP_TEST_DATABASE_URL")
    if not url:
        pytest.skip("未设置 TP_TEST_DATABASE_URL，跳过真实数据库连接测试")
    return url


@pytest.mark.integration
def test_external_database_connection():
    """提供 TP_TEST_DATABASE_URL 时验证「异步应用链路 + 同步迁移链路」都能连通

    例：
        TP_TEST_DATABASE_URL=mysql+aiomysql://user:pwd@127.0.0.1:3306/demo \\
            pytest tests/test_database_matrix.py -m integration
    """
    url = _external_test_url()

    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine

    async def check_async():
        engine = create_async_engine(url, pool_pre_ping=True)
        try:
            async with engine.connect() as conn:
                assert (await conn.execute(text("SELECT 1"))).scalar() == 1
        finally:
            await engine.dispose()

    asyncio.run(check_async())

    sync_engine = create_engine(get_sync_database_url(url), pool_pre_ping=True)
    try:
        with sync_engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar() == 1
    finally:
        sync_engine.dispose()


@pytest.mark.integration
def test_external_database_crud_and_reflection():
    """真实库上的完整验证：DDL + CRUD + 元数据反射（make-crud 依赖链路）

    使用独立的 ``tp_itest_items`` 表，测前清理残留、测后删除，不污染外部库。
    通过后即可视为该方言从「代码链路已通」升级为「实机验证通过」。
    """
    url = _external_test_url()

    import asyncio
    from datetime import datetime

    from sqlalchemy import (
        Column,
        DateTime,
        Integer,
        MetaData,
        String,
        Table,
        delete,
        func,
        insert,
        select,
        update,
    )
    from sqlalchemy.ext.asyncio import create_async_engine

    from core.inspector import DatabaseInspector

    metadata = MetaData()
    it_table = Table(
        "tp_itest_items",
        metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("name", String(50), nullable=False),
        Column("score", Integer, nullable=True),
        Column("created_at", DateTime, nullable=True),
    )

    async def run():
        engine = create_async_engine(url, pool_pre_ping=True)
        try:
            # DDL：清理上次残留后建表
            async with engine.begin() as conn:
                await conn.run_sync(metadata.drop_all)
                await conn.run_sync(metadata.create_all)

            # CRUD：插入 / 查询 / 更新 / 删除
            async with engine.begin() as conn:
                await conn.execute(
                    insert(it_table).values(name="think", score=95, created_at=datetime.now())
                )
            async with engine.connect() as conn:
                rows = (await conn.execute(select(it_table))).fetchall()
                assert len(rows) == 1
                assert rows[0].name == "think" and rows[0].score == 95
            async with engine.begin() as conn:
                await conn.execute(
                    update(it_table).where(it_table.c.name == "think").values(score=100)
                )
            async with engine.connect() as conn:
                score = (
                    await conn.execute(select(it_table.c.score).where(it_table.c.name == "think"))
                ).scalar()
                assert score == 100
            async with engine.begin() as conn:
                await conn.execute(delete(it_table))
                remaining = (
                    await conn.execute(select(func.count()).select_from(it_table))
                ).scalar()
                assert remaining == 0
        finally:
            await engine.dispose()

        # 反射链路：core/inspector.py（CLI make-crud 的数据来源）
        inspector = DatabaseInspector(db_url=url)
        try:
            await inspector.connect()
            tables = await inspector.get_tables()
            assert "tp_itest_items" in tables
            info = await inspector.get_table_info("tp_itest_items")
            assert {"id", "name", "score", "created_at"} <= {c.name for c in info.columns}
            assert info.primary_keys, "主键反射失败"
            # 表注释反射仅 MySQL 支持，其他方言应优雅降级为 None 而非崩溃
            assert info.comment is None
        finally:
            await inspector.close()

        # 清理：删除测试表
        cleanup = create_async_engine(url, pool_pre_ping=True)
        try:
            async with cleanup.begin() as conn:
                await conn.run_sync(metadata.drop_all)
        finally:
            await cleanup.dispose()

    asyncio.run(run())


# ==================================================================
# 四、方言判定稳健性（密码/库名含方言字样不得误判）
# ==================================================================

@pytest.mark.parametrize(
    "url, expected",
    [
        ("sqlite+aiosqlite:///./data/database.db", "sqlite"),
        ("mysql+aiomysql://u:p%40sqlite@127.0.0.1:3306/sqlite_backup", "mysql"),
        ("postgresql+asyncpg://u:mysql@127.0.0.1:5432/db", "postgresql"),
        ("mssql+aioodbc://u:p@127.0.0.1:1433/db", "mssql"),
        ("sqlite+pysqlite:///:memory:", "sqlite"),
    ],
)
def test_dialect_of_ignores_credentials_and_dbname(url, expected):
    """方言只从驱动前缀取，不受密码/库名里的 sqlite、mysql 字样影响"""
    from config.database import dialect_of

    assert dialect_of(url) == expected


@pytest.mark.parametrize("db_type", ["postgresql", "mssql"])
def test_charset_only_applies_to_mysql(db_type):
    """DB_CHARSET 是 MySQL 专用参数，其他方言的连接串不应携带"""
    url = get_database_url(_config(db_type, "pass"))
    assert "charset=" not in url, url

    mysql_url = get_database_url(_config("mysql", "pass"))
    assert "charset=utf8mb4" in mysql_url
