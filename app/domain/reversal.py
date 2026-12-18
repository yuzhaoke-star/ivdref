"""
逆向流程规则 —— 退货、冲销、盘点是一等公民。

为什么需要这个模块？
--------------------
被分析的原系统（Q8）没有逆向流程：已发生的入库/出库无法通过删除订单正确冲销。
举例：实购 10 台、错登入库 10 台、实际只收 8 台——删掉供应订单后系统库存仍是 10，
实际 8 台，差 2 台永远挂着。

本模块的做法：逆向操作**必须**生成反向流水，并强制记录原单据、操作人、原因。
库存永不被"删除"改变，只能被反向流水抵消。
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from app.domain.stock_engine import MovementType


class ReversalType(str, Enum):
    PURCHASE_RETURN = "purchase_return"  # 采购退货：减库存
    WRONG_RECEIVE = "wrong_receive"  # 错误入库冲销：减库存
    SALES_RETURN = "sales_return"  # 销售退货（验收后）：增库存
    WRONG_SHIP = "wrong_ship"  # 错误发货冲销（实物退回）：增库存
    STOCKTAKE_GAIN = "stocktake_gain"  # 盘点盘盈：增库存
    STOCKTAKE_LOSS = "stocktake_loss"  # 盘点盘亏：减库存


# 逆向类型 → 应该生成哪种流水。这是唯一的方向定义处。
REVERSAL_TO_MOVEMENT: dict[ReversalType, MovementType] = {
    ReversalType.PURCHASE_RETURN: MovementType.REVERSE_RECEIVE,
    ReversalType.WRONG_RECEIVE: MovementType.REVERSE_RECEIVE,
    ReversalType.SALES_RETURN: MovementType.REVERSE_SHIP,
    ReversalType.WRONG_SHIP: MovementType.REVERSE_SHIP,
    ReversalType.STOCKTAKE_GAIN: MovementType.ADJUST_GAIN,
    ReversalType.STOCKTAKE_LOSS: MovementType.ADJUST_LOSS,
}


class ReversalError(ValueError):
    """逆向操作不合法。"""


@dataclass(frozen=True)
class ReversalRequest:
    """一笔逆向请求。

    original_ref_type / original_ref_id 指向被冲销的原始单据——这是硬性要求，
    没有原单据的逆向操作一律拒绝，防止出现"凭空改库存"。
    """

    reversal_type: ReversalType
    sku_id: int
    quantity: Decimal
    original_ref_type: str
    original_ref_id: int
    operator_id: int
    reason: str
    approved_by: int | None = None


def validate_reversal(req: ReversalRequest, require_approval: bool = True) -> MovementType:
    """校验逆向请求并返回应该生成的流水类型。

    校验不通过就抛异常，绝不"尽量放行"。

    ★ require_approval 是什么？
    "账务调整必须有审批人"这条规则只在**审批那一步**才该生效。
    创建单据时还没有审批人，所以创建流程要传 require_approval=False，
    否则冲销/盘点类单据永远创建不出来（这是个真实踩过的坑）。
    """
    if req.quantity <= 0:
        raise ReversalError("逆向数量必须大于 0")

    if not req.original_ref_type or req.original_ref_id <= 0:
        raise ReversalError("逆向操作必须关联原始单据")

    # 原因不能是空的或敷衍的——审计时这是唯一能追溯的线索
    if len(req.reason.strip()) < 5:
        raise ReversalError("逆向操作必须填写不少于 5 个字的原因")

    # 冲销类操作影响已发生的账务，必须有审批人
    needs_approval = req.reversal_type in {
        ReversalType.WRONG_RECEIVE,
        ReversalType.WRONG_SHIP,
        ReversalType.STOCKTAKE_GAIN,
        ReversalType.STOCKTAKE_LOSS,
    }
    if require_approval and needs_approval and req.approved_by is None:
        raise ReversalError(f"{req.reversal_type.value} 属于账务调整，必须有审批人")

    return REVERSAL_TO_MOVEMENT[req.reversal_type]
