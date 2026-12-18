"""
资金与逆向流程模型。

对应原系统的 Q4（无独立财务流程）和 Q8（无逆向流程）两个缺陷。
"""

from decimal import Decimal
from enum import Enum

from sqlalchemy import ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class PaymentDirection(str, Enum):
    INBOUND = "inbound"  # 下游回款：医院付给 SPD
    OUTBOUND = "outbound"  # 上游付款：SPD 付给商家


class Payment(Base, TimestampMixin):
    """收付款记录。

    原系统的收款状态是发货时硬写的，没有独立的资金记录。
    这里做成独立的付款单：每一笔钱都有单据、有金额、有时间、有凭证号。
    """

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    direction: Mapped[str] = mapped_column(String(20), index=True, nullable=False)

    # 关联的订单
    ref_type: Mapped[str] = mapped_column(String(30), nullable=False)  # sales_order / supply_order
    ref_id: Mapped[int] = mapped_column(index=True, nullable=False)

    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    voucher_no: Mapped[str] = mapped_column(String(80), default="")  # 银行流水号
    operator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    remark: Mapped[str] = mapped_column(Text, default="")


class ReversalType(str, Enum):
    PURCHASE_RETURN = "purchase_return"
    WRONG_RECEIVE = "wrong_receive"
    SALES_RETURN = "sales_return"
    WRONG_SHIP = "wrong_ship"
    STOCKTAKE_GAIN = "stocktake_gain"
    STOCKTAKE_LOSS = "stocktake_loss"


class ReversalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Reversal(Base, TimestampMixin):
    """逆向单据：退货、冲销、盘点调整。

    原系统完全没有逆向流程——删订单不能冲库存，差异永远挂着。
    这里把逆向做成一等单据：必须关联原单据、必须写原因、账务调整必须审批。
    """

    __tablename__ = "reversals"

    id: Mapped[int] = mapped_column(primary_key=True)
    reversal_type: Mapped[str] = mapped_column(String(30), index=True, nullable=False)

    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), index=True, nullable=False)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)

    # 必须关联原始单据——防止"凭空改库存"
    original_ref_type: Mapped[str] = mapped_column(String(30), nullable=False)
    original_ref_id: Mapped[int] = mapped_column(nullable=False)

    reason: Mapped[str] = mapped_column(Text, nullable=False)  # 必填
    status: Mapped[str] = mapped_column(
        String(20), default=ReversalStatus.PENDING.value, nullable=False
    )

    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
