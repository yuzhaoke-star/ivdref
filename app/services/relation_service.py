"""
关联服务 —— 供应关联与销售关联。

这两个"关联"是**能不能下单的前提**：
    供应关联（SKU × 商家）：约定谁供什么货、基准价多少、扣率多少
    销售关联（SKU × 医院）：约定医院买这个货多少钱、交易主体是哪个 SPD

★ 本文件对应原系统的 Q2 缺陷：
    原系统发货时可能"按谁库存多"自动把供货方换成另一个 SPD，
    导致实际发货方和合同上的交易主体对不上。
    这里的做法是：**交易主体（spd_org_id）在建立销售关联时就写死，
    之后任何修改接口都不提供改它的字段**——从接口设计上就不给改的机会。

★ 2026-12 改造：定价权与税务口径收口
------------------------------------
    1. 税率和发票类型不再由厂商填，改由 SPD 管理员在"发票口径"里统一配置。
    2. 管理员不再手填售价，改填**加价倍数**：售价 = 收购价 × 倍数。
    3. 关联可以"停用"（软删除）：停用后不能再用于新下单，历史单据仍然对得上账。
"""

from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.money import marked_up_price, markup, money, rate, supply_price
from app.domain.permission import Action, Actor, Resource, Role, assert_can
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.models.catalog import SalesRelation, Sku, SupplyRelation
from app.models.identity import Organization
from app.models.onboarding import BindingStatus, HospitalBinding
from app.services import invoice_service


def _apply_profile(relation, profile) -> None:
    """把发票口径"拍"到关联上（存快照，不存引用）。"""
    if profile is None:
        relation.invoice_profile_id = None
        relation.invoice_type = ""
        relation.tax_rate = Decimal("0")
        return
    relation.invoice_profile_id = profile.id
    relation.invoice_type = profile.invoice_type
    relation.tax_rate = profile.tax_rate


# ── 把领域层的 ValueError 翻译成 400 ──
# 领域层不依赖 Web 框架，抛的是 Python 自带的 ValueError；
# 不翻译的话 FastAPI 会返回 500（"服务器崩了"），而实际上只是"你填的数不合法"。
def _money(value) -> Decimal:
    try:
        return money(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _rate(value) -> Decimal:
    try:
        return rate(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _markup(value) -> Decimal:
    try:
        return markup(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _cost_of(supply_relation: SupplyRelation) -> Decimal:
    """收购价 = 供应关联基准价扣掉扣率后的实际进价。"""
    return supply_price(supply_relation.base_price, supply_relation.discount_rate)


def _reprice_sales_relations(db: Session, supply_relation: SupplyRelation) -> int:
    """供应侧价格变了，把依赖它的销售关联售价按倍数重算一遍。

    ★ 这就是"填倍数"比"填死价格"的好处：
    厂商调了进价，管理员不用挨条去改售价，倍数不变、售价自动跟上。
    已经下过的订单不受影响——订单行存的是下单那一刻的单价快照。
    """
    cost = _cost_of(supply_relation)
    relations = db.scalars(
        select(SalesRelation).where(
            SalesRelation.supply_relation_id == supply_relation.id,
            SalesRelation.is_active.is_(True),
        )
    ).all()
    for rel in relations:
        rel.sale_price = marked_up_price(cost, rel.markup_rate)
    return len(relations)


# ───────────────────────── 供应关联 ─────────────────────────


def create_supply_relation(
    db: Session,
    actor: Actor,
    sku_id: int,
    merchant_org_id: int,
    base_price: str | Decimal,
    discount_rate: str | Decimal = "0",
    lead_time_days: int = 0,
) -> SupplyRelation:
    """厂商建立供应关联：我的某个货，由某个商家供应。

    ★ 注意参数里**没有 tax_rate**。税率和发票类型由管理员统一配置，
    这里自动套用默认口径——厂商没有"自己定税率"的口子。
    """
    assert_can(actor.role, Resource.SUPPLY_RELATION, Action.CREATE)

    sku = db.get(Sku, sku_id)
    if sku is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "商品条目不存在")
    if sku.vendor_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能为本厂商名下的条目建供应关联")

    merchant = db.get(Organization, merchant_org_id)
    if merchant is None or merchant.org_type != "merchant":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "指定的商家不存在")

    price = _money(base_price)
    if price <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "基准价必须大于 0")

    duplicate = db.scalar(
        select(SupplyRelation).where(
            SupplyRelation.sku_id == sku_id,
            SupplyRelation.merchant_org_id == merchant_org_id,
            SupplyRelation.vendor_org_id == actor.org_id,
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "该商品与该商家之间已存在供应关联"
        )

    relation = SupplyRelation(
        sku_id=sku_id,
        merchant_org_id=merchant_org_id,
        vendor_org_id=actor.org_id,
        base_price=price,
        discount_rate=_rate(discount_rate),
        lead_time_days=max(0, lead_time_days),
        is_active=True,
    )
    _apply_profile(relation, invoice_service.resolve_profile(db))
    db.add(relation)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_supply_relation",
        resource_type="supply_relation",
        resource_id=relation.id,
        detail={
            "sku_id": sku_id,
            "merchant_org_id": merchant_org_id,
            "invoice_profile_id": relation.invoice_profile_id,
        },
    )
    db.commit()
    return relation


