"""
名录与流水相关的响应模型。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class OrgResponse(BaseModel):
    """组织名录条目：给前端把 id 翻译成名称用。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    org_type: str
    name: str
    region_code: str


class SkuDirectoryResponse(BaseModel):
    """商品名录条目：只给前端显示名称用。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    sku_type: str
    vendor_org_id: int
    is_archived: bool


class LedgerEntryResponse(BaseModel):
    """一条库存流水。

    ★ signed_quantity 是接口层现算的：流水表里存的是**正数**，
    方向由 movement_type 表达（ship 就是减库存）。
    方向判定复用 stock_engine.DIRECTION——不在前端再实现一遍，
    否则前端和后端迟早会各算各的。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    sku_id: int
    warehouse_id: int
    movement_type: str
    quantity: str
    signed_quantity: str
    ref_type: str
    ref_id: int
    operator_id: int
    reason: str
    created_at: datetime
