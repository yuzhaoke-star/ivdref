"""
资金服务 —— 收付款与履约彻底解耦。

原系统 Q4 的问题：发货接口里把"发完货"直接写成"已收款"，
钱到没到账根本不参与判断。

这里收款是一个**完全独立的动作**：只有财务人员登记实际到账，才改变资金状态。
"""

from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.order_fsm import (
    PaymentStatus,
    payment_after_receipt,
)
from app.domain.money import money
from app.domain.permission import (
    Action,
    Actor,
    Resource,
    Role,
    assert_can,
    assert_scope,
)
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.models.finance import Payment, PaymentDirection
from app.models.order import SalesOrder


def list_payments(
    db: Session,
    actor: Actor,
    ref_type: str = "",
    ref_id: int | None = None,
    page: int = 1,
    size: int = 20,
) -> Page:
    """收付款记录列表。

    数据范围：管理员看全部；医院只能看**自己订单**上的收款记录。
    （钱是敏感的，不能因为"有读权限"就看到别家医院的回款。）
    """
    assert_can(actor.role, Resource.FINANCE, Action.READ)

    stmt = select(Payment)
    if ref_type:
        stmt = stmt.where(Payment.ref_type == ref_type)
    if ref_id is not None:
        stmt = stmt.where(Payment.ref_id == ref_id)

    if actor.role is not Role.SPD_ADMIN:
        # 医院：只保留那些"所属销售订单的医院是我"的收款记录
        stmt = stmt.join(
            SalesOrder, SalesOrder.id == Payment.ref_id
        ).where(
            Payment.ref_type == "sales_order",
            SalesOrder.hospital_org_id == actor.org_id,
        )

    stmt = stmt.order_by(Payment.id.desc())
    return paginate(db, stmt, page, size)


def record_inbound_payment(
    db: Session,
    actor: Actor,
    sales_order_id: int,
    amount: Decimal,
    voucher_no: str,
    remark: str = "",
) -> Payment:
    """登记医院回款。

    只有这个函数能改变销售订单的资金状态。
    """
    assert_can(actor.role, Resource.FINANCE, Action.SETTLE)

    order = db.get(SalesOrder, sales_order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "销售订单不存在")

    assert_scope(actor, Resource.SALES_ORDER, order.spd_org_id)

    amount = money(amount)
    outstanding = order.total_amount - order.paid_amount
    if amount <= 0 or amount > outstanding:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"收款金额非法：本次 {amount}，剩余应收 {outstanding}",
        )

    payment = Payment(
        direction=PaymentDirection.INBOUND.value,
        ref_type="sales_order",
        ref_id=sales_order_id,
        amount=amount,
        voucher_no=voucher_no,
        operator_id=actor.user_id,
        remark=remark,
    )
    db.add(payment)

    order.paid_amount += amount

    # 资金状态由"实际到账金额"决定，与发货状态无关
    new_status = payment_after_receipt(
        PaymentStatus(order.payment_status),
        total=int(order.total_amount),
        received=int(order.paid_amount),
    )
    order.payment_status = new_status.value

    write_audit(
        db,
        actor_id=actor.user_id,
        action="record_inbound_payment",
        resource_type="sales_order",
        resource_id=sales_order_id,
        detail={"amount": str(amount), "voucher_no": voucher_no},
    )

    db.commit()
    db.refresh(payment)
    return payment


def order_financial_view(db: Session, order: SalesOrder) -> dict:
    """订单的财务视图：履约与资金两条轴并排展示。

    "已发货但未收款"是完全合法且常见的组合（医院有账期）。
    """
    return {
        "order_no": order.order_no,
        "fulfillment_status": order.fulfillment_status,  # 货
        "payment_status": order.payment_status,  # 钱
        "total_amount": str(order.total_amount),
        "paid_amount": str(order.paid_amount),
        "outstanding": str(order.total_amount - order.paid_amount),
    }
