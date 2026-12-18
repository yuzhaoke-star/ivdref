"""
目录服务 —— 商品（SKU）、资质文件、商家凭证、仓库。

这一组是"主数据"：它们不是每天发生的业务单据，而是系统的基础字典。
原系统里这块的问题主要是**有表无接口**——数据只能靠人工导，
厂商传了资质没人能审，商家改了凭证没人知道。

★ 本文件里一个值得学的设计：**软删除（归档）而不是真删**。
    SKU 被订单行、库存流水引用着。如果真把它从数据库删掉，
    历史订单就查不到"当时买的是什么"了，流水也对不上账。
    所以这里只把 is_archived 置为 True——数据还在，只是不再出现在新业务里。
"""

from dataclasses import dataclass
from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.domain.expiry import expiry_state
from app.domain.permission import Action, Actor, Resource, Role, assert_can
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.models.catalog import (
    AuditStatus,
    MerchantCredential,
    Qualification,
    SalesRelation,
    Sku,
    SkuType,
)
from app.models.inventory import Warehouse

# ───────────────────────── SKU ─────────────────────────


@dataclass(frozen=True)
class QualificationInput:
    """建商品时顺带提交的资质。

    ★ 为什么用 dataclass 而不是直接收 Pydantic 模型？
    服务层不该依赖"HTTP 接口长什么样"——将来如果加个批量导入脚本也要建商品，
    它直接构造这个 dataclass 就行，不用假装自己是个 HTTP 请求。
    """

    qualification_type: str
    file_name: str
    file_path: str
    valid_from: date | None = None
    valid_to: date | None = None


def create_sku(
    db: Session,
    actor: Actor,
    sku_type: str,
    code: str,
    name: str,
    model: str = "",
    category: str = "",
    origin: str = "",
    qualification: QualificationInput | None = None,
) -> Sku:
    """厂商新建商品条目。

    vendor_org_id 不用前端传——直接取 actor.org_id。
    这是个安全习惯：**"属于谁"这种字段永远由服务端从登录身份推导，
    不接受客户端传值**，否则别人传个别人的组织 id 就能往别人名下塞数据。

    ★ qualification 选填：允许建商品时把注册证一起交上来。
    资质照样进"待审核"，不会因为是顺带提交的就跳过人工确认。
    商品和资质在**同一个事务**里一起成功或一起失败——
    不会出现"商品建好了、资质没挂上"的半截数据。
    """
    assert_can(actor.role, Resource.CATALOG, Action.CREATE)

    if sku_type not in {t.value for t in SkuType}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"未知的条目类型 {sku_type}")

    duplicate = db.scalar(
        select(Sku).where(Sku.vendor_org_id == actor.org_id, Sku.code == code)
    )
    if duplicate is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"本厂商下已存在编码 {code}")

    if qualification is not None:
        if (
            qualification.valid_from
            and qualification.valid_to
            and qualification.valid_to < qualification.valid_from
        ):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "资质到期日不能早于生效日")

    sku = Sku(
        sku_type=sku_type,
        code=code,
        name=name,
        model=model,
        category=category,
        origin=origin,
        vendor_org_id=actor.org_id,
    )
    db.add(sku)
    db.flush()  # 拿到 sku.id，资质要引用它

    if qualification is not None:
        qual = Qualification(
            sku_id=sku.id,
            vendor_org_id=actor.org_id,
            qualification_type=qualification.qualification_type,
            file_name=qualification.file_name,
            file_path=qualification.file_path,
            valid_from=qualification.valid_from,
            valid_to=qualification.valid_to,
            audit_status=AuditStatus.PENDING.value,
        )
        db.add(qual)
        db.flush()
        write_audit(
            db,
            actor_id=actor.user_id,
            action="create_qualification",
            resource_type="qualification",
            resource_id=qual.id,
            detail={"sku_id": sku.id, "type": qualification.qualification_type},
        )

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_sku",
        resource_type="sku",
        resource_id=sku.id,
        detail={"code": code, "name": name, "with_qualification": qualification is not None},
    )
    db.commit()
    return sku


