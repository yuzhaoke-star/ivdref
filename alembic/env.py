"""
Alembic 运行环境。

这个文件在执行迁移命令时被 Alembic 自动加载，负责：
    1. 把项目配置（数据库连接串）传给 Alembic
    2. 把 SQLAlchemy 模型注册给 Alembic，这样它才能对比出差异

不需要手动运行它。
"""

from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import settings

# 导入 Base 和所有模型——必须全部导入，否则 Alembic 扫描不到这些表，
# 就无法生成对应的迁移。
# 这里直接 import app.models（模型注册中心），由它保证所有模型都被注册，
# 这样以后新增模型时不需要再回来改这个文件，也不会漏。
from app.models.base import Base
import app.models  # noqa: F401

# 审计表 AuditLog 定义在 app/infra/audit.py 里，不在 app/models/ 下。
# 如果这里不导入，Alembic 扫描不到它，生成的迁移就会漏掉 audit_logs 表，
# 运行时一写审计就报 "relation audit_logs does not exist"。
from app.infra import audit as _audit  # noqa: F401

config = context.config

# 数据库连接串的优先级：
#   1. 环境变量 ALEMBIC_DATABASE_URL —— 集成测试用它指向独立的测试库，
#      这样跑测试不会碰到你的开发数据。
#   2. 项目配置（.env / 环境变量 DATABASE_URL）—— 平时开发用这个。
# ★ 为什么不让测试直接用开发库？
#   因为集成测试会反复"清空所有业务表再重灌种子数据"。
#   如果它连的是开发库，你手工在 /docs 里录入的数据会被一键清空。
database_url = os.environ.get("ALEMBIC_DATABASE_URL") or settings.database_url
config.set_main_option("sqlalchemy.url", database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# target_metadata 告诉 Alembic："这些就是我要对比的目标结构"
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL 脚本，不真正连数据库。

    用于需要人工审核 SQL 再执行的场景。
    """
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：连接数据库并真正执行迁移。"""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
