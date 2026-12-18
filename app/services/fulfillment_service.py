"""
履约服务 —— 入库与发货。

这是最能体现设计差异的地方，请特别留意 ship_sales_order：
    发货只改履约状态，**完全不碰 payment_status**。

常见错误是在这里把"发完货"和"已收款"一起写死；本项目的做法是两条轴独立。
"""

from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.order_fsm import (
    FulfillmentStatus,
    fulfillment_after_shipment,
)
from app.domain.permission import Action, Actor, Resource, assert_can, assert_scope
from app.domain.stock_engine import MovementType
from app.infra.audit import write_audit
from app.models.order import SalesOrder, SalesOrderLine, SupplyOrder, SupplyOrderLine
from app.services.stock_service import append_ledger, get_snapshot


def receive_supply_order(
    db: Session,
    actor: Actor,
    order_id: int,
    line_id: int,
    quantity: Decimal,
    warehouse_id: int,
) -> None:
    """供应订单入库（"进"）。

    流程：权限校验 → 校验数量 → 写流水 → 更新已入库量 → 更新订单状态 → 审计
    """
    assert_can(actor.role, Resource.SUPPLY_ORDER, Action.RECEIVE)

    order = db.get(SupplyOrder, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "供应订单不存在")

    assert_scope(actor, Resource.SUPPLY_ORDER, order.spd_org_id)

    line = db.get(SupplyOrderLine, line_id)
    if line is None or line.order_id != order_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "订单行不存在")

    remaining = line.quantity - line.received_quantity
    if quantity <= 0 or quantity > remaining:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"入库数量非法：本次 {quantity}，剩余可入库 {remaining}",
        )

    # 1. 写流水 —— 库存只在这里改变
    append_ledger(
        db,
        sku_id=line.sku_id,
        warehouse_id=warehouse_id,
        movement_type=MovementType.RECEIVE,
        quantity=quantity,
        ref_type="supply_order",
        ref_id=order_id,
        operator_id=actor.user_id,
    )

    # 2. 更新订单行的累计入库量
    line.received_quantity += quantity

    # 3. 更新订单状态（只看入库进度，不看钱）
    all_lines = db.scalars(
        select(SupplyOrderLine).where(SupplyOrderLine.order_id == order_id)
    ).all()
    fully_received = all(
        (l.received_quantity >= l.quantity) for l in all_lines
    )
    order.fulfillment_status = (
        FulfillmentStatus.SHIPPED.value
        if fully_received
        else FulfillmentStatus.PARTIALLY_SHIPPED.value
    )

    # 4. 审计
    write_audit(
        db,
        actor_id=actor.user_id,
        action="receive_supply_order",
        resource_type="supply_order",
        resource_id=order_id,
        detail={"sku_id": line.sku_id, "quantity": str(quantity)},
    )

    db.commit()


def ship_sales_order(
    db: Session,
    actor: Actor,
    order_id: int,
    line_id: int,
    quantity: Decimal,
    warehouse_id: int,
) -> None:
    """销售订单发货（"出"）。

    ★ 关键：这里**不修改 payment_status**。
    发完货不等于收到钱——医院可能有账期。
    """
    assert_can(actor.role, Resource.SALES_ORDER, Action.SHIP)

    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "销售订单不存在")

    assert_scope(actor, Resource.SALES_ORDER, order.spd_org_id)

    line = db.get(SalesOrderLine, line_id)
    if line is None or line.order_id != order_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "订单行不存在")

    remaining = line.quantity - line.shipped_quantity
    if quantity <= 0 or quantity > remaining:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"发货数量非法：本次 {quantity}，剩余可发 {remaining}",
        )

    # 用库存引擎确认真的有货可发
    snap = get_snapshot(db, line.sku_id, warehouse_id)
    if snap.available < quantity:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"可用库存不足：需要 {quantity}，可用 {snap.available}",
        )

    # 1. 写流水
    append_ledger(
        db,
        sku_id=line.sku_id,
        warehouse_id=warehouse_id,
        movement_type=MovementType.SHIP,
        quantity=quantity,
        ref_type="sales_order",
        ref_id=order_id,
        operator_id=actor.user_id,
    )

    # 2. 更新累计发货量 —— 这一步会让库存占用自动释放
    line.shipped_quantity += quantity

    # 3. 履约状态由状态机决定
    new_status = fulfillment_after_shipment(
        FulfillmentStatus(order.fulfillment_status),
        ordered=int(line.quantity),
        shipped=int(line.shipped_quantity),
    )
    order.fulfillment_status = new_status.value

    # ★ 这里刻意没有：order.payment_status = "paid"
    #   收款状态只在 finance_service.record_payment 里由实际到账金额改变

    write_audit(
        db,
        actor_id=actor.user_id,
        action="ship_sales_order",
        resource_type="sales_order",
        resource_id=order_id,
        detail={"sku_id": line.sku_id, "quantity": str(quantity)},
    )

    db.commit()