def update_sku(
    db: Session,
    actor: Actor,
    sku_id: int,
    name: str | None = None,
    model: str | None = None,
    category: str | None = None,
    origin: str | None = None,
) -> Sku:
    """厂商修改商品条目。

    注意：code（编码）刻意**不允许改**。编码是外部对账用的标识，
    改了会让历史单据对不上。要改就归档旧的、新建一个。
    """
    assert_can(actor.role, Resource.CATALOG, Action.UPDATE)

    sku = _get_owned_sku(db, actor, sku_id)

    # 只改传了的字段（None 表示"这个字段不动"）
    if name is not None:
        sku.name = name
    if model is not None:
        sku.model = model
    if category is not None:
        sku.category = category
    if origin is not None:
        sku.origin = origin

    write_audit(
        db,
        actor_id=actor.user_id,
        action="update_sku",
        resource_type="sku",
        resource_id=sku.id,
        detail={"name": sku.name, "model": sku.model},
    )
    db.commit()
    return sku


def archive_sku(db: Session, actor: Actor, sku_id: int) -> Sku:
    """归档商品（软删除）。"""
    assert_can(actor.role, Resource.CATALOG, Action.DELETE)

    sku = _get_owned_sku(db, actor, sku_id)
    sku.is_archived = True

    write_audit(
        db,
        actor_id=actor.user_id,
        action="archive_sku",
        resource_type="sku",
        resource_id=sku.id,
        detail={"code": sku.code},
    )
    db.commit()
    return sku


def _get_owned_sku(db: Session, actor: Actor, sku_id: int) -> Sku:
    """取一个 SKU，并确认它属于当前厂商。

    "存在性"和"归属"一起校验——不存在的返回 404，不属于你的返回 403。
    """
    sku = db.get(Sku, sku_id)
    if sku is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "商品条目不存在")
    if sku.vendor_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能操作本厂商名下的条目")
    return sku


def list_skus(
    db: Session,
    actor: Actor,
    keyword: str = "",
    sku_type: str = "",
    include_archived: bool = False,
    page: int = 1,
    size: int = 20,
) -> Page:
    """商品列表。不同角色看到的数据范围不同：

        厂商    只看自己名下的
        医院    只看"和自己有销售关联"的（没建立关联的货医院不该看到）
        SPD     看全部（他们要管全区的货）

    这就是"数据范围（scope）"——同样是"读"，能看到多少取决于你是谁。
    """
    assert_can(actor.role, Resource.CATALOG, Action.READ)

    stmt = select(Sku)

    if actor.role is Role.VENDOR:
        stmt = stmt.where(Sku.vendor_org_id == actor.org_id)
    elif actor.role is Role.HOSPITAL:
        # 子查询：先找出"和我有销售关联的 sku_id"，再限定 SKU 在这个集合里
        stmt = stmt.where(
            Sku.id.in_(
                select(SalesRelation.sku_id).where(
                    SalesRelation.hospital_org_id == actor.org_id
                )
            )
        )

    if keyword:
        # ilike 是不区分大小写的模糊匹配，% 是通配符
        stmt = stmt.where(
            or_(Sku.name.ilike(f"%{keyword}%"), Sku.code.ilike(f"%{keyword}%"))
        )
    if sku_type:
        stmt = stmt.where(Sku.sku_type == sku_type)
    if not include_archived:
        stmt = stmt.where(Sku.is_archived.is_(False))

    return paginate(db, stmt.order_by(Sku.id.desc()), page, size)


# ───────────────────────── 资质文件 ─────────────────────────


def create_qualification(
    db: Session,
    actor: Actor,
    sku_id: int,
    qualification_type: str,
    file_name: str,
    file_path: str,
    valid_from: date | None = None,
    valid_to: date | None = None,
) -> Qualification:
    """厂商给商品挂资质文件（注册证等）。提交后进入待审核。"""
    assert_can(actor.role, Resource.QUALIFICATION, Action.CREATE)

    sku = _get_owned_sku(db, actor, sku_id)

    if valid_from and valid_to and valid_to < valid_from:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "到期日不能早于生效日")

    qual = Qualification(
        sku_id=sku.id,
        vendor_org_id=actor.org_id,
        qualification_type=qualification_type,
        file_name=file_name,
        file_path=file_path,
        valid_from=valid_from,
        valid_to=valid_to,
        audit_status=AuditStatus.PENDING.value,
    )
    db.add(qual)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_qualification",
        resource_type="qualification",
        resource_id=qual.id,
        detail={"sku_id": sku.id, "type": qualification_type},
    )
    db.commit()
    return qual