def update_supply_relation(
    db: Session,
    actor: Actor,
    relation_id: int,
    base_price: str | Decimal | None = None,
    discount_rate: str | Decimal | None = None,
    lead_time_days: int | None = None,
    invoice_profile_id: int | None = None,
) -> SupplyRelation:
    """修改供应关联。

    ★ 权责划分（这是原系统没有的）：
        厂商      可以改基准价、扣率、货期（货是他的）
        SPD 管理员 可以改扣率、货期、发票口径，但**不能改基准价**（定价权在厂商）
    """
    assert_can(actor.role, Resource.SUPPLY_RELATION, Action.UPDATE)

    relation = db.get(SupplyRelation, relation_id)
    if relation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "供应关联不存在")

    if actor.role is Role.VENDOR:
        if relation.vendor_org_id != actor.org_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "只能修改本厂商的供应关联")
        if invoice_profile_id is not None:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "发票口径由 SPD 管理员统一配置，厂商不能修改"
            )
        if base_price is not None:
            price = _money(base_price)
            if price <= 0:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "基准价必须大于 0")
            relation.base_price = price
    elif actor.role is Role.SPD_ADMIN:
        if base_price is not None:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "基准价由厂商定价，SPD 不能修改"
            )
        if invoice_profile_id is not None:
            _apply_profile(
                relation, invoice_service.resolve_profile(db, actor.org_id, invoice_profile_id)
            )
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权修改供应关联")

    # 基准价或扣率变了，收购价就变了 → 依赖它的销售关联要按倍数重算
    price_changed = base_price is not None
    if discount_rate is not None:
        relation.discount_rate = _rate(discount_rate)
        price_changed = True
    if lead_time_days is not None:
        relation.lead_time_days = max(0, lead_time_days)

    repriced = _reprice_sales_relations(db, relation) if price_changed else 0

    write_audit(
        db,
        actor_id=actor.user_id,
        action="update_supply_relation",
        resource_type="supply_relation",
        resource_id=relation.id,
        detail={
            "base_price": str(relation.base_price),
            "discount_rate": str(relation.discount_rate),
            "invoice_profile_id": relation.invoice_profile_id,
            "repriced_sales_relations": repriced,
        },
    )
    db.commit()
    return relation


def set_supply_relation_active(
    db: Session, actor: Actor, relation_id: int, active: bool
) -> SupplyRelation:
    """停用 / 恢复供应关联。

    ★ 停用不是删除：
    关联一旦被订单行引用，物理删掉历史单据就查不到"当时是按哪条关联下的单"。
    所以只把 is_active 置为 False——不能再用于新下单，老数据原封不动。
    """
    assert_can(actor.role, Resource.SUPPLY_RELATION, Action.DELETE)

    relation = db.get(SupplyRelation, relation_id)
    if relation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "供应关联不存在")
    if actor.role is Role.VENDOR and relation.vendor_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能停用本厂商的供应关联")

    relation.is_active = active

    write_audit(
        db,
        actor_id=actor.user_id,
        action="activate_supply_relation" if active else "deactivate_supply_relation",
        resource_type="supply_relation",
        resource_id=relation.id,
        detail={"is_active": active},
    )
    db.commit()
    return relation


