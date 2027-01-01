"""
ThinkPython 数据库配置文件

本文件负责配置和管理数据库连接参数，支持多种数据库类型：
- SQLite（内置，零配置，适合开发和测试）
- MySQL（通过 aiomysql 异步驱动）
- PostgreSQL（通过 asyncpg 异步驱动）
- SQL Server / MSSQL（通过 aioodbc 异步驱动）

配置原则：
- 优先支持 DATABASE_URL 一行配置（开发者友好）
- 同时兼容独立参数配置（DB_TYPE、DB_HOST、DB_PORT 等）
- 环境变量优先，未配置时使用合理默认值

使用示例：
    # 方式 1：一行 URL 配置（推荐）
    # .env 中设置: DATABASE_URL=sqlite:///data/database.db
    # .env 中设置: DATABASE_URL=mysql+aiomysql://root:pass@localhost:3306/thinkpython?charset=utf8mb4
    # .env 中设置: DATABASE_URL=postgresql+asyncpg://root:pass@localhost:5432/thinkpython
    
    # 方式 2：独立参数配置
    # .env 中设置: DB_TYPE=sqlite, DB_SQLITE_PATH=/path/to/db.sqlite
    
    # 兼容旧的 DATABASE_CONFIG 字典接口（框架内部使用）
    from config.database import DATABASE_CONFIG
    pool_size = DATABASE_CONFIG["pool_size"]
"""
import os
from pathlib import Path
from typing import Any


# ==============================
# 数据库连接配置（支持 URL 或独立参数）
# ==============================

# 优先使用 DATABASE_URL 一行配置（开发者友好）
# 格式: dialect+driver://username:password@host:port/database?params
# 示例: DATABASE_URL=sqlite+aiosqlite:///data/database.db
# 示例: DATABASE_URL=mysql+aiomysql://root:pass@localhost:3306/mydb?charset=utf8mb4
DATABASE_URL = os.getenv("DATABASE_URL", "")

# 数据库类型，支持: mysql, postgresql, sqlite, mssql
DB_TYPE = os.getenv("DB_TYPE", "sqlite")

# 是否启用数据库
DB_ENABLED = os.getenv("DB_ENABLED", "True").lower() == "true"

# MySQL / PostgreSQL / MSSQL 连接参数
DB_HOST = os.getenv("DB_HOST", "127.0.0.1")

# 按数据库类型推导默认端口：只在未显式设置 DB_PORT 时生效。
# 以前恒为 3306，切到 PostgreSQL / SQL Server 不改端口必然连不上。
_DEFAULT_DB_PORTS = {
    "mysql": 3306,
    "mariadb": 3306,
    "postgresql": 5432,
    "mssql": 1433,
}


def default_db_port(db_type: str) -> int:
    """返回该数据库类型的默认端口；未知类型回落到 MySQL 的 3306"""
    return _DEFAULT_DB_PORTS.get(db_type, 3306)


def dialect_of(url: str) -> str:
    """从连接 URL 提取方言名（不含驱动后缀）

    只取 ``://`` 之前的方言段，不解析账号密码与库名。用于替代
    ``"sqlite" in url`` 这类子串判断——密码或库名里恰好含 ``sqlite``
    会把 MySQL 误判成 SQLite，进而跳过连接池配置。

    >>> dialect_of("mysql+aiomysql://u:p%40sqlite@host:3306/db")
    'mysql'
    >>> dialect_of("sqlite+aiosqlite:///./data/database.db")
    'sqlite'
    """
    return url.split("://", 1)[0].split("+", 1)[0].lower()


DB_PORT = int(os.getenv("DB_PORT", str(default_db_port(DB_TYPE))))
DB_NAME = os.getenv("DB_NAME", "thinkpython")
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

# 连接池配置
DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", "10"))
DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", "20"))
DB_POOL_RECYCLE = int(os.getenv("DB_POOL_RECYCLE", "3600"))
DB_POOL_PRE_PING = os.getenv("DB_POOL_PRE_PING", "True").lower() == "true"

# SQLite 专属配置
DB_SQLITE_PATH = os.getenv("DB_SQLITE_PATH", str(Path(__file__).resolve().parent.parent / "data" / "database.db"))

