"""
目录相关接口的请求/响应模型。

★ from_attributes=True 是什么？
--------------------------------
默认情况下 Pydantic 只能从"字典"里取值。打开这个开关后，
它可以直接从 SQLAlchemy 对象里读属性（obj.name、obj.id……），
不用先手动转成字典。这让"数据库对象 → 响应"变成一行代码。
"""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

# ───────────────────────── SKU ─────────────────────────


class QualificationInline(BaseModel):
    """建商品时顺带提交的资质。

    ★ 为什么允许"一步到位"？
    现实里厂商上新一个试剂，注册证是跟着货一起来的。
    如果系统强制"先建商品、再去另一个页面传资质"，中间那一步经常被忘，
    结果就是货已经在卖了、资质还没挂。
    所以这里允许建商品时把资质一起交，资质仍然进待审核，不跳过人工确认。
    """

    qualification_type: str = Field(min_length=1, max_length=60)
    file_name: str = Field(min_length=1, max_length=255)
    file_path: str = Field(min_length=1, max_length=500)
    valid_from: date | None = None
    valid_to: date | None = None


class SkuCreateRequest(BaseModel):
    sku_type: str = Field(pattern="^(instrument|reagent)$", description="instrument 仪器 / reagent 试剂")
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    model: str = ""
    category: str = ""
    origin: str = ""
    # 选填：建商品的同时提交资质
    qualification: QualificationInline | None = None


class SkuUpdateRequest(BaseModel):
    """注意没有 code 字段——编码不允许改（见 catalog_service.update_sku）。"""

    name: str | None = None
    model: str | None = None
    category: str | None = None
    origin: str | None = None


class SkuResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_type: str
    code: str
    name: str
    model: str
    category: str
    origin: str
    vendor_org_id: int
    is_archived: bool


# ───────────────────────── 资质 ─────────────────────────


class QualificationCreateRequest(BaseModel):
    sku_id: int
    qualification_type: str = Field(min_length=1, max_length=60)
    file_name: str = Field(min_length=1, max_length=255)
    file_path: str = Field(min_length=1, max_length=500)
    valid_from: date | None = None
    valid_to: date | None = None


class ReviewRequest(BaseModel):
    """审核请求。资质和凭证共用同一个结构。"""

    approve: bool
    reason: str = ""


class QualificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_id: int
    vendor_org_id: int
    qualification_type: str
    file_name: str
    valid_from: date | None
    valid_to: date | None
    audit_status: str
    reject_reason: str
    expiry_state: str = ""  # 由接口层填：valid / expiring_soon / expired / permanent


# ───────────────────────── 商家凭证 ─────────────────────────


class CredentialCreateRequest(BaseModel):
    credential_type: str = Field(min_length=1, max_length=60)
    credential_no: str = ""
    issuer: str = ""
    file_path: str = ""
    valid_from: date | None = None
    valid_to: date | None = None
    remark: str = ""


class CredentialUpdateRequest(BaseModel):
    credential_no: str | None = None
    issuer: str | None = None
    file_path: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    remark: str | None = None


class CredentialResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    merchant_org_id: int
    credential_type: str
    credential_no: str
    issuer: str
    valid_from: date | None
    valid_to: date | None
    audit_status: str
    remark: str
    expiry_state: str = ""


# ───────────────────────── 仓库 ─────────────────────────


class WarehouseCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class WarehouseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    owner_org_id: int


# ───────────────────────── 开户与归属 ─────────────────────────


class AccountCreateRequest(BaseModel):
    org_name: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=128)
    region_code: str = ""


class AccountResponse(BaseModel):
    org_id: int
    user_id: int
    username: str


class BindingApplyRequest(BaseModel):
    spd_org_id: int
    remark: str = ""


class BindingRejectRequest(BaseModel):
    reason: str = Field(min_length=1)


class BindingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    hospital_org_id: int
    spd_org_id: int
    status: str
    remark: str
    reject_reason: str


# ───────────────────────── 发票口径 ─────────────────────────


class InvoiceProfileCreateRequest(BaseModel):
    """只有 SPD 管理员能创建。"""

    name: str = Field(min_length=1, max_length=120, description="例如：专票 13%")
    invoice_type: str = Field(
        pattern="^(special_vat|normal_vat|electronic|none)$",
        description="special_vat 专票 / normal_vat 普票 / electronic 电子票 / none 不开票",
    )
    tax_rate: str = Field(default="0", description="税率百分比，例如 13")
    is_default: bool = False


class InvoiceProfileUpdateRequest(BaseModel):
    name: str | None = None
    invoice_type: str | None = Field(
        default=None, pattern="^(special_vat|normal_vat|electronic|none)$"
    )
    tax_rate: str | None = None
    is_default: bool | None = None
    is_active: bool | None = None


class InvoiceProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    spd_org_id: int
    name: str
    invoice_type: str
    tax_rate: Decimal
    is_default: bool
    is_active: bool


# ───────────────────────── 关联 ─────────────────────────


class SupplyRelationCreateRequest(BaseModel):
    """★ 注意这里**没有 tax_rate**——税率和发票类型由管理员统一配置，
    厂商建关联时系统自动套用默认口径，不接受厂商传值。"""

    sku_id: int
    merchant_org_id: int
    base_price: str = Field(description="基准价，用字符串传避免浮点误差")
    discount_rate: str = "0"
    lead_time_days: int = 0


class SupplyRelationUpdateRequest(BaseModel):
    """基准价只有厂商能改；发票口径只有管理员能改。"""

    base_price: str | None = None
    discount_rate: str | None = None
    lead_time_days: int | None = None
    invoice_profile_id: int | None = None


class SupplyRelationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_id: int
    merchant_org_id: int
    vendor_org_id: int
    base_price: Decimal
    discount_rate: Decimal
    tax_rate: Decimal
    lead_time_days: int
    invoice_profile_id: int | None = None
    invoice_type: str = ""
    is_active: bool = True
    # 由接口层算出来：扣掉扣率后 SPD 实际进货价
    cost_price: Decimal | None = None


class SalesRelationCreateRequest(BaseModel):
    """★ 定价参数只有 markup_rate（加价倍数），售价由系统算，不接受手填。"""

    hospital_org_id: int
    sku_id: int
    supply_relation_id: int
    markup_rate: str = Field(description="加价倍数，例如 1.2 表示收购价的 1.2 倍")
    discount_rate: str = "0"
    invoice_profile_id: int | None = None


class SalesRelationUpdateRequest(BaseModel):
    """★ 刻意没有 spd_org_id：交易主体不可修改（Q2 缺陷的接口级防线）。
    ★ 也没有 sale_price：售价只能通过改倍数来变。"""

    markup_rate: str | None = None
    discount_rate: str | None = None
    invoice_profile_id: int | None = None


class SalesRelationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_id: int
    hospital_org_id: int
    spd_org_id: int
    supply_relation_id: int
    markup_rate: Decimal
    sale_price: Decimal
    discount_rate: Decimal
    tax_rate: Decimal
    invoice_profile_id: int | None = None
    invoice_type: str = ""
    is_active: bool = True
    # 由接口层算出来：这条销售关联对应的收购价（供应关联扣完扣率的进价）
    cost_price: Decimal | None = None
