"""
订单与需求单接口的请求/响应模型。
"""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

# ───────────────────────── 供应订单 ─────────────────────────


class SupplyLineInput(BaseModel):
    sku_id: int
    supply_relation_id: int
    quantity: Decimal = Field(gt=0, description="数量，必须大于 0")


class SupplyOrderCreateRequest(BaseModel):
    merchant_org_id: int
    lines: list[SupplyLineInput] = Field(min_length=1, description="至少一行")
    remark: str = ""


class SupplyOrderLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_id: int
    supply_relation_id: int
    quantity: Decimal
    received_quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal


class SupplyOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_no: str
    spd_org_id: int
    merchant_org_id: int
    fulfillment_status: str
    payment_status: str
    total_amount: Decimal
    paid_amount: Decimal
    remark: str


class SupplyOrderDetailResponse(BaseModel):
    order: SupplyOrderResponse
    lines: list[SupplyOrderLineResponse]


# ───────────────────────── 销售订单 ─────────────────────────


class SalesLineInput(BaseModel):
    sku_id: int
    sales_relation_id: int
    quantity: Decimal = Field(gt=0, description="数量，必须大于 0")


class SalesOrderCreateRequest(BaseModel):
    spd_org_id: int = Field(description="交易主体：这张单由哪个 SPD 供货")
    lines: list[SalesLineInput] = Field(min_length=1, description="至少一行")
    remark: str = ""
    hospital_org_id: int | None = Field(
        default=None, description="仅 SPD 操作员代下单时需要填"
    )


class ShortageItem(BaseModel):
    """缺货信息。这不是错误，而是告诉调用方"差多少"。"""

    sku_id: int
    required: str
    available: str
    shortfall: str


class SalesOrderLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_id: int
    sales_relation_id: int
    quantity: Decimal
    shipped_quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    is_cancelled: bool


class SalesOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_no: str
    hospital_org_id: int
    spd_org_id: int
    fulfillment_status: str
    payment_status: str
    total_amount: Decimal
    paid_amount: Decimal
    remark: str


class SalesOrderCreateResponse(BaseModel):
    """下单响应：订单 + 缺货清单。

    ★ 注意这个类必须定义在 SalesOrderResponse **之后**。
    Python 是从上往下执行代码的，如果引用了一个还没定义的类，
    运行时直接 NameError。这是写代码时很容易踩的顺序问题。
    """

    order: SalesOrderResponse
    shortages: list[ShortageItem]


class SalesOrderDetailResponse(BaseModel):
    order: SalesOrderResponse
    lines: list[SalesOrderLineResponse]


class CancelOrderRequest(BaseModel):
    reason: str = Field(min_length=5, description="取消原因，不少于 5 个字")


# ───────────────────────── 缺货需求单 ─────────────────────────


class RequisitionCreateRequest(BaseModel):
    sku_id: int
    quantity: Decimal = Field(gt=0)
    spd_org_id: int
    reason: str = ""


class RequisitionConvertRequest(BaseModel):
    supply_relation_id: int = Field(description="用哪条供应关联去采购")


class RequisitionCloseRequest(BaseModel):
    reason: str = Field(min_length=1)


class RequisitionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    req_no: str
    hospital_org_id: int
    spd_org_id: int
    sku_id: int
    quantity: Decimal
    reason: str
    status: str
    converted_supply_order_id: int | None
