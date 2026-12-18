"""
订单接口：供应订单（采购）与销售订单的创建、查询、取消。

★ 注意这里有一处"转换"：
    接口层收到的是 Pydantic 模型（SupplyLineInput），
    服务层要的是 dataclass（order_service.SupplyLineInput）。
    两者名字一样但不是同一个东西——接口层负责"对外长什么样"，
    服务层负责"对内怎么算"。转换就发生在路由这一层。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.domain.permission import Actor
from app.infra.db import get_db
from app.infra.security import get_current_actor
from app.schemas.common import Page, build_page
from app.schemas.order import (
    CancelOrderRequest,
    SalesOrderCreateRequest,
    SalesOrderCreateResponse,
    SalesOrderDetailResponse,
    SalesOrderLineResponse,
    SalesOrderResponse,
    SupplyOrderCreateRequest,
    SupplyOrderDetailResponse,
    SupplyOrderLineResponse,
    SupplyOrderResponse,
)
from app.services import order_service
from app.services.order_service import SalesLineInput, SupplyLineInput

router = APIRouter(prefix="/api", tags=["订单"])


# ───────────────────────── 供应订单 ─────────────────────────


@router.post("/supply-orders", response_model=SupplyOrderResponse)
def create_supply_order(
    req: SupplyOrderCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SupplyOrderResponse:
    """SPD 操作员下采购单。"""
    lines = [
        SupplyLineInput(
            sku_id=item.sku_id,
            supply_relation_id=item.supply_relation_id,
            quantity=item.quantity,
        )
        for item in req.lines
    ]
    order = order_service.create_supply_order(
        db, actor, req.merchant_org_id, lines, req.remark
    )
    return SupplyOrderResponse.model_validate(order)


@router.get("/supply-orders", response_model=Page[SupplyOrderResponse])
def list_supply_orders(
    status_filter: str = Query(default="", description="履约状态过滤"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[SupplyOrderResponse]:
    """采购单列表。"""
    raw = order_service.list_supply_orders(db, actor, status_filter, page, size)
    return build_page(raw, SupplyOrderResponse)


@router.get("/supply-orders/{order_id}", response_model=SupplyOrderDetailResponse)
def get_supply_order(
    order_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SupplyOrderDetailResponse:
    """采购单详情（含订单行）。"""
    detail = order_service.get_supply_order(db, actor, order_id)
    return SupplyOrderDetailResponse(
        order=SupplyOrderResponse.model_validate(detail["order"]),
        lines=[SupplyOrderLineResponse.model_validate(line) for line in detail["lines"]],
    )


# ───────────────────────── 销售订单 ─────────────────────────


@router.post("/sales-orders", response_model=SalesOrderCreateResponse)
def create_sales_order(
    req: SalesOrderCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SalesOrderCreateResponse:
    """下销售订单。

    响应里带缺货清单：有货就正常下单，没货就如实告诉你差多少。
    """
    lines = [
        SalesLineInput(
            sku_id=item.sku_id,
            sales_relation_id=item.sales_relation_id,
            quantity=item.quantity,
        )
        for item in req.lines
    ]
    order, shortages = order_service.create_sales_order(
        db, actor, req.spd_org_id, lines, req.remark, req.hospital_org_id
    )
    return SalesOrderCreateResponse(
        order=SalesOrderResponse.model_validate(order),
        shortages=shortages,
    )


@router.get("/sales-orders", response_model=Page[SalesOrderResponse])
def list_sales_orders(
    status_filter: str = Query(default="", description="履约状态过滤"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[SalesOrderResponse]:
    """销售订单列表。"""
    raw = order_service.list_sales_orders(db, actor, status_filter, page, size)
    return build_page(raw, SalesOrderResponse)


@router.get("/sales-orders/{order_id}", response_model=SalesOrderDetailResponse)
def get_sales_order(
    order_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SalesOrderDetailResponse:
    """销售订单详情（含订单行）。"""
    detail = order_service.get_sales_order(db, actor, order_id)
    return SalesOrderDetailResponse(
        order=SalesOrderResponse.model_validate(detail["order"]),
        lines=[SalesOrderLineResponse.model_validate(line) for line in detail["lines"]],
    )


@router.post("/sales-orders/{order_id}/cancel", response_model=SalesOrderResponse)
def cancel_sales_order(
    order_id: int,
    req: CancelOrderRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SalesOrderResponse:
    """取消销售订单（仅限未发货；已发货只能走逆向流程）。"""
    order = order_service.cancel_sales_order(db, actor, order_id, req.reason)
    return SalesOrderResponse.model_validate(order)
