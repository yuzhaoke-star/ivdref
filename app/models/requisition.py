"""
缺货需求单模型 —— 把"缺货"变成一张能被处理的单据。

对应原系统的 Q6 缺陷：
    原系统里医院下单时如果没货，订单就卡在那儿，没有任何机制把"缺多少"
    传递给采购环节。缺货信息断链，只能靠人打电话催。

本模块的做法：缺货需求单（Requisition）是一等单据。
    医院/操作员提交需求 → SPD 操作员看到 → 一键转成供应订单（采购）
转成采购后，需求单上会记下它变成了哪张供应订单——需求和采购之间的链条不再断。
"""

from decimal import Decimal
from enum import Enum

from sqlalchemy import ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class RequisitionStatus(str, Enum):
    """需求单状态。"""

    OPEN = "open"  # 待处理
    CONVERTED = "converted"  # 已转成供应订单
    CLOSED = "closed"  # 手工关闭（不采购了）


class Requisition(Base, TimestampMixin):
    """缺货需求单。"""

    __tablename__ = "requisitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    req_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)

    hospital_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    spd_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), index=True, nullable=False)

    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="")

    status: Mapped[str] = mapped_column(
        String(20), default=RequisitionStatus.OPEN.value, nullable=False
    )

    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)

    # ★ 需求→采购的链条：转成采购后，这里记下供应订单 id。
    # 原系统缺的就是这个字段——需求和采购之间没有任何关联。
    converted_supply_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("supply_orders.id"), nullable=True
    )
