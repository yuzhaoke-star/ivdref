"""
缺货需求单接口 —— Q6 缺陷的修复入口。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.domain.permission import Actor
from app.infra.db import get_db
from app.infra.security import get_current_actor
from app.schemas.common import Page, build_page
from app.schemas.order import (
    RequisitionCloseRequest,
    RequisitionConvertRequest,
    RequisitionCreateRequest,
    RequisitionResponse,
    SupplyOrderResponse,
)
from app.services import requisition_service

router = APIRouter(prefix="/api", tags=["缺货需求单"])


@router.post("/requisitions", response_model=RequisitionResponse)
def create_requisition(
    req: RequisitionCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> RequisitionResponse:
    """医院提交缺货需求单。"""
    requisition = requisition_service.create_requisition(
        db, actor, req.sku_id, req.quantity, req.spd_org_id, req.reason
    )
    return RequisitionResponse.model_validate(requisition)


@router.get("/requisitions", response_model=Page[RequisitionResponse])
def list_requisitions(
    status_filter: str = Query(default="", description="open / converted / closed"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[RequisitionResponse]:
    """需求单列表。"""
    raw = requisition_service.list_requisitions(db, actor, status_filter, page, size)
    return build_page(raw, RequisitionResponse)


@router.post("/requisitions/{requisition_id}/convert", response_model=SupplyOrderResponse)
def convert_requisition(
    requisition_id: int,
    req: RequisitionConvertRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SupplyOrderResponse:
    """把需求单转成采购单。返回新建的供应订单。"""
    order = requisition_service.convert_to_supply_order(
        db, actor, requisition_id, req.supply_relation_id
    )
    return SupplyOrderResponse.model_validate(order)


@router.post("/requisitions/{requisition_id}/close", response_model=RequisitionResponse)
def close_requisition(
    requisition_id: int,
    req: RequisitionCloseRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> RequisitionResponse:
    """手工关闭需求单（决定不采购了）。"""
    requisition = requisition_service.close_requisition(
        db, actor, requisition_id, req.reason
    )
    return RequisitionResponse.model_validate(requisition)