# 其他配置
# 仅 MySQL 分支使用：写进连接串的 charset 参数。
# PostgreSQL / SQL Server / SQLite 的字符集由服务端或驱动决定，此值对它们无效。
DB_CHARSET = os.getenv("DB_CHARSET", "utf8mb4")
DB_ECHO = os.getenv("DB_ECHO", "False").lower() == "true"

# 慢 SQL 阈值（毫秒）：超过该耗时的 SQL 以 WARNING 级别记录，附带 request_id。
# 0 表示关闭。只记录语句与耗时，不记录参数，避免把密码、Token 写进日志。
DB_SLOW_QUERY_MS = int(os.getenv("DB_SLOW_QUERY_MS", "500"))


# ==============================
# 兼容旧接口：DATABASE_CONFIG 字典
# ==============================
# 保留 DATABASE_CONFIG 字典以兼容框架内部已有的引用方式
# 新代码推荐直接使用上面的独立常量

DATABASE_CONFIG = {
    "type": DB_TYPE,
    "enabled": DB_ENABLED,
    "host": DB_HOST,
    "port": DB_PORT,
    "database": DB_NAME,
    "username": DB_USER,
    "password": DB_PASSWORD,
    "pool_size": DB_POOL_SIZE,
    "max_overflow": DB_MAX_OVERFLOW,
    "pool_recycle": DB_POOL_RECYCLE,
    "pool_pre_ping": DB_POOL_PRE_PING,
    "sqlite_path": DB_SQLITE_PATH,
    "charset": DB_CHARSET,
    "echo": DB_ECHO,
    "slow_query_ms": DB_SLOW_QUERY_MS,
}


# 异步驱动 -> 同步驱动映射
# Alembic 的迁移命令在同步上下文中执行，必须使用同步驱动。
# SQLite 的同步驱动（pysqlite）由标准库提供，零额外依赖；
# MySQL 使用 pymysql（aiomysql 已依赖它，无需额外安装）；
# PostgreSQL / MSSQL 的同步驱动属于可选依赖，缺失时给出明确提示。
_SYNC_DRIVER_MAP = {
    "sqlite": "sqlite",
    "mysql": "mysql+pymysql",
    "mariadb": "mariadb+pymysql",
    "postgresql": "postgresql+psycopg2",
    "mssql": "mssql+pyodbc",
}

# 同步驱动的可选依赖安装提示
_SYNC_DRIVER_HINTS = {
    "postgresql": "pip install psycopg2-binary",
    "mssql": "pip install pyodbc",
}


def get_sync_database_url(url: str | None = None) -> str:
    """把应用使用的异步数据库 URL 转换成同步驱动 URL

    Alembic 迁移在同步上下文中运行，直接使用 ``mysql+aiomysql`` 这类异步 URL
    会抛出 ``MissingGreenlet``。此函数负责驱动替换，其余部分（主机、账号、
    密码、库名、查询参数）原样保留，避免手工拼接字符串导致特殊字符转义错误。

    Args:
        url: 待转换的 URL，不传则使用 :func:`get_database_url` 的解析结果

    Returns:
        str: 同步驱动 URL

    Raises:
        ValueError: URL 无法解析，或后端没有已知的同步驱动

    使用示例:
        >>> get_sync_database_url("sqlite+aiosqlite:///./data/database.db")
        'sqlite:///./data/database.db'
        >>> get_sync_database_url("mysql+aiomysql://root:pwd@db:3306/app")
        'mysql+pymysql://root:pwd@db:3306/app'
    """
    # 延迟导入：仅迁移场景需要，避免 config 模块在极简环境下的导入成本
    from sqlalchemy.engine import make_url

    async_url = url or get_database_url()

    try:
        parsed = make_url(async_url)
    except Exception as exc:  # noqa: BLE001 - 统一转换为可读的配置错误
        raise ValueError(f"数据库 URL 无法解析: {async_url}") from exc

    backend = parsed.get_backend_name()
    sync_driver = _SYNC_DRIVER_MAP.get(backend)
    if sync_driver is None:
        raise ValueError(
            f"数据库类型 {backend} 没有配置同步驱动，无法执行 Alembic 迁移。"
            f"请在 config/database.py 的 _SYNC_DRIVER_MAP 中补充映射。"
        )

    if parsed.drivername == sync_driver:
        return async_url

    if backend == "sqlite":
        # SQLite 的 :memory: 与相对路径会被 make_url 重新编码（:memory: -> %3Amemory%3A），
        # 直接替换驱动前缀可以完整保留原始路径写法。
        prefix = f"{parsed.drivername}://"
        if async_url.startswith(prefix):
            return "sqlite://" + async_url[len(prefix):]

    try:
        return parsed.set(drivername=sync_driver).render_as_string(hide_password=False)
    except ModuleNotFoundError as exc:
        hint = _SYNC_DRIVER_HINTS.get(backend, f"pip install {sync_driver}")
        raise ValueError(
            f"执行数据库迁移需要同步驱动 {sync_driver}，请先安装：{hint}"
        ) from exc