def review_qualification(
    db: Session, actor: Actor, qualification_id: int, approve: bool, reason: str = ""
) -> Qualification:
    """SPD 管理员审核资质。

    ★ 人工审核是最终结论。注意这里**不做**"AI 自动通过"——
    原系统里有 AI 分析字段，但结论必须由人签字。
    """
    assert_can(actor.role, Resource.QUALIFICATION, Action.APPROVE)

    qual = db.get(Qualification, qualification_id)
    if qual is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "资质文件不存在")
    if qual.audit_status != AuditStatus.PENDING.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该资质已被审核过")
    if not approve and not reason:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "拒绝时必须填写原因")

    qual.audit_status = (
        AuditStatus.APPROVED.value if approve else AuditStatus.REJECTED.value
    )
    qual.audited_by = actor.user_id
    qual.reject_reason = "" if approve else reason

    write_audit(
        db,
        actor_id=actor.user_id,
        action="review_qualification",
        resource_type="qualification",
        resource_id=qual.id,
        detail={"approve": approve, "reason": reason},
    )
    db.commit()
    return qual


def list_qualifications(
    db: Session,
    actor: Actor,
    sku_id: int | None = None,
    audit_status: str = "",
    page: int = 1,
    size: int = 20,
) -> Page:
    """资质列表。厂商看自己的，医院看得到自己关联商品的，SPD 看全部。"""
    assert_can(actor.role, Resource.QUALIFICATION, Action.READ)

    stmt = select(Qualification)
    if actor.role is Role.VENDOR:
        stmt = stmt.where(Qualification.vendor_org_id == actor.org_id)
    elif actor.role is Role.HOSPITAL:
        stmt = stmt.where(
            Qualification.sku_id.in_(
                select(SalesRelation.sku_id).where(
                    SalesRelation.hospital_org_id == actor.org_id
                )
            )
        )

    if sku_id is not None:
        stmt = stmt.where(Qualification.sku_id == sku_id)
    if audit_status:
        stmt = stmt.where(Qualification.audit_status == audit_status)

    return paginate(db, stmt.order_by(Qualification.id.desc()), page, size)


def qualification_expiry_state(qual: Qualification) -> str:
    """给前端用的便捷函数：这个资质现在是什么有效期状态。"""
    return expiry_state(qual.valid_to)


# ───────────────────────── 商家凭证 ─────────────────────────


def create_credential(
    db: Session,
    actor: Actor,
    credential_type: str,
    credential_no: str = "",
    issuer: str = "",
    file_path: str = "",
    valid_from: date | None = None,
    valid_to: date | None = None,
    remark: str = "",
) -> MerchantCredential:
    """商家提交自己的凭证（营业执照、经营许可证等）。"""
    assert_can(actor.role, Resource.CREDENTIAL, Action.CREATE)

    if valid_from and valid_to and valid_to < valid_from:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "到期日不能早于生效日")

    cred = MerchantCredential(
        merchant_org_id=actor.org_id,  # ★ 同样：归属由登录身份决定
        credential_type=credential_type,
        credential_no=credential_no,
        issuer=issuer,
        file_path=file_path,
        valid_from=valid_from,
        valid_to=valid_to,
        audit_status=AuditStatus.PENDING.value,
        remark=remark,
    )
    db.add(cred)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_credential",
        resource_type="merchant_credential",
        resource_id=cred.id,
        detail={"type": credential_type, "no": credential_no},
    )
    db.commit()
    return cred


