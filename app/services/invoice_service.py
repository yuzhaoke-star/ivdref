"""
发票口径服务 —— 税率与发票类型的**唯一来源**。

★ 为什么要有这个模块？
----------------------
改之前，税率散落在两个地方由两拨人填：
    厂商在"供应关联"里填一次，SPD 管理员在"销售关联"里再填一次。
同一个 SPD 的同一批货，采购和销售可能填出两个税率，
财务对账时根本说不清哪个是对的。

改之后：税率和发票类型只在**这张表里定义一次**，由 SPD 管理员维护。
关联建立时自动套用，厂商和商家只能看、不能填。

这叫"单一事实来源"（single source of truth）——
和库存数字只由 stock_engine 算，是同一个思路：
**同一件事只允许有一个地方说了算。**

★ 为什么关联上还要存一份 tax_rate / invoice_type 快照？
因为口径会变。管理员把专票 13% 改成 13%→9%，不代表上个月已经下过的单
也要按新税率重算。订单和关联上存"当时的口径"，才能让历史单据永远对得上账。
"""

from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.money import rate
from app.domain.permission import Action, Actor, Resource, Role, assert_can
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.models.catalog import InvoiceProfile, InvoiceType

VALID_TYPES = {t.value for t in InvoiceType}


def _rate(value):
    """把领域层抛的 ValueError 翻译成 400。

    ★ 为什么要包一层？
    领域层（app/domain/money.py）不该依赖 Web 框架，所以它抛的是 Python 自带的
    ValueError。不翻译的话，FastAPI 会当成程序崩了，返回 500——
    明明是"你填的税率不合法"，客户端却以为是服务器坏了。
    """
    try:
        return rate(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _check_type(invoice_type: str) -> None:
    if invoice_type not in VALID_TYPES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"未知的发票类型 {invoice_type}，可选：{sorted(VALID_TYPES)}",
        )


def create_invoice_profile(
    db: Session,
    actor: Actor,
    name: str,
    invoice_type: str,
    tax_rate: str | Decimal = "0",
    is_default: bool = False,
) -> InvoiceProfile:
    """SPD 管理员新建一条发票口径。"""
    assert_can(actor.role, Resource.INVOICE_PROFILE, Action.CREATE)
    _check_type(invoice_type)

    profile = InvoiceProfile(
        spd_org_id=actor.org_id,  # ★ 归属由登录身份决定，不接受客户端传
        name=name,
        invoice_type=invoice_type,
        tax_rate=_rate(tax_rate),
        is_default=False,  # 先按"非默认"插入，下面再改——见 _clear_other_defaults 的说明
        is_active=True,
    )
    db.add(profile)
    db.flush()

    if is_default:
        _clear_other_defaults(db, actor.org_id, profile.id)
        profile.is_default = True
        db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_invoice_profile",
        resource_type="invoice_profile",
        resource_id=profile.id,
        detail={"name": name, "invoice_type": invoice_type, "tax_rate": str(profile.tax_rate)},
    )
    db.commit()
    return profile


def update_invoice_profile(
    db: Session,
    actor: Actor,
    profile_id: int,
    name: str | None = None,
    invoice_type: str | None = None,
    tax_rate: str | Decimal | None = None,
    is_default: bool | None = None,
    is_active: bool | None = None,
) -> InvoiceProfile:
    """SPD 管理员修改发票口径。"""
    assert_can(actor.role, Resource.INVOICE_PROFILE, Action.UPDATE)

    profile = db.get(InvoiceProfile, profile_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "发票口径不存在")
    if profile.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能修改本 SPD 的发票口径")

    if name is not None:
        profile.name = name
    if invoice_type is not None:
        _check_type(invoice_type)
        profile.invoice_type = invoice_type
    if tax_rate is not None:
        profile.tax_rate = _rate(tax_rate)
    if is_active is not None:
        if not is_active and profile.is_default:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "默认口径不能停用，请先把另一条设为默认",
            )
        profile.is_active = is_active
    if is_default is not None:
        if is_default:
            # ★ 顺序很重要：必须先清掉别的默认，再把这条设为默认。
            # 反过来的话，中间那一瞬间会有两条默认，直接撞上唯一索引。
            _clear_other_defaults(db, actor.org_id, profile.id)
            profile.is_default = True
            profile.is_active = True
        else:
            profile.is_default = False
        db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="update_invoice_profile",
        resource_type="invoice_profile",
        resource_id=profile.id,
        detail={
            "name": profile.name,
            "invoice_type": profile.invoice_type,
            "tax_rate": str(profile.tax_rate),
            "is_default": profile.is_default,
            "is_active": profile.is_active,
        },
    )
    db.commit()
    return profile


