"""
集成测试的"地基"：数据库夹具。只对 tests/integration/ 下的测试生效。

★ 为什么单元测试不需要这些？
--------------------------
单元测试测的是"规则算得对不对"（比如库存公式），
它们是纯函数，不碰数据库、不发 HTTP，所以放在 tests/ 根目录就能跑。

集成测试测的是"系统真的能不能用"，
必须连**真实 PostgreSQL**、走**真实 HTTP 接口**，所以需要这一整套准备：
    建测试库 → 跑迁移 → 重置数据 → 灌种子 → 登录拿令牌

★ 本文件最重要的设计决定：测试用独立的数据库
--------------------------------------------
集成测试会反复执行"清空所有业务表 → 重灌种子数据"。
如果它连的是你的开发库（ivdref），你在 /docs 里手工录入的数据会被清空。

所以这里：
    1. 建一个叫 ivdref_test 的独立数据库（不存在就自动创建）
    2. 用 Alembic 把它的表结构迁到最新（顺带证明"迁移脚本真的能用"）
    3. 每个测试跑之前，把这个测试库重置成干净的种子状态

★ 依赖覆盖（dependency_overrides）是什么？
------------------------------------------
FastAPI 的接口都是通过 Depends(get_db) 拿数据库会话的。
app.dependency_overrides 是一个字典，键是"原来的依赖函数"，
值是"替换成的新函数"。登记之后，FastAPI 每次要 get_db，
都会改调我们给的新函数——于是所有接口就都连到测试库上了。

好处是：**业务代码一行都不用改**，测试就能指向另一个数据库。
这是"面向接口编程"带来的可测试性，也是依赖注入最实用的价值。
"""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from tests.conftest import PROJECT_ROOT

# 测试专用数据库名。改这个名字就能换库，不会碰到开发库。
TEST_DB_NAME = "ivdref_test"


def _base_url() -> str:
    """从开发库连接串推导出测试库连接串。

    开发库：postgresql+psycopg://postgres:postgres@localhost:5432/ivdref
    测试库：postgresql+psycopg://postgres:postgres@localhost:5432/ivdref_test
              └──────── 前面这些（协议/账号/主机/端口）完全一样 ────────┘

    ★ 只换最后的库名，其余不动——这样测试库和开发库在同一个 PostgreSQL 实例里，
      你不需要额外再起一个容器。
    """
    from app.config import settings

    url = settings.database_url
    head, _, _tail = url.rpartition("/")
    return f"{head}/{TEST_DB_NAME}"


def _admin_url() -> str:
    """连到 postgres 这个"管理库"的连接串。

    ★ 为什么不能直接连测试库去建它？
    因为数据库不存在时你根本连不上它。PostgreSQL 规定：
    要新建数据库，必须先连上**另一个已经存在的库**。
    postgres 是 PostgreSQL 安装时自带的默认库，我们拿它当"入口"。
    """
    url = _base_url()
    head, _, _tail = url.rpartition("/")
    return f"{head}/postgres"


@pytest.fixture(scope="session")
def test_database_url() -> Generator[str, None, None]:
    """整个测试会话只跑一次：确保测试库存在，并把它迁移到最新结构。

    ★ scope="session" 是什么意思？
    fixture 有生命周期（scope）：
        function  每个测试函数重跑一次（默认）
        class     每个测试类一次
        module    每个测试文件一次
        session   整个 pytest 进程只跑一次

    建库 + 跑迁移很慢（要几秒），所以用 session：
    100 个测试共用一个建好的库，而不是建 100 次。
    而"重置数据"很快，所以下面那个 fixture 用 function（每个测试都重置）。
    """
    from alembic import command
    from alembic.config import Config

    # ---------- 1. 建库（不存在才建） ----------
    # isolation_level="AUTOCOMMIT"：CREATE DATABASE 不能放在事务里，
    # 必须让它独立执行。普通连接默认会包一层事务，所以要显式关掉。
    admin_engine = create_engine(_admin_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": TEST_DB_NAME},
            ).scalar()
            if exists:
                print(f"\n[conftest] 测试库 {TEST_DB_NAME} 已存在，跳过创建。")
            else:
                # 库名不能当参数传（SQL 语法不允许），所以用 f-string 拼。
                # 这里的库名是我们自己写死的常量，不是用户输入，没有注入风险。
                conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
                print(f"\n[conftest] 已创建测试库 {TEST_DB_NAME}。")
    finally:
        admin_engine.dispose()

    # ---------- 2. 跑迁移，把表结构建到最新 ----------
    url = _base_url()
    # 告诉 alembic/env.py：这次连测试库，不要连开发库
    os.environ["ALEMBIC_DATABASE_URL"] = url
    try:
        alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
        # script_location 是相对路径，换成绝对路径，保证在哪个目录跑都对
        alembic_cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
        command.upgrade(alembic_cfg, "head")
        print("[conftest] 测试库已迁移到最新结构。")
    finally:
        os.environ.pop("ALEMBIC_DATABASE_URL", None)

    yield url

    # 收尾：session 结束时什么都不做——保留测试库，下次跑更快。