def update_credential(
    db: Session,
    actor: Actor,
    credential_id: int,
    credential_no: str | None = None,
    issuer: str | None = None,
    file_path: str | None = None,
    valid_from: date | None = None,
    valid_to: date | None = None,
    remark: str | None = None,
) -> MerchantCredential:
    """商家修改凭证。

    ★ 关键规则：**改过就重新审核**。
    原系统里商家凭证只能新增、不能改（改是隐藏接口）。
    这里允许改，但只要动了内容，审核状态就退回 pending——
    否则会出现"审核通过之后偷偷改内容"这种漏洞。
    """
    assert_can(actor.role, Resource.CREDENTIAL, Action.UPDATE)

    cred = db.get(MerchantCredential, credential_id)
    if cred is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "凭证不存在")
    if cred.merchant_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能修改本商家的凭证")

    changed = False
    for field, value in {
        "credential_no": credential_no,
        "issuer": issuer,
        "file_path": file_path,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "remark": remark,
    }.items():
        if value is not None:
            setattr(cred, field, value)
            changed = True

    if changed:
        cred.audit_status = AuditStatus.PENDING.value  # 重新审核
        cred.reject_reason = ""

    write_audit(
        db,
        actor_id=actor.user_id,
        action="update_credential",
        resource_type="merchant_credential",
        resource_id=cred.id,
        detail={"re_audit": changed},
    )
    db.commit()
    return cred


def review_credential(
    db: Session, actor: Actor, credential_id: int, approve: bool, reason: str = ""
) -> MerchantCredential:
    """SPD 管理员审核商家凭证。"""
    assert_can(actor.role, Resource.CREDENTIAL, Action.APPROVE)

    cred = db.get(MerchantCredential, credential_id)
    if cred is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "凭证不存在")
    if cred.audit_status != AuditStatus.PENDING.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该凭证已被审核过")
    if not approve and not reason:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "拒绝时必须填写原因")

    cred.audit_status = (
        AuditStatus.APPROVED.value if approve else AuditStatus.REJECTED.value
    )
    cred.reject_reason = "" if approve else reason
    cred.remark = cred.remark if approve else f"{cred.remark} | 审核意见：{reason}".strip()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="review_credential",
        resource_type="merchant_credential",
        resource_id=cred.id,
        detail={"approve": approve, "reason": reason},
    )
    db.commit()
    return cred


def list_credentials(
    db: Session,
    actor: Actor,
    audit_status: str = "",
    page: int = 1,
    size: int = 20,
) -> Page:
    """凭证列表。商家看自己的，SPD 看全部。

    厂商虽然矩阵里有 CREDENTIAL 的读权限，但凭证属于商家组织，
    按"只能看自己组织"的数据范围过滤后自然为空——不会越权看到别人的。
    """
    assert_can(actor.role, Resource.CREDENTIAL, Action.READ)

    stmt = select(MerchantCredential)
    if actor.role is Role.MERCHANT:
        stmt = stmt.where(MerchantCredential.merchant_org_id == actor.org_id)
    elif actor.role is Role.VENDOR:
        stmt = stmt.where(MerchantCredential.merchant_org_id == actor.org_id)

    if audit_status:
        stmt = stmt.where(MerchantCredential.audit_status == audit_status)

    return paginate(db, stmt.order_by(MerchantCredential.id.desc()), page, size)


# ───────────────────────── 仓库 ─────────────────────────


def create_warehouse(db: Session, actor: Actor, name: str) -> Warehouse:
    """SPD 管理员建仓库。仓库归属当前 SPD 组织。"""
    assert_can(actor.role, Resource.WAREHOUSE, Action.CREATE)

    duplicate = db.scalar(
        select(Warehouse).where(
            Warehouse.owner_org_id == actor.org_id, Warehouse.name == name
        )
    )
    if duplicate is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"已存在同名仓库 {name}")

    warehouse = Warehouse(name=name, owner_org_id=actor.org_id)
    db.add(warehouse)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_warehouse",
        resource_type="warehouse",
        resource_id=warehouse.id,
        detail={"name": name},
    )
    db.commit()
    return warehouse


def list_warehouses(db: Session, actor: Actor, page: int = 1, size: int = 20) -> Page:
    """仓库列表。SPD 只能看自己组织的仓库。"""
    assert_can(actor.role, Resource.WAREHOUSE, Action.READ)

    stmt = select(Warehouse).where(Warehouse.owner_org_id == actor.org_id)
    return paginate(db, stmt.order_by(Warehouse.id.desc()), page, size)
