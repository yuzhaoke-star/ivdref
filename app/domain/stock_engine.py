"""
库存口径引擎 —— 全项目唯一允许计算库存数量的地方。

为什么需要这个模块？
--------------------
被分析的原系统有一个已证实的缺陷（Q3）：部分发货后，库存汇总页把"待出库"
按订单原始数量计算，没有扣掉已发货数量。结果是：实际还能卖 2 件，页面显示 0。

根因不是某一行 SQL 写错，而是**同一个指标在 4 处 SQL 里各算各的**。
只要口径分散在多处，就迟早会出现不一致。

本模块的做法：
    1. 库存数量不由任何模块自己写 SQL 计算，只能调用这里的函数；
    2. 库存数据只存在于"追加式流水"（ledger）中，数量永远由流水推导；
    3. 所有公式集中在本文件，改一处即全局生效。

这个文件是纯函数模块：不碰数据库、不依赖 FastAPI，可以脱离整个项目单独测试。
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class MovementType(str, Enum):
    """库存流水类型。

    库存数量永远由流水累加得出，所以"改库存"= "加一条流水"。
    流水一旦写入就不允许修改或删除——要纠错只能追加反向流水。
    """

    RECEIVE = "receive"  # 供应订单入库：库存增加
    SHIP = "ship"  # 销售订单发货：库存减少
    REVERSE_RECEIVE = "reverse_receive"  # 冲销错误入库：库存减少
    REVERSE_SHIP = "reverse_ship"  # 冲销错误发货（退货入库）：库存增加
    ADJUST_GAIN = "adjust_gain"  # 盘点盘盈：库存增加
    ADJUST_LOSS = "adjust_loss"  # 盘点盘亏：库存减少


# 每种流水类型对库存的影响方向：+1 表示增加，-1 表示减少
# 用查表而不是写 if-else，是为了让"新增流水类型"时不可能漏掉方向判断
DIRECTION: dict[MovementType, int] = {
    MovementType.RECEIVE: 1,
    MovementType.SHIP: -1,
    MovementType.REVERSE_RECEIVE: -1,
    MovementType.REVERSE_SHIP: 1,
    MovementType.ADJUST_GAIN: 1,
    MovementType.ADJUST_LOSS: -1,
}


@dataclass(frozen=True)
class LedgerEntry:
    """一条库存流水（不可变）。

    frozen=True 意味着创建后字段不能改，从语言层面防止"偷偷改流水"。
    """

    sku_id: int
    movement_type: MovementType
    quantity: Decimal
    ref_type: str  # 关联单据类型，如 "supply_order" / "sales_order" / "reversal"
    ref_id: int  # 关联单据主键
    operator_id: int  # 谁操作的（审计用）
    reason: str = ""  # 逆向操作必须写原因


@dataclass(frozen=True)
class Reservation:
    """一条销售订单行对库存的占用。

    注意这里同时有 quantity（订单数量）和 shipped_quantity（已发货数量）。
    原系统的 bug 就是只用了 quantity，漏减 shipped_quantity。
    """

    sku_id: int
    quantity: Decimal  # 订单原始数量
    shipped_quantity: Decimal  # 已发货数量
    cancelled: bool = False  # 已取消的订单行不占库存


@dataclass(frozen=True)
class StockSnapshot:
    """某个 SKU 在某个仓库的库存快照。"""

    sku_id: int
    on_hand: Decimal  # 实物库存 = 累计入库 - 累计出库
    reserved: Decimal  # 待出库占用 = 有效订单数量 - 累计已发货
    available: Decimal  # 可用库存 = on_hand - reserved


def on_hand_from_ledger(entries: list[LedgerEntry], sku_id: int) -> Decimal:
    """实物库存：把该 SKU 的所有流水按方向累加。

    这是"库存数量只能由流水推导"这条约束的落地点。
    """
    total = Decimal("0")
    for entry in entries:
        if entry.sku_id != sku_id:
            continue
        total += DIRECTION[entry.movement_type] * entry.quantity
    return total


def reserved_from_orders(reservations: list[Reservation], sku_id: int) -> Decimal:
    """待出库占用：有效订单数量 - 已发货数量。

    这就是原系统漏掉的那个减法。公式只在这里出现一次。
    """
    total = Decimal("0")
    for r in reservations:
        if r.sku_id != sku_id or r.cancelled:
            continue
        outstanding = r.quantity - r.shipped_quantity
        # 防御：并发或数据异常时可能出现负数，这里兜底到 0
        if outstanding > 0:
            total += outstanding
    return total


def snapshot(
    entries: list[LedgerEntry],
    reservations: list[Reservation],
    sku_id: int,
) -> StockSnapshot:
    """库存快照的唯一入口。

    任何模块想知道"还能卖多少"，只能调这个函数。
    """
    on_hand = on_hand_from_ledger(entries, sku_id)
    reserved = reserved_from_orders(reservations, sku_id)
    return StockSnapshot(
        sku_id=sku_id,
        on_hand=on_hand,
        reserved=reserved,
        available=on_hand - reserved,
    )


def can_fulfill(
    entries: list[LedgerEntry],
    reservations: list[Reservation],
    sku_id: int,
    required: Decimal,
) -> bool:
    """能否满足一笔新订单。"""
    return snapshot(entries, reservations, sku_id).available >= required