@pytest.fixture(scope="session")
def test_engine(test_database_url: str):
    """测试库连接池。整个会话共用一个。"""
    engine = create_engine(test_database_url, pool_pre_ping=True, future=True)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(test_engine) -> Generator[Session, None, None]:
    """给测试用的数据库会话（每个测试一个）。

    用法：在测试函数参数里写 db_session，就能直接查库断言。
    """
    SessionTesting = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    session = SessionTesting()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def fresh_seed(test_engine) -> Generator[None, None, None]:
    """★ 每个测试跑之前，把测试库重置成干净的种子状态。

    autouse=True 表示"不需要在参数里写，pytest 自动对每个测试生效"。

    ★ 为什么每个测试都要重置？
    假设 test_a 做了"入库 6 件"，test_b 直接查库存期望是 0——
    如果不重置，test_b 就会看到 6 而失败。更糟的是：
    测试之间互相依赖后，**单独跑某个测试会失败**、
    **换个执行顺序也会失败**——这种测试没人敢改。
    每次重置 = 每个测试都能独立运行，这是测试的黄金原则。
    """
    import seed as seed_module

    SessionTesting = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    session = SessionTesting()
    try:
        seed_module.reset(session, quiet=True)
        seed_module.seed(session, quiet=True)
    finally:
        session.close()
    yield


@pytest.fixture()
def client(test_engine) -> Generator[TestClient, None, None]:
    """给测试用的 HTTP 客户端。

    ★ TestClient 是什么？为什么不需要先启动 uvicorn？
    ------------------------------------------------
    verify_flow.py 是"真发 HTTP 请求"——它需要服务器在 8000 端口上跑着。
    TestClient 不一样：它**在测试进程内部直接调用你的 FastAPI 应用**，
    模拟一个 HTTP 请求然后拿到响应。中间没有网络、没有端口、没有服务器进程。

    好处：
        - 不用先起服务，`pytest` 一条命令搞定
        - 不会撞端口（多个测试同时跑也不冲突）
        - 跑得快（省掉了网络往返）

    代价：它验证的是"应用逻辑对不对"，而不是"网络配置对不对"。
    真要验证网络层，用 verify_flow.py 那种方式（我们已经有了）。两者互补。
    """
    from app.infra.db import get_db
    from app.main import app

    SessionTesting = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def _override_get_db() -> Generator[Session, None, None]:
        session = SessionTesting()
        try:
            yield session
        finally:
            session.close()

    # ★ 依赖覆盖：让所有接口的 get_db 改用测试库的会话
    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as c:
            yield c
    finally:
        # 必须清掉！否则会污染同一个进程里的其他测试。
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 常用业务数据的夹具：从数据库查出来，避免硬编码 id
# ---------------------------------------------------------------------------


@pytest.fixture()
def ids(db_session: Session) -> dict:
    """从数据库查出种子数据的关键 id。

    ★ 为什么不能写死 warehouse_id = 1？
    因为重置后 Postgres 的自增序列不归零，id 会变成 2、3、4……
    硬编码的测试会莫名其妙全红。从库里查才是稳的。
    """
    from sqlalchemy import select

    from app.models.catalog import Sku
    from app.models.inventory import Warehouse
    from app.models.order import (
        SalesOrder,
        SalesOrderLine,
        SupplyOrder,
        SupplyOrderLine,
    )

    warehouse = db_session.scalar(select(Warehouse))
    sku = db_session.scalar(select(Sku).where(Sku.code == "R-001"))
    supply_order = db_session.scalar(
        select(SupplyOrder).where(SupplyOrder.order_no == "SO-20261217-001")
    )
    supply_line = db_session.scalar(
        select(SupplyOrderLine).where(SupplyOrderLine.order_id == supply_order.id)
    )
    sales_order = db_session.scalar(
        select(SalesOrder).where(SalesOrder.order_no == "PO-20261217-001")
    )
    sales_line = db_session.scalar(
        select(SalesOrderLine).where(SalesOrderLine.order_id == sales_order.id)
    )
    return {
        "warehouse_id": warehouse.id,
        "sku_id": sku.id,
        "supply_order_id": supply_order.id,
        "supply_line_id": supply_line.id,
        "sales_order_id": sales_order.id,
        "sales_line_id": sales_line.id,
    }


@pytest.fixture()
def tokens(client: TestClient) -> dict:
    """登录各类角色，拿到令牌。

    返回一个字典，测试里写 tokens["operator"] 就能拿到操作员令牌。
    """
    from seed import DEV_PASSWORD

    def _login(username: str, role: str | None = None) -> str:
        body: dict = {"username": username, "password": DEV_PASSWORD}
        if role:
            body["role"] = role
        resp = client.post("/auth/login", json=body)
        assert resp.status_code == 200, f"登录失败 {username}: {resp.text}"
        return resp.json()["access_token"]

    return {
        "operator": _login("spd_operator", "operator"),
        "admin": _login("spd_admin", "admin"),
        "vendor": _login("vendor_demo"),
        "hospital": _login("hospital_demo"),
        "merchant": _login("merchant_demo"),
    }