def list_supply_relations(
    db: Session,
    actor: Actor,
    sku_id: int | None = None,
    merchant_org_id: int | None = None,
    include_inactive: bool = False,
    page: int = 1,
    size: int = 20,
) -> Page:
    """供应关联列表。厂商看自己供的，商家看别人供自己的，SPD 看全部。

    默认只返回启用中的——这样"停用"之后它自然从下拉里消失，
    不用在每个下单的地方再写一遍过滤。
    """
    assert_can(actor.role, Resource.SUPPLY_RELATION, Action.READ)

    stmt = select(SupplyRelation)
    if actor.role is Role.VENDOR:
        stmt = stmt.where(SupplyRelation.vendor_org_id == actor.org_id)
    elif actor.role is Role.MERCHANT:
        stmt = stmt.where(SupplyRelation.merchant_org_id == actor.org_id)

    if sku_id is not None:
        stmt = stmt.where(SupplyRelation.sku_id == sku_id)
    if merchant_org_id is not None:
        stmt = stmt.where(SupplyRelation.merchant_org_id == merchant_org_id)
    if not include_inactive:
        stmt = stmt.where(SupplyRelation.is_active.is_(True))

    return paginate(db, stmt.order_by(SupplyRelation.id.desc()), page, size)


# ───────────────────────── 销售关联 ─────────────────────────


def create_sales_relation(
    db: Session,
    actor: Actor,
    hospital_org_id: int,
    sku_id: int,
    supply_relation_id: int,
    markup_rate: str | Decimal,
    discount_rate: str | Decimal = "0",
    invoice_profile_id: int | None = None,
) -> SalesRelation:
    """SPD 管理员建立销售关联：某个货卖给某家医院，按收购价的几倍卖。

    ★ 三条硬规则：
        1. 医院必须已经**审核通过**归属本 SPD——没归属关系的医院不能定价。
           （原系统 Q1：归属是人工改库的，所以这里经常出现"给别家医院定价"）
        2. 交易主体 spd_org_id = 当前管理员所属 SPD，写死不可改（Q2）。
        3. 售价由系统按"收购价 × 倍数"算出来，管理员不直接填价格。
    """
    assert_can(actor.role, Resource.SALES_RELATION, Action.CREATE)

    hospital = db.get(Organization, hospital_org_id)
    if hospital is None or hospital.org_type != "hospital":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "指定的医院不存在")

    binding = db.scalar(
        select(HospitalBinding).where(
            HospitalBinding.hospital_org_id == hospital_org_id,
            HospitalBinding.spd_org_id == actor.org_id,
            HospitalBinding.status == BindingStatus.APPROVED.value,
        )
    )
    if binding is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "该医院尚未归属本 SPD，无法建立销售关联（请先完成归属审核）",
        )

    supply_relation = db.get(SupplyRelation, supply_relation_id)
    if supply_relation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "供应关联不存在")
    if supply_relation.sku_id != sku_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "供应关联与商品不匹配")
    if not supply_relation.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该供应关联已停用，不能基于它定价")

    factor = _markup(markup_rate)

    duplicate = db.scalar(
        select(SalesRelation).where(
            SalesRelation.sku_id == sku_id,
            SalesRelation.hospital_org_id == hospital_org_id,
            SalesRelation.spd_org_id == actor.org_id,
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "该商品与该医院之间已存在销售关联"
        )

    relation = SalesRelation(
        sku_id=sku_id,
        hospital_org_id=hospital_org_id,
        spd_org_id=actor.org_id,  # ★ 交易主体锁定
        supply_relation_id=supply_relation_id,
        markup_rate=factor,
        sale_price=marked_up_price(_cost_of(supply_relation), factor),
        discount_rate=_rate(discount_rate),
        is_active=True,
    )
    _apply_profile(
        relation, invoice_service.resolve_profile(db, actor.org_id, invoice_profile_id)
    )
    db.add(relation)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_sales_relation",
        resource_type="sales_relation",
        resource_id=relation.id,
        detail={
            "hospital_org_id": hospital_org_id,
            "sku_id": sku_id,
            "markup_rate": str(factor),
            "sale_price": str(relation.sale_price),
        },
    )
    db.commit()
    return relation


