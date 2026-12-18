"""
目录模型：SKU、资质文件、商家凭证。

对应原系统的 yiqi/shiji（仪器/试剂）、pinggu（资质）、merchant_credentials（凭证）。
"""

from datetime import date
from decimal import Decimal
from enum import Enum

from sqlalchemy import Boolean, Date, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class SkuType(str, Enum):
    INSTRUMENT = "instrument"  # 仪器
    REAGENT = "reagent"  # 试剂


class Sku(Base, TimestampMixin):
    """仪器/试剂条目。

    原系统把它拆成 yiqi（仪器）和 shiji（试剂）两张结构几乎一样的表。
    这里合并成一张 + sku_type 区分——少一套重复代码。
    """

    __tablename__ = "skus"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku_type: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    model: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(40), default="")  # 科研/医疗/质控
    origin: Mapped[str] = mapped_column(String(20), default="")  # 进口/国产
    vendor_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class AuditStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Qualification(Base, TimestampMixin):
    """资质文件：厂商给条目挂的注册证等。

    有期限，会过期——所以有 valid_from / valid_to 字段。
    原系统里"临期"是 ≤30 天，这里保留同样的判定口径。
    """

    __tablename__ = "qualifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), index=True, nullable=False)
    vendor_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )

    qualification_type: Mapped[str] = mapped_column(String(60), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)

    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)  # 空 = 长期有效

    audit_status: Mapped[str] = mapped_column(
        String(20), default=AuditStatus.PENDING.value, nullable=False
    )
    audited_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reject_reason: Mapped[str] = mapped_column(Text, default="")

    # AI 分析结论：注意 AI 分析结果只作辅助参考，不替代人工审核
    ai_analysis: Mapped[str] = mapped_column(Text, default="")
    # 专家分析：原系统里这个功能是空壳（有列无实现），这里补齐
    expert_analysis: Mapped[str] = mapped_column(Text, default="")
    expert_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class MerchantCredential(Base, TimestampMixin):
    """商家凭证：营业执照、经营许可证等。

    原系统里商家**只能新增、不能改不能删**（删除是隐藏接口），
    这里做成正常的增删改查，带审计。
    """

    __tablename__ = "merchant_credentials"

    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    credential_type: Mapped[str] = mapped_column(String(60), nullable=False)
    credential_no: Mapped[str] = mapped_column(String(120), default="")
    issuer: Mapped[str] = mapped_column(String(200), default="")
    file_path: Mapped[str] = mapped_column(String(500), default="")

    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)

    audit_status: Mapped[str] = mapped_column(
        String(20), default=AuditStatus.PENDING.value, nullable=False
    )
    remark: Mapped[str] = mapped_column(Text, default="")


class InvoiceType(str, Enum):
    """发票类型。"""

    SPECIAL_VAT = "special_vat"  # 增值税专用发票
    NORMAL_VAT = "normal_vat"  # 增值税普通发票
    ELECTRONIC = "electronic"  # 电子发票
    NONE = "none"  # 不开票


class InvoiceProfile(Base, TimestampMixin):
    """发票口径 = 发票类型 + 税率，**由 SPD 管理员统一维护**。

    ★ 为什么要单独一张表？
    ----------------------
    改之前，税率是厂商在"供应关联"里自己填的，销售侧又是管理员另填一遍。
    同一个SPD 的同一批货，采购和销售可能填出两个税率，财务对账时就是一笔糊涂账。

    改之后：税率和发票类型只在**这里**定义一次，关联建立时自动套用，
    厂商和商家只能看、不能填。价格可以谈，税务口径不能各说各话。
    """

    __tablename__ = "invoice_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    spd_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)  # 例如"专票 13%"
    invoice_type: Mapped[str] = mapped_column(
        String(30), default=InvoiceType.SPECIAL_VAT.value, nullable=False
    )
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SupplyRelation(Base, TimestampMixin):
    """供应关联：SKU × 商家，约定基准价、扣率、货期。

    这是"能不能下采购单"的前提条件。

    ★ 注意这里**没有**"税率由厂商填"这回事了：
    tax_rate / invoice_type 是发票口径的**快照**，由管理员统一配置，
    厂商建关联时系统自动套用默认口径，厂商改不了。
    快照而不是外键直读，是为了让"已经下过的单"永远对得上当时的税率——
    管理员后来改了口径，历史单据不该跟着变。
    """

    __tablename__ = "supply_relations"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), index=True, nullable=False)
    merchant_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    vendor_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )

    base_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    lead_time_days: Mapped[int] = mapped_column(default=0)

    invoice_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("invoice_profiles.id"), nullable=True
    )
    invoice_type: Mapped[str] = mapped_column(String(30), default="")

    # 停用（软删除）：停用后不能再用于新下单，但历史订单仍然对得上账
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SalesRelation(Base, TimestampMixin):
    """销售关联：SKU × 医院，基于供应关联定价。

    注意 spd_org_id 字段——这是**交易主体**。
    原系统 Q2 的问题就是发货时可能自动换成别的 SPD，
    导致实际供货方和合同上的交易主体不一致。
    这里把交易主体显式锁定在关系上，不可自动变更。

    ★ 定价方式变了：管理员不再手填售价，而是填**加价倍数**。
        售价 = 收购价 × 倍数
        收购价 = 供应关联的基准价扣掉扣率（也就是 SPD 实际进货价）
    管理员填 1.2 就是"按收购价加价 20%"。这样价格是可解释、可复核的：
    任何人看到这条关联，都能自己算一遍售价对不对。
    """

    __tablename__ = "sales_relations"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey("skus.id"), index=True, nullable=False)
    hospital_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    spd_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    supply_relation_id: Mapped[int] = mapped_column(
        ForeignKey("supply_relations.id"), nullable=False
    )

    # 倍数：管理员唯一能填的定价参数
    markup_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), default=Decimal("1.0000"), nullable=False
    )
    # 售价是算出来的快照，不是管理员手填的
    sale_price: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    discount_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))

    invoice_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("invoice_profiles.id"), nullable=True
    )
    invoice_type: Mapped[str] = mapped_column(String(30), default="")

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
