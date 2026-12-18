"""
目录接口：商品、资质、凭证、仓库、供应关联、销售关联。

★ Query 参数是什么？
--------------------
URL 里 ?page=2&size=10 这种叫**查询参数**，用 Query() 声明。
    路径参数（/skus/{sku_id}）：定位"哪一个"
    查询参数（?page=2）      ：过滤/分页这类可选条件

ge=1 表示"大于等于 1"——Pydantic 会自动校验，填 0 或负数直接返回 422。
"""

from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.expiry import expiry_state
from app.domain.money import supply_price
from app.domain.permission import Actor
from app.infra.db import get_db
from app.infra.security import get_current_actor
from app.models.catalog import MerchantCredential, Qualification, SupplyRelation
from app.schemas.catalog import (
    CredentialCreateRequest,
    CredentialResponse,
    CredentialUpdateRequest,
    InvoiceProfileCreateRequest,
    InvoiceProfileResponse,
    InvoiceProfileUpdateRequest,
    QualificationCreateRequest,
    QualificationResponse,
    ReviewRequest,
    SalesRelationCreateRequest,
    SalesRelationResponse,
    SalesRelationUpdateRequest,
    SkuCreateRequest,
    SkuResponse,
    SkuUpdateRequest,
    SupplyRelationCreateRequest,
    SupplyRelationResponse,
    SupplyRelationUpdateRequest,
    WarehouseCreateRequest,
    WarehouseResponse,
)
from app.schemas.common import Page, build_page
from app.services import catalog_service, invoice_service, relation_service

router = APIRouter(prefix="/api", tags=["目录与关联"])


def _qual_response(qual: Qualification) -> QualificationResponse:
    """转成响应对象，并补上有效期状态。

    expiry_state 是"算出来的"，数据库里没有这个字段——
    这类"每次查都要现算"的值不适合存库（存了就要维护一致性）。
    """
    resp = QualificationResponse.model_validate(qual)
    resp.expiry_state = expiry_state(qual.valid_to)
    return resp


def _cred_response(cred: MerchantCredential) -> CredentialResponse:
    resp = CredentialResponse.model_validate(cred)
    resp.expiry_state = expiry_state(cred.valid_to)
    return resp


# ───────────────────────── SKU ─────────────────────────


