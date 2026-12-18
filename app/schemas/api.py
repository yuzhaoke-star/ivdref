"""
请求/响应数据结构（Pydantic 模型）。

Pydantic 是什么？
-----------------
一个数据校验库。你定义"请求体应该长什么样"，它自动：
    1. 校验类型（比如 quantity 必须是数字）
    2. 类型不对就自动返回 422 错误，附带哪个字段错了
    3. 把 JSON 转成 Python 对象

这样你不用在每个接口里手写 if not isinstance(...) 校验。
"""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    """登录请求。"""

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128)
    role: str = Field(default="", description="SPD 需要指定 operator 或 admin")


class LoginResponse(BaseModel):
    """登录响应。"""

    access_token: str
    token_type: str = "bearer"
    role: str
    org_id: int


class ReceiveRequest(BaseModel):
    """入库请求。"""

    order_id: int
    line_id: int
    quantity: Decimal = Field(gt=0, description="本次入库数量，必须大于 0")
    warehouse_id: int


class ShipRequest(BaseModel):
    """发货请求。"""

    order_id: int
    line_id: int
    quantity: Decimal = Field(gt=0, description="本次发货数量，必须大于 0")
    warehouse_id: int


class PaymentRequest(BaseModel):
    """收款登记请求。

    注意 amount 用 str 传——避免 JSON 浮点数精度问题。
    """

    sales_order_id: int
    amount: str = Field(description="金额，用字符串传以避免浮点误差")
    voucher_no: str = Field(min_length=1, description="银行流水号")
    remark: str = ""


class ReversalCreateRequest(BaseModel):
    """创建逆向单据请求。"""

    reversal_type: str
    sku_id: int
    warehouse_id: int
    quantity: Decimal = Field(gt=0)
    original_ref_type: str = Field(min_length=1)
    original_ref_id: int = Field(gt=0)
    reason: str = Field(min_length=5, description="原因不少于 5 个字")


class StockSnapshotResponse(BaseModel):
    """库存快照响应。"""

    sku_id: int
    on_hand: str
    reserved: str
    available: str


class OrderFinancialResponse(BaseModel):
    """订单财务视图：履约轴与资金轴并列。"""

    order_no: str
    fulfillment_status: str
    payment_status: str
    total_amount: str
    paid_amount: str
    outstanding: str


class ReversalResponse(BaseModel):
    """逆向单据。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    reversal_type: str
    sku_id: int
    warehouse_id: int
    quantity: Decimal
    original_ref_type: str
    original_ref_id: int
    reason: str
    status: str
    created_by: int
    approved_by: int | None


class PaymentResponse(BaseModel):
    """收付款记录。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    direction: str
    ref_type: str
    ref_id: int
    amount: Decimal
    voucher_no: str
    operator_id: int
    remark: str
    created_at: datetime
