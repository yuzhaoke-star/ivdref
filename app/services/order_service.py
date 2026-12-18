"""
订单服务 —— 供应订单与销售订单的**创建、取消、查询**。

注意：入库、发货、收款在 fulfillment_service / finance_service 里，
这里只管"单子怎么建出来、怎么作废、怎么查"。

★ 三个必须记住的设计点：

1. **建单即确认（confirmed）**。
   销售订单一建出来就占用库存——因为库存占用是从"未取消的销售订单行"
   推导出来的（见 stock_engine），不需要额外维护一个"占用字段"。
   这种"不存冗余字段、只存事实"的做法，正是根治原系统 Q3 缺陷的思路。

2. **取消不是删除**。
   已发货的订单**不能取消**，只能走逆向流程（退货/冲销）。
   未发货的订单取消时，是把订单行标记 is_cancelled=True，
   库存占用自动释放——不需要"反算"库存，因为占用本来就是推导出来的。

3. **build_supply_order 不提交事务**。
   它只负责把单据造出来，提交权交给调用方。
   这样"需求单转采购"这种跨模块操作才能保证原子性：
   订单和需求单状态在同一个事务里一起成功或一起失败。
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.money import line_total, money, sales_price, supply_price
from app.domain.order_fsm import (
    FulfillmentStatus,
    PaymentStatus,
    assert_fulfillment_transition,
)
from app.domain.permission import Action, Actor, Resource, Role, assert_can
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.models.catalog import SalesRelation, SupplyRelation
from app.models.identity import Organization
from app.models.onboarding import BindingStatus, HospitalBinding
from app.models.order import (
    SalesOrder,
    SalesOrderLine,
    SupplyOrder,
    SupplyOrderLine,
)
from app.services.stock_service import get_sku_snapshot


@dataclass(frozen=True)
class SupplyLineInput:
    """供应订单的一行输入。

    为什么用 dataclass 而不是直接用接口层的 Pydantic 模型？
    因为服务层不该依赖"HTTP 接口长什么样"。将来如果加个定时任务也要下单，
    它直接构造这个 dataclass 就行，不用假装自己是个 HTTP 请求。
    """

    sku_id: int
    supply_relation_id: int
    quantity: Decimal


@dataclass(frozen=True)
class SalesLineInput:
    """销售订单的一行输入。"""

    sku_id: int
    sales_relation_id: int
    quantity: Decimal


def _new_order_no(prefix: str) -> str:
    """生成订单号。

    格式：前缀-日期-6位随机。例如 SAL-20261217-A3F9C2。
    用随机串而不是"当天第几单"，是因为并发下"数一下当天有几单"会撞号。
    随机串几乎不可能撞，而且不依赖数据库。
    """
    return f"{prefix}-{date.today():%Y%m%d}-{uuid4().hex[:6].upper()}"


# ───────────────────────── 供应订单（采购） ─────────────────────────


def build_supply_order(
    db: Session,
    actor: Actor,
    merchant_org_id: int,
    lines: list[SupplyLineInput],
    remark: str = "",
) -> SupplyOrder:
    """造一张供应订单（**不提交事务**）。

    流程：校验商家 → 逐行校验供应关联 → 算单价和合计 → 写订单和订单行
    """
    if not lines:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "订单至少要有一行")

    merchant = db.get(Organization, merchant_org_id)
    if merchant is None or merchant.org_type != "merchant":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "指定的商家不存在")

    order = SupplyOrder(
        order_no=_new_order_no("SUP"),
        spd_org_id=actor.org_id,
        merchant_org_id=merchant_org_id,
        fulfillment_status=FulfillmentStatus.CONFIRMED.value,
        payment_status=PaymentStatus.UNPAID.value,
        remark=remark,
    )
    db.add(order)
    db.flush()  # 拿到 order.id，后面订单行要引用它

    total = Decimal("0")
    for item in lines:
        if item.quantity <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "数量必须大于 0")

        relation = db.get(SupplyRelation, item.supply_relation_id)
        if relation is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"供应关联 {item.supply_relation_id} 不存在"
            )
        # ★ 停用的关联不能再用于新下单（历史订单不受影响）
        if not relation.is_active:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"供应关联 {relation.id} 已停用，不能用于新下单",
            )
        # ★ 三重匹配校验：这张关联是不是"这个货、这个商家"的？
        # 少校验一项，就可能出现"用 A 商家的价格买 B 商家的货"这种错单。
        if relation.sku_id != item.sku_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "供应关联与商品不匹配")
        if relation.merchant_org_id != merchant_org_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "供应关联与商家不匹配")

        unit_price = supply_price(relation.base_price, relation.discount_rate)

        db.add(
            SupplyOrderLine(
                order_id=order.id,
                sku_id=item.sku_id,
                supply_relation_id=relation.id,
                quantity=item.quantity,
                received_quantity=Decimal("0"),
                unit_price=unit_price,
                tax_rate=relation.tax_rate,
            )
        )
        total += line_total(unit_price, item.quantity)

    order.total_amount = money(total)
    db.flush()
    return order


def create_supply_order(
    db: Session,
    actor: Actor,
    merchant_org_id: int,
    lines: list[SupplyLineInput],
    remark: str = "",
) -> SupplyOrder:
    """SPD 操作员下采购单。"""
    assert_can(actor.role, Resource.SUPPLY_ORDER, Action.PLACE_ORDER)

    order = build_supply_order(db, actor, merchant_org_id, lines, remark)

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_supply_order",
        resource_type="supply_order",
        resource_id=order.id,
        detail={"order_no": order.order_no, "total": str(order.total_amount)},
    )
    db.commit()
    return order


# ───────────────────────── 销售订单 ─────────────────────────


def create_sales_order(
    db: Session,
    actor: Actor,
    spd_org_id: int,
    lines: list[SalesLineInput],
    remark: str = "",
    hospital_org_id: int | None = None,
) -> tuple[SalesOrder, list[dict]]:
    """下销售订单。

    返回 (订单, 缺货清单)。缺货清单不是错误——医院可以先下单，
    系统把"差多少"如实报出来，这就是原系统 Q6 里断掉的那条信息链。

    谁来下单决定 hospital_org_id 怎么取：
        医院自己下   → 强制用登录者的组织，不接受传参（防止替别人下单）
        SPD 操作员代下 → 必须显式传 hospital_org_id，且该医院必须已归属本 SPD
    """
    assert_can(actor.role, Resource.SALES_ORDER, Action.PLACE_ORDER)

    if not lines:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "订单至少要有一行")

    if actor.role is Role.HOSPITAL:
        hospital_id = actor.org_id
    else:
        if hospital_org_id is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "代医院下单必须指定 hospital_org_id"
            )
        hospital_id = hospital_org_id
        # 代下单时交易主体必须是本 SPD，不能替别的 SPD 接单
        if spd_org_id != actor.org_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "只能以本 SPD 名义下单")

    # ★ 归属校验：医院必须已经审核通过归属这个 SPD
    binding = db.scalar(
        select(HospitalBinding).where(
            HospitalBinding.hospital_org_id == hospital_id,
            HospitalBinding.spd_org_id == spd_org_id,
            HospitalBinding.status == BindingStatus.APPROVED.value,
        )
    )
    if binding is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "该医院尚未归属此 SPD，无法下单（请先完成归属审核）",
        )

    # 先校验所有行并算出每种货要多少，再判断缺货
    prepared: list[tuple[SalesRelation, SalesLineInput, Decimal]] = []
    required_by_sku: dict[int, Decimal] = {}

    for item in lines:
        if item.quantity <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "数量必须大于 0")

        relation = db.get(SalesRelation, item.sales_relation_id)
        if relation is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"销售关联 {item.sales_relation_id} 不存在"
            )
        # ★ 停用的关联不能再用于新下单
        if not relation.is_active:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"销售关联 {relation.id} 已停用，不能用于新下单",
            )
        upstream = db.get(SupplyRelation, relation.supply_relation_id)
        if upstream is not None and not upstream.is_active:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"销售关联 {relation.id} 依赖的供应关联已停用，不能用于新下单",
            )
        # ★ 三重匹配：关联必须是"这个医院、这个 SPD、这个货"的
        if relation.hospital_org_id != hospital_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "销售关联与医院不匹配")
        if relation.spd_org_id != spd_org_id:
            # 这条就是 Q2 的防线：交易主体不一致直接拒绝，不做"自动纠正"
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "销售关联的交易主体与下单 SPD 不一致"
            )
        if relation.sku_id != item.sku_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "销售关联与商品不匹配")

        unit_price = sales_price(relation.sale_price, relation.discount_rate)
        prepared.append((relation, item, unit_price))
        required_by_sku[item.sku_id] = (
            required_by_sku.get(item.sku_id, Decimal("0")) + item.quantity
        )

    # 缺货检测：在写库之前算，这样看到的是"下单前"的可用量
    shortages: list[dict] = []
    for sku_id, required in required_by_sku.items():
        snap = get_sku_snapshot(db, sku_id)
        if snap.available < required:
            shortages.append(
                {
                    "sku_id": sku_id,
                    "required": str(required),
                    "available": str(snap.available),
                    "shortfall": str(required - snap.available),
                }
            )

    order = SalesOrder(
        order_no=_new_order_no("SAL"),
        hospital_org_id=hospital_id,
        spd_org_id=spd_org_id,
        fulfillment_status=FulfillmentStatus.CONFIRMED.value,  # 建单即确认 → 占用库存
        payment_status=PaymentStatus.UNPAID.value,
        remark=remark,
    )
    db.add(order)
    db.flush()

    total = Decimal("0")
    for relation, item, unit_price in prepared:
        db.add(
            SalesOrderLine(
                order_id=order.id,
                sku_id=item.sku_id,
                sales_relation_id=relation.id,
                quantity=item.quantity,
                shipped_quantity=Decimal("0"),
                unit_price=unit_price,
                tax_rate=relation.tax_rate,
                is_cancelled=False,
            )
        )
        total += line_total(unit_price, item.quantity)

    order.total_amount = money(total)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_sales_order",
        resource_type="sales_order",
        resource_id=order.id,
        detail={
            "order_no": order.order_no,
            "total": str(order.total_amount),
            "shortage_count": len(shortages),
        },
    )
    db.commit()
    return order, shortages


def cancel_sales_order(
    db: Session, actor: Actor, order_id: int, reason: str
) -> SalesOrder:
    """取消销售订单（仅限未发货）。

    ★ 这就是原系统 Q8 缺陷的修复：
    原系统"删订单"不能冲库存，删完库存数字还是错的。
    这里的取消**不需要冲库存**——因为库存占用是从订单行推导的，
    把订单行标记为已取消，占用自动归零。不存在"忘了冲"这种可能。
    """
    assert_can(actor.role, Resource.SALES_ORDER, Action.DELETE)

    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "销售订单不存在")

    if actor.role is Role.HOSPITAL and order.hospital_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能取消本院的订单")
    if actor.role in (Role.SPD_OPERATOR, Role.SPD_ADMIN) and order.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能取消本 SPD 的订单")

    lines = db.scalars(
        select(SalesOrderLine).where(SalesOrderLine.order_id == order_id)
    ).all()

    if any(line.shipped_quantity > 0 for line in lines):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "该订单已有发货记录，不能取消；请走逆向流程（退货/冲销）",
        )

    # 状态机校验：已发货的订单在状态机里就不允许流转到 cancelled
    assert_fulfillment_transition(
        FulfillmentStatus(order.fulfillment_status), FulfillmentStatus.CANCELLED
    )
    order.fulfillment_status = FulfillmentStatus.CANCELLED.value

    for line in lines:
        line.is_cancelled = True  # 占用自动释放

    write_audit(
        db,
        actor_id=actor.user_id,
        action="cancel_sales_order",
        resource_type="sales_order",
        resource_id=order.id,
        detail={"reason": reason},
    )
    db.commit()
    return order


# ───────────────────────── 查询 ─────────────────────────


def list_supply_orders(
    db: Session, actor: Actor, status_filter: str = "", page: int = 1, size: int = 20
) -> Page:
    """供应订单列表。SPD 看自己采购的，商家看别人向他采购的。"""
    assert_can(actor.role, Resource.SUPPLY_ORDER, Action.READ)

    stmt = select(SupplyOrder)
    if actor.role in (Role.SPD_OPERATOR, Role.SPD_ADMIN):
        stmt = stmt.where(SupplyOrder.spd_org_id == actor.org_id)
    elif actor.role is Role.MERCHANT:
        stmt = stmt.where(SupplyOrder.merchant_org_id == actor.org_id)

    if status_filter:
        stmt = stmt.where(SupplyOrder.fulfillment_status == status_filter)

    return paginate(db, stmt.order_by(SupplyOrder.id.desc()), page, size)


def list_sales_orders(
    db: Session, actor: Actor, status_filter: str = "", page: int = 1, size: int = 20
) -> Page:
    """销售订单列表。医院看自己的，SPD 看本 SPD 的。"""
    assert_can(actor.role, Resource.SALES_ORDER, Action.READ)

    stmt = select(SalesOrder)
    if actor.role is Role.HOSPITAL:
        stmt = stmt.where(SalesOrder.hospital_org_id == actor.org_id)
    elif actor.role in (Role.SPD_OPERATOR, Role.SPD_ADMIN):
        stmt = stmt.where(SalesOrder.spd_org_id == actor.org_id)

    if status_filter:
        stmt = stmt.where(SalesOrder.fulfillment_status == status_filter)

    return paginate(db, stmt.order_by(SalesOrder.id.desc()), page, size)


def get_supply_order(db: Session, actor: Actor, order_id: int) -> dict:
    """供应订单详情（含订单行）。"""
    assert_can(actor.role, Resource.SUPPLY_ORDER, Action.READ)

    order = db.get(SupplyOrder, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "供应订单不存在")

    if actor.role is Role.MERCHANT and order.merchant_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权查看该订单")
    if actor.role in (Role.SPD_OPERATOR, Role.SPD_ADMIN) and order.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权查看该订单")

    lines = db.scalars(
        select(SupplyOrderLine).where(SupplyOrderLine.order_id == order_id)
    ).all()

    return {
        "order": order,
        "lines": list(lines),
    }


def get_sales_order(db: Session, actor: Actor, order_id: int) -> dict:
    """销售订单详情（含订单行）。"""
    assert_can(actor.role, Resource.SALES_ORDER, Action.READ)

    order = db.get(SalesOrder, order_id)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "销售订单不存在")

    if actor.role is Role.HOSPITAL and order.hospital_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权查看该订单")
    if actor.role in (Role.SPD_OPERATOR, Role.SPD_ADMIN) and order.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权查看该订单")

    lines = db.scalars(
        select(SalesOrderLine).where(SalesOrderLine.order_id == order_id)
    ).all()

    return {
        "order": order,
        "lines": list(lines),
    }