def deactivate_invoice_profile(db: Session, actor: Actor, profile_id: int) -> InvoiceProfile:
    """停用一条发票口径（软删除）。

    为什么不物理删除？因为供应关联、销售关联、订单行都存着它的 id。
    删掉之后历史单据就成了"指向不存在的东西"，对账时查不到当时的税率。
    """
    assert_can(actor.role, Resource.INVOICE_PROFILE, Action.DELETE)
    return update_invoice_profile(db, actor, profile_id, is_active=False)


def list_invoice_profiles(
    db: Session,
    actor: Actor,
    include_inactive: bool = False,
    page: int = 1,
    size: int = 50,
) -> Page:
    """发票口径列表。所有角色都能读（要显示税率），只有管理员能写。"""
    assert_can(actor.role, Resource.INVOICE_PROFILE, Action.READ)

    stmt = select(InvoiceProfile)
    # SPD 只能看本 SPD 的口径；其他角色看全部（他们要显示自己关联上的税率）
    if actor.role in (Role.SPD_ADMIN, Role.SPD_OPERATOR):
        stmt = stmt.where(InvoiceProfile.spd_org_id == actor.org_id)
    if not include_inactive:
        stmt = stmt.where(InvoiceProfile.is_active.is_(True))

    return paginate(db, stmt.order_by(InvoiceProfile.id), page, size)


def resolve_profile(
    db: Session, spd_org_id: int | None = None, profile_id: int | None = None
) -> InvoiceProfile | None:
    """给一条关联挑发票口径。

    优先级：显式指定的 > 该 SPD 的默认 > 任意启用中的默认 > 任意启用中的第一条。
    找不到就返回 None——调用方会把税率记成 0，并提示管理员去配置。
    """
    if profile_id is not None:
        profile = db.get(InvoiceProfile, profile_id)
        if profile is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "指定的发票口径不存在")
        if not profile.is_active:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "该发票口径已停用，不能用于新关联")
        if spd_org_id is not None and profile.spd_org_id != spd_org_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "不能使用其他 SPD 的发票口径")
        return profile

    stmt = select(InvoiceProfile).where(InvoiceProfile.is_active.is_(True))
    if spd_org_id is not None:
        scoped = stmt.where(InvoiceProfile.spd_org_id == spd_org_id)
        found = db.scalar(scoped.where(InvoiceProfile.is_default.is_(True)))
        if found is not None:
            return found
        found = db.scalar(scoped.order_by(InvoiceProfile.id))
        if found is not None:
            return found

    # 供应关联本身不绑定 SPD（它是厂商↔商家的约定），
    # 所以这里退一步用"全局默认"。当前部署只有一个 SPD 运营方，不会有歧义。
    found = db.scalar(stmt.where(InvoiceProfile.is_default.is_(True)))
    if found is not None:
        return found
    return db.scalar(stmt.order_by(InvoiceProfile.id))


def _clear_other_defaults(db: Session, spd_org_id: int, keep_id: int) -> None:
    """同一个 SPD 只能有一条默认口径——把其他条目的默认标记清掉。"""
    others = db.scalars(
        select(InvoiceProfile).where(
            InvoiceProfile.spd_org_id == spd_org_id,
            InvoiceProfile.id != keep_id,
            InvoiceProfile.is_default.is_(True),
        )
    ).all()
    for other in others:
        other.is_default = False
