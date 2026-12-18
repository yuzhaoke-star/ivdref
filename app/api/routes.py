"""
业务接口路由。

每个接口都遵循同一个模式：
    1. Depends(get_current_actor)  自动鉴权
    2. Depends(get_db)             拿到数据库会话
    3. 调服务层函数                 业务逻辑都在那里
    4. 返回结果

路由层不写业务逻辑——这保证了同一套规则不会被 HTTP 接口和后台任务各写一遍。
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.domain.permission import Action, Actor, Resource, assert_can
from app.domain.reversal import ReversalType
from app.infra.db import get_db
from app.infra.security import get_current_actor
from app.models.order import SalesOrder
from app.schemas.api import (
    OrderFinancialResponse,
    PaymentRequest,
    PaymentResponse,
    ReceiveRequest,
    ReversalCreateRequest,
    ReversalResponse,
    ShipRequest,
    StockSnapshotResponse,
)
from app.schemas.common import Page, build_page
from app.schemas.directory import LedgerEntryResponse
from app.services import finance_service, fulfillment_service, reversal_service
from app.services.stock_service import get_snapshot, list_ledger

router = APIRouter(prefix="/api", tags=["业务"])


@router.get("/stock/{sku_id}", response_model=StockSnapshotResponse)
def read_stock(
    sku_id: int,
    warehouse_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> StockSnapshotResponse:
    """查询库存快照。

    所有库存数字都来自 stock_engine，没有第二套算法。
    """
    assert_can(actor.role, Resource.STOCK, Action.READ)
    snap = get_snapshot(db, sku_id, warehouse_id)
    return StockSnapshotResponse(
        sku_id=snap.sku_id,
        on_hand=str(snap.on_hand),
        reserved=str(snap.reserved),
        available=str(snap.available),
    )


@router.get("/stock/{sku_id}/ledger", response_model=list[LedgerEntryResponse])
def read_ledger(
    sku_id: int,
    warehouse_id: int | None = None,
    limit: int = 100,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> list[LedgerEntryResponse]:
    """查看库存流水（追加式账本，新的在前）。

    页面用它展示"库存是怎么变成现在这个数的"——每一条都能追到源头单据。
    """
    assert_can(actor.role, Resource.STOCK, Action.READ)
    rows = list_ledger(db, sku_id, warehouse_id, min(limit, 500))
    return [
        LedgerEntryResponse(
            id=row.id,
            sku_id=row.sku_id,
            warehouse_id=row.warehouse_id,
            movement_type=row.movement_type,
            quantity=str(row.quantity),
            signed_quantity=str(signed),
            ref_type=row.ref_type,
            ref_id=row.ref_id,
            operator_id=row.operator_id,
            reason=row.reason,
            created_at=row.created_at,
        )
        for row, signed in rows
    ]


@router.post("/supply/receive")
def receive(
    req: ReceiveRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict:
    """供应订单入库。"""
    fulfillment_service.receive_supply_order(
        db, actor, req.order_id, req.line_id, req.quantity, req.warehouse_id
    )
    return {"ok": True}


@router.post("/sales/ship")
def ship(
    req: ShipRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict:
    """销售订单发货。

    注意：发货**不会**改变收款状态。
    """
    fulfillment_service.ship_sales_order(
        db, actor, req.order_id, req.line_id, req.quantity, req.warehouse_id
    )
    return {"ok": True, "note": "履约状态已更新；收款状态未受影响"}


@router.post("/finance/inbound", response_model=OrderFinancialResponse)
def record_payment(
    req: PaymentRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> OrderFinancialResponse:
    """登记医院回款。这是唯一能改变资金状态的入口。"""
    finance_service.record_inbound_payment(
        db, actor, req.sales_order_id, req.amount, req.voucher_no, req.remark
    )
    order = db.get(SalesOrder, req.sales_order_id)
    return OrderFinancialResponse(**finance_service.order_financial_view(db, order))


@router.get("/orders/{order_id}/financial", response_model=OrderFinancialResponse)
def order_financial(
    order_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> OrderFinancialResponse:
    """查看订单的两条状态轴：货走到哪了、钱走到哪了。"""
    assert_can(actor.role, Resource.FINANCE, Action.READ)
    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "销售订单不存在")
    return OrderFinancialResponse(**finance_service.order_financial_view(db, order))


@router.get("/payments", response_model=Page[PaymentResponse])
def list_payments(
    ref_type: str = Query(default="", description="sales_order / supply_order"),
    ref_id: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[PaymentResponse]:
    """收付款记录列表（按数据范围自动过滤）。"""
    raw = finance_service.list_payments(db, actor, ref_type, ref_id, page, size)
    return build_page(raw, PaymentResponse)


@router.get("/reversals", response_model=Page[ReversalResponse])
def list_reversals(
    status_filter: str = Query(default="", description="pending / approved / rejected"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[ReversalResponse]:
    """逆向单据列表。"""
    raw = reversal_service.list_reversals(db, actor, status_filter, page, size)
    return build_page(raw, ReversalResponse)


@router.post("/reversals")
def create_reversal(
    req: ReversalCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict:
    """创建逆向单据（待审批，此时不改库存）。"""
    reversal = reversal_service.create_reversal(
        db,
        actor,
        ReversalType(req.reversal_type),
        req.sku_id,
        req.warehouse_id,
        req.quantity,
        req.original_ref_type,
        req.original_ref_id,
        req.reason,
    )
    return {"id": reversal.id, "status": reversal.status}


@router.post("/reversals/{reversal_id}/approve")
def approve_reversal(
    reversal_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> dict:
    """审批逆向单据，通过后写入反向流水。"""
    reversal = reversal_service.approve_reversal(db, actor, reversal_id)
    return {"id": reversal.id, "status": reversal.status}