@router.post("/skus", response_model=SkuResponse)
def create_sku(
    req: SkuCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SkuResponse:
    """厂商新建商品条目（可以顺带提交资质）。"""
    qualification = None
    if req.qualification is not None:
        qualification = catalog_service.QualificationInput(
            qualification_type=req.qualification.qualification_type,
            file_name=req.qualification.file_name,
            file_path=req.qualification.file_path,
            valid_from=req.qualification.valid_from,
            valid_to=req.qualification.valid_to,
        )
    sku = catalog_service.create_sku(
        db,
        actor,
        req.sku_type,
        req.code,
        req.name,
        req.model,
        req.category,
        req.origin,
        qualification,
    )
    return SkuResponse.model_validate(sku)


@router.patch("/skus/{sku_id}", response_model=SkuResponse)
def update_sku(
    sku_id: int,
    req: SkuUpdateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SkuResponse:
    """厂商修改商品条目（编码不可改）。"""
    sku = catalog_service.update_sku(
        db, actor, sku_id, req.name, req.model, req.category, req.origin
    )
    return SkuResponse.model_validate(sku)


@router.post("/skus/{sku_id}/archive", response_model=SkuResponse)
def archive_sku(
    sku_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SkuResponse:
    """归档商品（软删除，历史单据仍可追溯）。"""
    sku = catalog_service.archive_sku(db, actor, sku_id)
    return SkuResponse.model_validate(sku)


@router.get("/skus", response_model=Page[SkuResponse])
def list_skus(
    keyword: str = Query(default="", description="按名称或编码模糊搜索"),
    sku_type: str = Query(default="", description="instrument / reagent"),
    include_archived: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[SkuResponse]:
    """商品列表（按角色自动限定数据范围）。"""
    raw = catalog_service.list_skus(
        db, actor, keyword, sku_type, include_archived, page, size
    )
    return build_page(raw, SkuResponse)


# ───────────────────────── 资质 ─────────────────────────


@router.post("/qualifications", response_model=QualificationResponse)
def create_qualification(
    req: QualificationCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> QualificationResponse:
    """厂商提交资质文件，进入待审核。"""
    qual = catalog_service.create_qualification(
        db,
        actor,
        req.sku_id,
        req.qualification_type,
        req.file_name,
        req.file_path,
        req.valid_from,
        req.valid_to,
    )
    return _qual_response(qual)


@router.post("/qualifications/{qualification_id}/review", response_model=QualificationResponse)
def review_qualification(
    qualification_id: int,
    req: ReviewRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> QualificationResponse:
    """SPD 管理员审核资质（人工结论为准）。"""
    qual = catalog_service.review_qualification(
        db, actor, qualification_id, req.approve, req.reason
    )
    return _qual_response(qual)


@router.get("/qualifications", response_model=Page[QualificationResponse])
def list_qualifications(
    sku_id: int | None = Query(default=None),
    audit_status: str = Query(default="", description="pending / approved / rejected"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[QualificationResponse]:
    """资质列表。"""
    raw = catalog_service.list_qualifications(db, actor, sku_id, audit_status, page, size)
    return Page[QualificationResponse](
        items=[_qual_response(q) for q in raw.items],
        total=raw.total,
        page=raw.page,
        size=raw.size,
    )


# ───────────────────────── 商家凭证 ─────────────────────────


@router.post("/credentials", response_model=CredentialResponse)
def create_credential(
    req: CredentialCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> CredentialResponse:
    """商家提交凭证。"""
    cred = catalog_service.create_credential(
        db,
        actor,
        req.credential_type,
        req.credential_no,
        req.issuer,
        req.file_path,
        req.valid_from,
        req.valid_to,
        req.remark,
    )
    return _cred_response(cred)


@router.patch("/credentials/{credential_id}", response_model=CredentialResponse)
def update_credential(
    credential_id: int,
    req: CredentialUpdateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> CredentialResponse:
    """商家修改凭证（改过会退回待审核）。"""
    cred = catalog_service.update_credential(
        db,
        actor,
        credential_id,
        req.credential_no,
        req.issuer,
        req.file_path,
        req.valid_from,
        req.valid_to,
        req.remark,
    )
    return _cred_response(cred)


@router.post("/credentials/{credential_id}/review", response_model=CredentialResponse)
def review_credential(
    credential_id: int,
    req: ReviewRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> CredentialResponse:
    """SPD 管理员审核商家凭证。"""
    cred = catalog_service.review_credential(
        db, actor, credential_id, req.approve, req.reason
    )
    return _cred_response(cred)


@router.get("/credentials", response_model=Page[CredentialResponse])
def list_credentials(
    audit_status: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[CredentialResponse]:
    """凭证列表。"""
    raw = catalog_service.list_credentials(db, actor, audit_status, page, size)
    return Page[CredentialResponse](
        items=[_cred_response(c) for c in raw.items],
        total=raw.total,
        page=raw.page,
        size=raw.size,
    )


# ───────────────────────── 仓库 ─────────────────────────


@router.post("/warehouses", response_model=WarehouseResponse)
def create_warehouse(
    req: WarehouseCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> WarehouseResponse:
    """SPD 管理员建仓库。"""
    warehouse = catalog_service.create_warehouse(db, actor, req.name)
    return WarehouseResponse.model_validate(warehouse)


@router.get("/warehouses", response_model=Page[WarehouseResponse])
def list_warehouses(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[WarehouseResponse]:
    """仓库列表（只看本组织的）。"""
    raw = catalog_service.list_warehouses(db, actor, page, size)
    return build_page(raw, WarehouseResponse)


# ───────────────────────── 发票口径 ─────────────────────────


@router.post("/invoice-profiles", response_model=InvoiceProfileResponse)
def create_invoice_profile(
    req: InvoiceProfileCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> InvoiceProfileResponse:
    """SPD 管理员新建发票口径（税率 + 发票类型）。"""
    profile = invoice_service.create_invoice_profile(
        db, actor, req.name, req.invoice_type, req.tax_rate, req.is_default
    )
    return InvoiceProfileResponse.model_validate(profile)


@router.patch("/invoice-profiles/{profile_id}", response_model=InvoiceProfileResponse)
def update_invoice_profile(
    profile_id: int,
    req: InvoiceProfileUpdateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> InvoiceProfileResponse:
    """SPD 管理员修改发票口径。"""
    profile = invoice_service.update_invoice_profile(
        db,
        actor,
        profile_id,
        req.name,
        req.invoice_type,
        req.tax_rate,
        req.is_default,
        req.is_active,
    )
    return InvoiceProfileResponse.model_validate(profile)


@router.post("/invoice-profiles/{profile_id}/deactivate", response_model=InvoiceProfileResponse)
def deactivate_invoice_profile(
    profile_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> InvoiceProfileResponse:
    """停用一条发票口径（软删除，历史单据仍可追溯）。"""
    profile = invoice_service.deactivate_invoice_profile(db, actor, profile_id)
    return InvoiceProfileResponse.model_validate(profile)


@router.get("/invoice-profiles", response_model=Page[InvoiceProfileResponse])
def list_invoice_profiles(
    include_inactive: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[InvoiceProfileResponse]:
    """发票口径列表。所有角色可读（要显示税率），只有管理员可写。"""
    raw = invoice_service.list_invoice_profiles(db, actor, include_inactive, page, size)
    return build_page(raw, InvoiceProfileResponse)


# ───────────────────────── 供应关联 ─────────────────────────


def _supply_response(rel, cost: Decimal | None = None) -> SupplyRelationResponse:
    """转响应，并补上"收购价"（扣完扣率的实际进价）。"""
    resp = SupplyRelationResponse.model_validate(rel)
    resp.cost_price = cost if cost is not None else supply_price(rel.base_price, rel.discount_rate)
    return resp


def _sales_response(rel, cost: Decimal | None) -> SalesRelationResponse:
    resp = SalesRelationResponse.model_validate(rel)
    resp.cost_price = cost
    return resp


def _supply_costs(db: Session, relations: list) -> dict[int, Decimal]:
    """批量查供应关联的收购价。

    ★ 为什么要批量？列表有 100 条时，逐条去查就是 100 次数据库往返（N+1 问题）。
    一次查完放进字典，前端显示"收购价 × 倍数 = 售价"就不用等。
    """
    ids = {r.supply_relation_id for r in relations}
    if not ids:
        return {}
    rows = db.scalars(select(SupplyRelation).where(SupplyRelation.id.in_(ids))).all()
    return {row.id: supply_price(row.base_price, row.discount_rate) for row in rows}


@router.post("/supply-relations", response_model=SupplyRelationResponse)
def create_supply_relation(
    req: SupplyRelationCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SupplyRelationResponse:
    """厂商建立供应关联。税率和发票类型自动套用管理员配置的默认口径。"""
    relation = relation_service.create_supply_relation(
        db,
        actor,
        req.sku_id,
        req.merchant_org_id,
        req.base_price,
        req.discount_rate,
        req.lead_time_days,
    )
    return _supply_response(relation)


@router.patch("/supply-relations/{relation_id}", response_model=SupplyRelationResponse)
def update_supply_relation(
    relation_id: int,
    req: SupplyRelationUpdateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SupplyRelationResponse:
    """修改供应关联（基准价只有厂商能改，发票口径只有管理员能改）。"""
    relation = relation_service.update_supply_relation(
        db,
        actor,
        relation_id,
        req.base_price,
        req.discount_rate,
        req.lead_time_days,
        req.invoice_profile_id,
    )
    return _supply_response(relation)


@router.post("/supply-relations/{relation_id}/deactivate", response_model=SupplyRelationResponse)
def deactivate_supply_relation(
    relation_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SupplyRelationResponse:
    """停用供应关联：不能再用于新下单，历史订单不受影响。"""
    relation = relation_service.set_supply_relation_active(db, actor, relation_id, False)
    return _supply_response(relation)


@router.post("/supply-relations/{relation_id}/activate", response_model=SupplyRelationResponse)
def activate_supply_relation(
    relation_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SupplyRelationResponse:
    """恢复一条已停用的供应关联。"""
    relation = relation_service.set_supply_relation_active(db, actor, relation_id, True)
    return _supply_response(relation)


@router.get("/supply-relations", response_model=Page[SupplyRelationResponse])
def list_supply_relations(
    sku_id: int | None = Query(default=None),
    merchant_org_id: int | None = Query(default=None),
    include_inactive: bool = Query(default=False, description="是否包含已停用的"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[SupplyRelationResponse]:
    """供应关联列表（默认只返回启用中的）。"""
    raw = relation_service.list_supply_relations(
        db, actor, sku_id, merchant_org_id, include_inactive, page, size
    )
    return Page[SupplyRelationResponse](
        items=[_supply_response(r) for r in raw.items],
        total=raw.total,
        page=raw.page,
        size=raw.size,
    )


# ───────────────────────── 销售关联 ─────────────────────────


@router.post("/sales-relations", response_model=SalesRelationResponse)
def create_sales_relation(
    req: SalesRelationCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SalesRelationResponse:
    """SPD 管理员建立销售关联：填加价倍数，售价由系统算。"""
    relation = relation_service.create_sales_relation(
        db,
        actor,
        req.hospital_org_id,
        req.sku_id,
        req.supply_relation_id,
        req.markup_rate,
        req.discount_rate,
        req.invoice_profile_id,
    )
    return _sales_response(relation, _supply_costs(db, [relation]).get(relation.supply_relation_id))


@router.patch("/sales-relations/{relation_id}", response_model=SalesRelationResponse)
def update_sales_relation(
    relation_id: int,
    req: SalesRelationUpdateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SalesRelationResponse:
    """调整加价倍数（售价自动重算；交易主体不可修改）。"""
    relation = relation_service.update_sales_relation(
        db, actor, relation_id, req.markup_rate, req.discount_rate, req.invoice_profile_id
    )
    return _sales_response(relation, _supply_costs(db, [relation]).get(relation.supply_relation_id))


@router.post("/sales-relations/{relation_id}/deactivate", response_model=SalesRelationResponse)
def deactivate_sales_relation(
    relation_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SalesRelationResponse:
    """停用销售关联：医院不能再用它下单。"""
    relation = relation_service.set_sales_relation_active(db, actor, relation_id, False)
    return _sales_response(relation, _supply_costs(db, [relation]).get(relation.supply_relation_id))


@router.post("/sales-relations/{relation_id}/activate", response_model=SalesRelationResponse)
def activate_sales_relation(
    relation_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> SalesRelationResponse:
    """恢复一条已停用的销售关联。"""
    relation = relation_service.set_sales_relation_active(db, actor, relation_id, True)
    return _sales_response(relation, _supply_costs(db, [relation]).get(relation.supply_relation_id))


@router.get("/sales-relations", response_model=Page[SalesRelationResponse])
def list_sales_relations(
    hospital_org_id: int | None = Query(default=None),
    sku_id: int | None = Query(default=None),
    include_inactive: bool = Query(default=False, description="是否包含已停用的"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[SalesRelationResponse]:
    """销售关联列表（默认只返回启用中的）。"""
    raw = relation_service.list_sales_relations(
        db, actor, hospital_org_id, sku_id, include_inactive, page, size
    )
    costs = _supply_costs(db, list(raw.items))
    return Page[SalesRelationResponse](
        items=[_sales_response(r, costs.get(r.supply_relation_id)) for r in raw.items],
        total=raw.total,
        page=raw.page,
        size=raw.size,
    )
