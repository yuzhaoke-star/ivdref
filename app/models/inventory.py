"""
库存流水模型 —— 追加式账本。

这是整个设计的地基。库存数量**不存在任何表字段里**，
永远由这张表的流水累加得出（见 app/domain/stock_engine.py）。

为什么不给库存表存一个 quantity 字段？
------------------------------------
因为一旦存了字段，就要维护它和流水的一致性——这正是原系统出 bug 的根源。
不存字段，就不存在"不一致"这种可能。
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class StockLedger(Base):
    """库存流水。只有 INSERT，没有 UPDATE 和 DELETE。

    Numeric(18, 4) 是精确小数类型，对应 Python 的 Decimal。
    绝不能用 Float——浮点数在金额和库存上会产生舍入误差。
    """

    __tablename__ = "stock_ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), index=True, nullable=False)
    warehouse_id: Mapped[int] = mapped_column(
        ForeignKey("warehouses.id"), index=True, nullable=False
    )

    # 流水类型：receive / ship / reverse_receive / reverse_ship / adjust_gain / adjust_loss
    movement_type: Mapped[str] = mapped_column(String(30), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)

    # 关联单据：任何一条流水都必须能追溯到源头
    ref_type: Mapped[str] = mapped_column(String(40), nullable=False)
    ref_id: Mapped[int] = mapped_column(nullable=False)

    operator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Warehouse(Base):
    """仓库。归属某个组织（通常是 SPD）。"""

    __tablename__ = "warehouses"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    owner_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