def get_database_url(config: dict[str, Any] | None = None) -> str:
    """根据当前数据库配置生成 SQLAlchemy 连接 URL
    
    如果设置了 DATABASE_URL 环境变量，则直接返回该 URL（最高优先级）。
    否则根据 DATABASE_CONFIG 中的参数动态生成 URL。
    
    不同数据库类型对应不同的异步驱动和 URL 格式：
    - SQLite: sqlite+aiosqlite:///path/to/database.db
    - MySQL: mysql+aiomysql://user:pass@host:port/dbname?charset=utf8mb4
    - PostgreSQL: postgresql+asyncpg://user:pass@host:port/dbname
    - MSSQL: mssql+aioodbc://user:pass@host:port/dbname?driver=...

    账号与密码通过 ``sqlalchemy.engine.URL.create`` 构造，特殊字符会被自动
    percent-encode（例如 ``P@ss/2026`` → ``P%40ss%2F2026``），避免 ``@``
    把连接串截断。SQLite 例外：它没有账号密码，且 URL.create 会把 Windows
    盘符冒号与 ``:memory:`` 编码成 ``%3A`` 导致连不上，因此保持路径拼接。
    
    Args:
        config: 自定义配置字典，不传则使用默认的 DATABASE_CONFIG
        
    Returns:
        str: 完整的数据库连接 URL，可直接传给 SQLAlchemy 的 create_async_engine
        
    Raises:
        ValueError: 当传入不支持的数据库类型时抛出
        
    使用示例:
        >>> get_database_url()
        'sqlite+aiosqlite:///G:/ThinkPython/data/database.db'
        
        >>> get_database_url({"type": "mysql", "username": "root", "password": "123",
        ...                   "host": "localhost", "port": 3306, "database": "test",
        ...                   "charset": "utf8mb4"})
        'mysql+aiomysql://root:123@localhost:3306/test?charset=utf8mb4'
    """
    # 最高优先级：DATABASE_URL 一行配置
    if DATABASE_URL:
        return DATABASE_URL
    
    cfg: dict[str, Any] = config or DATABASE_CONFIG
    db_type = cfg["type"]
    
    if db_type == "sqlite":
        # SQLite 使用 aiosqlite 异步驱动，/// 表示绝对路径。
        # 不走 URL.create：它会把 G: 与 :memory: 里的冒号编码成 %3A。
        return f"sqlite+aiosqlite:///{cfg['sqlite_path']}"

    # 先校验类型，避免未知类型在读取账号字段时抛 KeyError 而不是明确的 ValueError
    if db_type not in ("mysql", "postgresql", "mssql"):
        raise ValueError(f"Unsupported database type: {db_type}")

    # 延迟导入，保持 config 模块在极简环境（CLI 帮助、文档生成）下可独立导入
    from sqlalchemy.engine import URL

    common = {
        "username": cfg["username"],
        "password": cfg["password"],
        "host": cfg["host"],
        "port": int(cfg["port"]),
        "database": cfg["database"],
    }

    if db_type == "mysql":
        url = URL.create("mysql+aiomysql", query={"charset": cfg["charset"]}, **common)
    elif db_type == "postgresql":
        url = URL.create("postgresql+asyncpg", **common)
    elif db_type == "mssql":
        url = URL.create(
            "mssql+aioodbc",
            query={"driver": "ODBC Driver 17 for SQL Server"},
            **common,
        )
    else:
        raise ValueError(f"Unsupported database type: {db_type}")

    return url.render_as_string(hide_password=False)
