"""
订单模型 —— 履约轴与资金轴分离。

这是与原系统最核心的差异，请注意这两组字段：
    fulfillment_status  履约状态（货走到哪了）
    payment_status      资金状态（钱走到哪了）

原系统只有收款状态跟着发货走（发完货 = 已收款）。
这里两条轴完全独立，各自有独立的流转规则（见 app/domain/order_fsm.py）。
"""

from decimal import Decimal
from enum import Enum

from sqlalchemy import ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class OrderStatus(str, Enum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    PARTIALLY_SHIPPED = "partially_shipped"
    SHIPPED = "shipped"
    CANCELLED = "cancelled"


class PayStatus(str, Enum):
    UNPAID = "unpaid"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"


class SupplyOrder(Base, TimestampMixin):
    """供应订单：SPD 向商家采购（"进"）。"""

    __tablename__ = "supply_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    spd_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    merchant_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )

    fulfillment_status: Mapped[str] = mapped_column(
        String(30), default=OrderStatus.DRAFT.value, nullable=False
    )
    payment_status: Mapped[str] = mapped_column(
        String(30), default=PayStatus.UNPAID.value, nullable=False
    )

    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    remark: Mapped[str] = mapped_column(Text, default="")


class SupplyOrderLine(Base):
    """供应订单行。"""

    __tablename__ = "supply_order_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("supply_orders.id"), index=True, nullable=False
    )
    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), nullable=False)
    supply_relation_id: Mapped[int] = mapped_column(
        ForeignKey("supply_relations.id"), nullable=False
    )

    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0")
    )  # 累计入库量
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))


class SalesOrder(Base, TimestampMixin):
    """销售订单：医院向 SPD 采购（"出"）。

    字段 spd_org_id 是**交易主体**，下单时锁定，之后不可自动变更。
    这是针对原系统 Q2 缺陷的设计：原系统会按"谁库存多"自动改供货方。
    """

    __tablename__ = "sales_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    hospital_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    spd_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )

    # 两条独立状态轴 —— 关键设计
    fulfillment_status: Mapped[str] = mapped_column(
        String(30), default=OrderStatus.DRAFT.value, nullable=False
    )
    payment_status: Mapped[str] = mapped_column(
        String(30), default=PayStatus.UNPAID.value, nullable=False
    )

    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    paid_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0"))
    remark: Mapped[str] = mapped_column(Text, default="")


class SalesOrderLine(Base):
    """销售订单行。

    注意 quantity 和 shipped_quantity 两个字段：
    库存占用的计算公式是 quantity - shipped_quantity。
    原系统的 bug 就是只用了 quantity，漏减 shipped_quantity。
    """

    __tablename__ = "sales_order_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("sales_orders.id"), index=True, nullable=False
    )
    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), index=True, nullable=False)
    sales_relation_id: Mapped[int] = mapped_column(
        ForeignKey("sales_relations.id"), nullable=False
    )

    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    shipped_quantity: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0")
    )  # 累计发货量
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    is_cancelled: Mapped[bool] = mapped_column(default=False, nullable=False)