def update_sales_relation(
    db: Session,
    actor: Actor,
    relation_id: int,
    markup_rate: str | Decimal | None = None,
    discount_rate: str | Decimal | None = None,
    invoice_profile_id: int | None = None,
) -> SalesRelation:
    """SPD 管理员调整倍数（售价自动重算）。

    ★ 注意参数里**没有 spd_org_id**——交易主体从接口设计上就改不了。
    ★ 也**没有 sale_price**——售价只能通过改倍数来变。
    """
    assert_can(actor.role, Resource.SALES_RELATION, Action.UPDATE)

    relation = db.get(SalesRelation, relation_id)
    if relation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "销售关联不存在")
    if relation.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能修改本 SPD 的销售关联")

    supply_relation = db.get(SupplyRelation, relation.supply_relation_id)
    if supply_relation is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "关联的供应关联不存在")

    if markup_rate is not None:
        relation.markup_rate = _markup(markup_rate)
    if discount_rate is not None:
        relation.discount_rate = _rate(discount_rate)
    if invoice_profile_id is not None:
        _apply_profile(
            relation, invoice_service.resolve_profile(db, actor.org_id, invoice_profile_id)
        )

    # 无论改了倍数还是供应侧价格变了，都以"收购价 × 倍数"为准重算一次
    relation.sale_price = marked_up_price(_cost_of(supply_relation), relation.markup_rate)

    write_audit(
        db,
        actor_id=actor.user_id,
        action="update_sales_relation",
        resource_type="sales_relation",
        resource_id=relation.id,
        detail={
            "markup_rate": str(relation.markup_rate),
            "sale_price": str(relation.sale_price),
            "discount_rate": str(relation.discount_rate),
        },
    )
    db.commit()
    return relation


def set_sales_relation_active(
    db: Session, actor: Actor, relation_id: int, active: bool
) -> SalesRelation:
    """停用 / 恢复销售关联。停用后医院不能再用它下单。"""
    assert_can(actor.role, Resource.SALES_RELATION, Action.DELETE)

    relation = db.get(SalesRelation, relation_id)
    if relation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "销售关联不存在")
    if relation.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能停用本 SPD 的销售关联")

    relation.is_active = active

    write_audit(
        db,
        actor_id=actor.user_id,
        action="activate_sales_relation" if active else "deactivate_sales_relation",
        resource_type="sales_relation",
        resource_id=relation.id,
        detail={"is_active": active},
    )
    db.commit()
    return relation


def list_sales_relations(
    db: Session,
    actor: Actor,
    hospital_org_id: int | None = None,
    sku_id: int | None = None,
    include_inactive: bool = False,
    page: int = 1,
    size: int = 20,
) -> Page:
    """销售关联列表。

    医院看自己的；SPD 看本 SPD 的；厂商看"自己名下商品"的。
    """
    assert_can(actor.role, Resource.SALES_RELATION, Action.READ)

    stmt = select(SalesRelation)
    if actor.role is Role.HOSPITAL:
        stmt = stmt.where(SalesRelation.hospital_org_id == actor.org_id)
    elif actor.role in (Role.SPD_ADMIN, Role.SPD_OPERATOR):
        stmt = stmt.where(SalesRelation.spd_org_id == actor.org_id)
    elif actor.role is Role.VENDOR:
        stmt = stmt.where(
            SalesRelation.sku_id.in_(
                select(Sku.id).where(Sku.vendor_org_id == actor.org_id)
            )
        )

    if hospital_org_id is not None:
        stmt = stmt.where(SalesRelation.hospital_org_id == hospital_org_id)
    if sku_id is not None:
        stmt = stmt.where(SalesRelation.sku_id == sku_id)
    if not include_inactive:
        stmt = stmt.where(SalesRelation.is_active.is_(True))

    return paginate(db, stmt.order_by(SalesRelation.id.desc()), page, size)
