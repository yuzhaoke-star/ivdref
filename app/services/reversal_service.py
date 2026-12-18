"""
逆向服务 —— 退货、冲销、盘点。

原系统 Q8 的问题：没有逆向流程，删订单不能冲库存。
错误入库 10 台、实际只收 8 台，删单后系统仍是 10，差 2 台永远挂着。

这里的做法：逆向必须走审批、必须关联原单据、必须写原因，
且只通过追加反向流水生效——历史流水永不修改。
"""

from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.permission import Action, Actor, Resource, Role, assert_can
from app.domain.reversal import (
    ReversalRequest,
    ReversalType,
    validate_reversal,
)
from app.domain.stock_engine import MovementType
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.models.finance import Reversal, ReversalStatus
from app.models.inventory import Warehouse
from app.services.stock_service import append_ledger


def create_reversal(
    db: Session,
    actor: Actor,
    reversal_type: ReversalType,
    sku_id: int,
    warehouse_id: int,
    quantity: Decimal,
    original_ref_type: str,
    original_ref_id: int,
    reason: str,
) -> Reversal:
    """创建逆向单据（待审批）。

    创建时**不改变库存**——必须等审批通过才生效。
    """
    assert_can(actor.role, Resource.REVERSAL, Action.CREATE)

    # 领域层校验：数量、关联单据、原因
    # 注意 require_approval=False：创建时还没有审批人，
    # "账务调整必须审批"这条规则留到审批那一步再校验。
    validate_reversal(
        ReversalRequest(
            reversal_type=reversal_type,
            sku_id=sku_id,
            quantity=quantity,
            original_ref_type=original_ref_type,
            original_ref_id=original_ref_id,
            operator_id=actor.user_id,
            reason=reason,
            approved_by=None,  # 创建时还没审批
        ),
        require_approval=False,
    )

    reversal = Reversal(
        reversal_type=reversal_type.value,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        quantity=quantity,
        original_ref_type=original_ref_type,
        original_ref_id=original_ref_id,
        reason=reason,
        status=ReversalStatus.PENDING.value,
        created_by=actor.user_id,
    )
    db.add(reversal)

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_reversal",
        resource_type="reversal",
        resource_id=0,
        detail={
            "type": reversal_type.value,
            "sku_id": sku_id,
            "quantity": str(quantity),
            "reason": reason,
        },
    )

    db.commit()
    db.refresh(reversal)
    return reversal


def list_reversals(
    db: Session,
    actor: Actor,
    status_filter: str = "",
    page: int = 1,
    size: int = 20,
) -> Page:
    """逆向单据列表。

    数据范围：管理员看全部；操作员只看自己仓库所在组织的单据。
    （逆向单是按仓库维度发生的，所以范围按仓库归属判断。）
    """
    assert_can(actor.role, Resource.REVERSAL, Action.READ)

    stmt = select(Reversal)
    if status_filter:
        stmt = stmt.where(Reversal.status == status_filter)
    if actor.role is not Role.SPD_ADMIN:
        stmt = stmt.join(Warehouse, Warehouse.id == Reversal.warehouse_id).where(
            Warehouse.owner_org_id == actor.org_id
        )
    stmt = stmt.order_by(Reversal.id.desc())

    return paginate(db, stmt, page, size)


def approve_reversal(db: Session, actor: Actor, reversal_id: int) -> Reversal:
    """审批通过逆向单据，此时才真正改变库存。

    通过校验后写入一条反向流水——原流水不动，库存靠两条流水抵消。
    """
    assert_can(actor.role, Resource.REVERSAL, Action.APPROVE)

    reversal = db.get(Reversal, reversal_id)
    if reversal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "逆向单据不存在")

    if reversal.status != ReversalStatus.PENDING.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该单据已处理")

    # 再次走一遍领域校验，这次带上审批人
    movement_type = validate_reversal(
        ReversalRequest(
            reversal_type=ReversalType(reversal.reversal_type),
            sku_id=reversal.sku_id,
            quantity=reversal.quantity,
            original_ref_type=reversal.original_ref_type,
            original_ref_id=reversal.original_ref_id,
            operator_id=reversal.created_by,
            reason=reversal.reason,
            approved_by=actor.user_id,
        )
    )

    append_ledger(
        db,
        sku_id=reversal.sku_id,
        warehouse_id=reversal.warehouse_id,
        movement_type=movement_type,
        quantity=reversal.quantity,
        ref_type="reversal",
        ref_id=reversal.id,
        operator_id=actor.user_id,
        reason=reversal.reason,
    )

    reversal.status = ReversalStatus.APPROVED.value
    reversal.approved_by = actor.user_id

    write_audit(
        db,
        actor_id=actor.user_id,
        action="approve_reversal",
        resource_type="reversal",
        resource_id=reversal.id,
        detail={"movement": movement_type.value, "quantity": str(reversal.quantity)},
    )

    db.commit()
    db.refresh(reversal)
    return reversal
