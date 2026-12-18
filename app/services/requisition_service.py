"""
缺货需求单服务 —— 把"缺货"变成能推进的单据。

对应原系统 Q6 缺陷：缺货信息断链，医院下单没货就卡住，采购端什么都不知道。

本模块补上这条链：
    医院提需求单 → SPD 操作员看到 → 转成供应订单（采购）→ 需求单记下它变成了哪张采购单

★ 注意 convert_to_supply_order 里只 commit 一次：
    订单是 order_service.build_supply_order 造出来的（它不提交），
    需求单状态也在同一个事务里改，最后统一提交。
    这就是"事务边界"——一次业务操作 = 一个事务。
"""

from decimal import Decimal
from uuid import uuid4
from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.permission import Action, Actor, Resource, Role, assert_can
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.models.catalog import Sku, SupplyRelation
from app.models.onboarding import BindingStatus, HospitalBinding
from app.models.order import SupplyOrder
from app.models.requisition import Requisition, RequisitionStatus
from app.services.order_service import SupplyLineInput, build_supply_order


def create_requisition(
    db: Session,
    actor: Actor,
    sku_id: int,
    quantity: Decimal,
    spd_org_id: int,
    reason: str = "",
) -> Requisition:
    """医院提交缺货需求单。"""
    assert_can(actor.role, Resource.REQUISITION, Action.CREATE)

    if quantity <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "需求数量必须大于 0")

    sku = db.get(Sku, sku_id)
    if sku is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "商品条目不存在")

    # 需求只能提给"已经归属的那个 SPD"——不然需求单会飘到不相干的供应商那里
    binding = db.scalar(
        select(HospitalBinding).where(
            HospitalBinding.hospital_org_id == actor.org_id,
            HospitalBinding.spd_org_id == spd_org_id,
            HospitalBinding.status == BindingStatus.APPROVED.value,
        )
    )
    if binding is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "本院尚未归属该 SPD，无法提交需求单"
        )

    requisition = Requisition(
        req_no=f"REQ-{date.today():%Y%m%d}-{uuid4().hex[:6].upper()}",
        hospital_org_id=actor.org_id,
        spd_org_id=spd_org_id,
        sku_id=sku_id,
        quantity=quantity,
        reason=reason,
        status=RequisitionStatus.OPEN.value,
        created_by=actor.user_id,
    )
    db.add(requisition)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_requisition",
        resource_type="requisition",
        resource_id=requisition.id,
        detail={"sku_id": sku_id, "quantity": str(quantity)},
    )
    db.commit()
    return requisition


def convert_to_supply_order(
    db: Session, actor: Actor, requisition_id: int, supply_relation_id: int
) -> SupplyOrder:
    """把需求单转成供应订单（采购）。

    ★ 这里同时要两个权限：
        REQUISITION + UPDATE   能处理需求单
        SUPPLY_ORDER + PLACE_ORDER  能下采购单
    缺一个都不行——"能看需求"不等于"能花钱采购"。
    """
    assert_can(actor.role, Resource.REQUISITION, Action.UPDATE)
    assert_can(actor.role, Resource.SUPPLY_ORDER, Action.PLACE_ORDER)

    requisition = db.get(Requisition, requisition_id)
    if requisition is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "需求单不存在")
    if requisition.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能处理归属本 SPD 的需求单")
    if requisition.status != RequisitionStatus.OPEN.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该需求单已被处理")

    relation = db.get(SupplyRelation, supply_relation_id)
    if relation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "供应关联不存在")
    if relation.sku_id != requisition.sku_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "供应关联与需求商品不匹配")

    # 造采购单（不提交）
    order = build_supply_order(
        db,
        actor,
        merchant_org_id=relation.merchant_org_id,
        lines=[
            SupplyLineInput(
                sku_id=requisition.sku_id,
                supply_relation_id=relation.id,
                quantity=requisition.quantity,
            )
        ],
        remark=f"由需求单 {requisition.req_no} 转化",
    )

    # ★ 把需求和采购连起来——这条链就是 Q6 缺的那一环
    requisition.status = RequisitionStatus.CONVERTED.value
    requisition.converted_supply_order_id = order.id

    write_audit(
        db,
        actor_id=actor.user_id,
        action="convert_requisition",
        resource_type="requisition",
        resource_id=requisition.id,
        detail={"supply_order_id": order.id, "order_no": order.order_no},
    )
    db.commit()  # 订单 + 需求单状态，一起提交
    return order


def close_requisition(
    db: Session, actor: Actor, requisition_id: int, reason: str
) -> Requisition:
    """手工关闭需求单（决定不采购了）。"""
    assert_can(actor.role, Resource.REQUISITION, Action.UPDATE)

    requisition = db.get(Requisition, requisition_id)
    if requisition is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "需求单不存在")
    if requisition.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能处理归属本 SPD 的需求单")
    if requisition.status != RequisitionStatus.OPEN.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该需求单已被处理")

    requisition.status = RequisitionStatus.CLOSED.value
    requisition.reason = f"{requisition.reason} | 关闭原因：{reason}".strip()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="close_requisition",
        resource_type="requisition",
        resource_id=requisition.id,
        detail={"reason": reason},
    )
    db.commit()
    return requisition


def list_requisitions(
    db: Session, actor: Actor, status_filter: str = "", page: int = 1, size: int = 20
) -> Page:
    """需求单列表。医院看自己提的，SPD 看提给本 SPD 的。"""
    assert_can(actor.role, Resource.REQUISITION, Action.READ)

    stmt = select(Requisition)
    if actor.role is Role.HOSPITAL:
        stmt = stmt.where(Requisition.hospital_org_id == actor.org_id)
    elif actor.role in (Role.SPD_OPERATOR, Role.SPD_ADMIN):
        stmt = stmt.where(Requisition.spd_org_id == actor.org_id)

    if status_filter:
        stmt = stmt.where(Requisition.status == status_filter)

    return paginate(db, stmt.order_by(Requisition.id.desc()), page, size)
