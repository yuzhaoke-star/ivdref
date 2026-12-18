"""
数据库连接与会话管理。

这一层解决三个问题：
    1. 连哪个数据库（连接串从环境变量读，不写死在代码里）；
    2. 每次请求怎么拿到一个"会话"（session）；
    3. 事务边界在哪（一个请求一个事务，成功提交、失败回滚）。
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

# ★ 关键：导入模型注册中心。
# 只 import app.models 这一个入口，它保证 16 张表的模型全部被 SQLAlchemy 登记。
# 不写这一行的话，进程里没被显式 import 过的模型（比如 catalog 里的 Sku）
# 不会被注册，外键解析时就会报 NoReferencedTableError。
# 注意这里没有任何"用"它的代码——导入本身就是目的。
import app.models  # noqa: F401

# 审计表 AuditLog 定义在 app/infra/audit.py，不属于 app/models 包，
# 但它同样有外键（actor_id → users.id），所以也要保证被注册。
from app.infra import audit as _audit  # noqa: F401

# create_engine 创建连接池。连接池负责复用数据库连接，避免每次请求都重新建立连接。
# pool_pre_ping=True：每次取连接前先探活，避免拿到已被数据库断开的死连接
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    echo=settings.debug,  # True 时打印每条 SQL，调试用
)

# sessionmaker 是"会话工厂"。一次数据库操作都在一个 Session 里进行。
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖注入用：每个请求分配一个独立的数据库会话。

    工作流程：
        1. 请求进来 → 创建 session
        2. 交给接口处理
        3. 请求结束 → finally 块里关闭 session

    用 yield 而不是 return，是因为这样可以在"交出去"之后继续执行清理代码。
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
