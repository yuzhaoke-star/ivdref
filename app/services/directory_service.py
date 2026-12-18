"""
组织名录服务 —— 把"组织 id"翻译成"看得懂的名称"。

为什么需要这个模块？
--------------------
业务接口返回的是 id：hospital_org_id=3、spd_org_id=2。
对后端来说 id 就够了，但对**看页面的人**来说，"医院 #3"是天书。

前端需要一张"id → 名称"的对照表，于是有了这个接口。

★ 但这里有个安全边界：不能把全库组织名一股脑端出去。
规则是：
    - SPD（平台运营方）：看全部——它本来就要跟所有角色打交道
    - 其他角色：看自己 + 所有 SPD（SPD 是平台方，医院要申请归属、下单要选交易主体）
      + 自己数据里出现过的交易对手
    - 厂商额外能看到全部商家（它要选供货渠道商）
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.domain.permission import Actor, Role
from app.models.catalog import SalesRelation, Sku, SupplyRelation
from app.models.identity import Organization
from app.models.onboarding import HospitalBinding
from app.models.order import SalesOrder, SalesOrderLine, SupplyOrder, SupplyOrderLine
from app.models.requisition import Requisition


def _counterparty_ids(db: Session, org_id: int) -> set[int]:
    """从"我参与过的业务数据"里，把交易对手的组织 id 捞出来。

    做法很朴素：把六张表里含 org_id 的列全扫一遍，凡是等于我的那一行，
    另一边的 org_id 就是我的交易对手。
    """
    ids: set[int] = set()

    # 供应关联：厂商 ↔ 商家
    for vendor_id, merchant_id in db.execute(
        select(SupplyRelation.vendor_org_id, SupplyRelation.merchant_org_id).where(
            or_(
                SupplyRelation.vendor_org_id == org_id,
                SupplyRelation.merchant_org_id == org_id,
            )
        )
    ).all():
        ids.update((vendor_id, merchant_id))

    # 销售关联：医院 ↔ SPD
    for hospital_id, spd_id in db.execute(
        select(SalesRelation.hospital_org_id, SalesRelation.spd_org_id).where(
            or_(
                SalesRelation.hospital_org_id == org_id,
                SalesRelation.spd_org_id == org_id,
            )
        )
    ).all():
        ids.update((hospital_id, spd_id))

    # 供应订单：SPD ↔ 商家
    for spd_id, merchant_id in db.execute(
        select(SupplyOrder.spd_org_id, SupplyOrder.merchant_org_id).where(
            or_(
                SupplyOrder.spd_org_id == org_id,
                SupplyOrder.merchant_org_id == org_id,
            )
        )
    ).all():
        ids.update((spd_id, merchant_id))

    # 销售订单：医院 ↔ SPD
    for hospital_id, spd_id in db.execute(
        select(SalesOrder.hospital_org_id, SalesOrder.spd_org_id).where(
            or_(
                SalesOrder.hospital_org_id == org_id,
                SalesOrder.spd_org_id == org_id,
            )
        )
    ).all():
        ids.update((hospital_id, spd_id))

    # 医院归属申请：医院 ↔ SPD
    for hospital_id, spd_id in db.execute(
        select(HospitalBinding.hospital_org_id, HospitalBinding.spd_org_id).where(
            or_(
                HospitalBinding.hospital_org_id == org_id,
                HospitalBinding.spd_org_id == org_id,
            )
        )
    ).all():
        ids.update((hospital_id, spd_id))

    # 缺货需求单：医院 ↔ SPD
    for hospital_id, spd_id in db.execute(
        select(Requisition.hospital_org_id, Requisition.spd_org_id).where(
            or_(
                Requisition.hospital_org_id == org_id,
                Requisition.spd_org_id == org_id,
            )
        )
    ).all():
        ids.update((hospital_id, spd_id))

    return ids


def visible_org_ids(db: Session, actor: Actor) -> set[int]:
    """这个登录者能看见哪些组织的名称。"""
    # SPD 是平台运营方，看全部
    if actor.role in (Role.SPD_ADMIN, Role.SPD_OPERATOR):
        return set(db.scalars(select(Organization.id)).all())

    ids = {actor.org_id}

    # 所有 SPD 对所有人可见：医院要申请归属、下单要选交易主体，
    # 商家/厂商也要知道货是走哪个 SPD 结算的
    ids |= set(
        db.scalars(
            select(Organization.id).where(Organization.org_type == "spd")
        ).all()
    )

    # 厂商要选供货渠道商，所以能看到全部商家
    if actor.role is Role.VENDOR:
        ids |= set(
            db.scalars(
                select(Organization.id).where(Organization.org_type == "merchant")
            ).all()
        )

    # 加上我数据里出现过的交易对手
    ids |= _counterparty_ids(db, actor.org_id)

    return ids


def list_visible_orgs(db: Session, actor: Actor) -> list[Organization]:
    """按可见范围返回组织列表。"""
    ids = visible_org_ids(db, actor)
    return list(
        db.scalars(
            select(Organization)
            .where(Organization.id.in_(ids))
            .order_by(Organization.id)
        ).all()
    )


def visible_sku_ids(db: Session, actor: Actor) -> set[int]:
    """这个登录者能看见哪些商品的名称。

    和组织名录同一个思路：不是"有没有读权限"，而是"这条数据跟你有没有关系"。
    比如商家没有"读商品目录"的权限，但它供货的那些商品必须显示得出名字。
    """
    # SPD 是平台方，看全部
    if actor.role in (Role.SPD_ADMIN, Role.SPD_OPERATOR):
        return set(db.scalars(select(Sku.id)).all())

    ids: set[int] = set()
    org = actor.org_id

    if actor.role is Role.VENDOR:
        # 厂商：自己建的商品
        ids |= set(db.scalars(select(Sku.id).where(Sku.vendor_org_id == org)).all())

    if actor.role is Role.MERCHANT:
        # 商家：自己供货的商品（供应关联 + 采购订单行）
        ids |= set(
            db.scalars(
                select(SupplyRelation.sku_id).where(SupplyRelation.merchant_org_id == org)
            ).all()
        )
        ids |= set(
            db.scalars(
                select(SupplyOrderLine.sku_id)
                .join(SupplyOrder, SupplyOrder.id == SupplyOrderLine.order_id)
                .where(SupplyOrder.merchant_org_id == org)
            ).all()
        )

    if actor.role is Role.HOSPITAL:
        # 医院：和自己有销售关联 / 下过单的商品
        ids |= set(
            db.scalars(
                select(SalesRelation.sku_id).where(SalesRelation.hospital_org_id == org)
            ).all()
        )
        ids |= set(
            db.scalars(
                select(SalesOrderLine.sku_id)
                .join(SalesOrder, SalesOrder.id == SalesOrderLine.order_id)
                .where(SalesOrder.hospital_org_id == org)
            ).all()
        )

    return ids


def list_visible_skus(db: Session, actor: Actor) -> list[Sku]:
    """按可见范围返回商品名录（只用于显示名称）。"""
    ids = visible_sku_ids(db, actor)
    return list(db.scalars(select(Sku).where(Sku.id.in_(ids)).order_by(Sku.id)).all())
