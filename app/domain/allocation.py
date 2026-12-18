"""
供货分配策略 —— 交易主体锁定，不可自动变更。

为什么需要这个模块？
--------------------
被分析的原系统（Q2）自动选择"可用库存最多"的 SPD 供货，库存相同选账号 ID 小的，
**并不优先选建立销售定价关系的那一方**。

风险在于：系统选的供货方可能和合同上的交易主体不一致——这在财务和合规上都是硬伤。

本模块的做法：
    1. 交易主体（下单时确定）一经锁定，后续发货只能从该主体的仓库扣减；
    2. 不做"谁库存多就选谁"的自动改派；
    3. 同一主体内部允许多仓拆分，但跨主体一律拒绝。
"""

from dataclasses import dataclass
from decimal import Decimal


class AllocationError(ValueError):
    """分配失败。"""


@dataclass(frozen=True)
class WarehouseStock:
    """某个仓库当前可用库存。"""

    warehouse_id: int
    owner_org_id: int  # 仓库所属组织
    available: Decimal


@dataclass(frozen=True)
class Allocation:
    """一条分配结果：从哪个仓库出多少。"""

    warehouse_id: int
    quantity: Decimal


def allocate(
    stocks: list[WarehouseStock],
    required: Decimal,
    locked_org_id: int,
) -> list[Allocation]:
    """从锁定主体的仓库里分配库存。

    参数 locked_org_id 是下单时就确定的交易主体。
    只在该主体的仓库内分配；跨主体的仓库直接排除，不参与排序。
    """
    if required <= 0:
        raise AllocationError("需求数量必须大于 0")

    # 只保留锁定主体的仓库——这是与原系统最本质的差异
    candidates = [s for s in stocks if s.owner_org_id == locked_org_id]
    if not candidates:
        raise AllocationError(f"交易主体 {locked_org_id} 没有可用仓库")

    total_available = sum((s.available for s in candidates), Decimal("0"))
    if total_available < required:
        raise AllocationError(
            f"交易主体 {locked_org_id} 库存不足：需要 {required}，可用 {total_available}"
        )

    # 同一主体内按可用量降序拆分，仓库 id 升序保证结果稳定可复现
    ordered = sorted(candidates, key=lambda s: (-s.available, s.warehouse_id))

    result: list[Allocation] = []
    remaining = required
    for stock in ordered:
        if remaining <= 0:
            break
        take = min(stock.available, remaining)
        if take > 0:
            result.append(Allocation(warehouse_id=stock.warehouse_id, quantity=take))
            remaining -= take

    if remaining > 0:
        # 理论上不会走到这里，因为前面已校验总量；保留作为防御
        raise AllocationError("分配结果与需求不一致")

    return result
