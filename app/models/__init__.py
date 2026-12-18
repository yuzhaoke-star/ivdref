"""
模型注册中心。

★ 为什么这个文件必须有？
------------------------
SQLAlchemy 靠"导入"来登记表。定义在 app/models/catalog.py 里的 Sku（skus 表），
如果整个进程里没有任何地方 import 过它，SQLAlchemy 就不知道这张表存在——
一旦别的表有外键指向它（比如 stock_ledger.sku_id → skus.id），
运行时就会抛 NoReferencedTableError：外键找不到目标表。

这个坑的特点是"启动不报错、第一次真写数据才崩"，非常难查。
所以约定：**任何要用数据库的代码，只 import app.models 这一个入口，
由它保证所有模型都被注册。** 迁移脚本（alembic/env.py）也导入了这里的全部模块，
两边保持一致。

新增模型时记得在这里加一行——漏了就会重演上面那个坑。
"""

from app.models.base import Base
from app.models import (  # noqa: F401
    catalog,
    finance,
    identity,
    inventory,
    onboarding,
    order,
    requisition,
)

__all__ = [
    "Base",
    "catalog",
    "finance",
    "identity",
    "inventory",
    "onboarding",
    "order",
    "requisition",
]
