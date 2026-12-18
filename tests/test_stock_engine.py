"""
库存口径引擎测试 —— 核心是复现并证明修好了 Q3 缺陷。

Q3 的真实场景（来自原系统数据库实测）：
    累计入库 6 / 销售订单 4 / 已发货 2 / 累计出库 2
    正确结果：存量 4，待发占用 2，可用 2
    原系统错误结果：待出库算成 4，可用显示 0

这个测试就是用来证明"我们的设计不会犯这个错"的。
"""

from decimal import Decimal

import pytest

from app.domain.stock_engine import (
    LedgerEntry,
    MovementType,
    Reservation,
    can_fulfill,
    on_hand_from_ledger,
    reserved_from_orders,
    snapshot,
)


def entry(movement_type: MovementType, qty: str, ref_id: int = 1) -> LedgerEntry:
    """测试辅助：造一条流水。"""
    return LedgerEntry(
        sku_id=1001,
        movement_type=movement_type,
        quantity=Decimal(qty),
        ref_type="test",
        ref_id=ref_id,
        operator_id=1,
    )


class TestQ3Regression:
    """Q3 缺陷回归测试：部分发货后的可用库存。"""

    @pytest.fixture
    def q3_ledger(self) -> list[LedgerEntry]:
        # 入库 6 台，发货 2 台
        return [
            entry(MovementType.RECEIVE, "6"),
            entry(MovementType.SHIP, "2"),
        ]

    @pytest.fixture
    def q3_reservations(self) -> list[Reservation]:
        # 订单 4 台，已发 2 台
        return [Reservation(sku_id=1001, quantity=Decimal("4"), shipped_quantity=Decimal("2"))]

    def test_on_hand_is_four(self, q3_ledger):
        """实物库存 = 入库 6 - 出库 2 = 4。"""
        assert on_hand_from_ledger(q3_ledger, 1001) == Decimal("4")

    def test_reserved_subtracts_shipped(self, q3_reservations):
        """待出库 = 订单 4 - 已发 2 = 2。这就是原系统漏掉的减法。"""
        assert reserved_from_orders(q3_reservations, 1001) == Decimal("2")

    def test_available_is_two_not_zero(self, q3_ledger, q3_reservations):
        """可用库存应为 2，而不是原系统的 0。"""
        result = snapshot(q3_ledger, q3_reservations, 1001)
        assert result.available == Decimal("2"), "部分发货后可用库存应为 2，而不是 0"

    def test_can_still_sell_two(self, q3_ledger, q3_reservations):
        """实际还能卖 2 件——原系统会误判为缺货。"""
        assert can_fulfill(q3_ledger, q3_reservations, 1001, Decimal("2")) is True

    def test_cannot_sell_three(self, q3_ledger, q3_reservations):
        """卖 3 件则确实不够。"""
        assert can_fulfill(q3_ledger, q3_reservations, 1001, Decimal("3")) is False


class TestCancelledOrders:
    """已取消的订单不应占用库存。"""

    def test_cancelled_reservation_released(self):
        reservations = [
            Reservation(
                sku_id=1001,
                quantity=Decimal("4"),
                shipped_quantity=Decimal("0"),
                cancelled=True,
            )
        ]
        assert reserved_from_orders(reservations, 1001) == Decimal("0")

    def test_fully_shipped_releases_reservation(self):
        """全部发完的订单不再占用库存。"""
        reservations = [
            Reservation(
                sku_id=1001, quantity=Decimal("4"), shipped_quantity=Decimal("4")
            )
        ]
        assert reserved_from_orders(reservations, 1001) == Decimal("0")


class TestLedgerIsAppendOnly:
    """库存只能由流水推导，逆向靠反向流水抵消。"""

    def test_reverse_receive_cancels_receive(self):
        """错误入库 10，冲销 10，库存归零。"""
        ledger = [
            entry(MovementType.RECEIVE, "10"),
            entry(MovementType.REVERSE_RECEIVE, "10"),
        ]
        assert on_hand_from_ledger(ledger, 1001) == Decimal("0")

    def test_stocktake_adjustment(self):
        """盘亏 2 台。"""
        ledger = [
            entry(MovementType.RECEIVE, "10"),
            entry(MovementType.ADJUST_LOSS, "2"),
        ]
        assert on_hand_from_ledger(ledger, 1001) == Decimal("8")

    def test_ledger_entry_is_immutable(self):
        """流水不可修改——frozen dataclass 会直接抛异常。"""
        e = entry(MovementType.RECEIVE, "1")
        with pytest.raises(Exception):
            e.quantity = Decimal("999")  # type: ignore[misc]


class TestSkuIsolation:
    """不同 SKU 的库存互不影响。"""

    def test_other_sku_ignored(self):
        ledger = [
            LedgerEntry(
                sku_id=1001,
                movement_type=MovementType.RECEIVE,
                quantity=Decimal("6"),
                ref_type="t",
                ref_id=1,
                operator_id=1,
            ),
            LedgerEntry(
                sku_id=2002,
                movement_type=MovementType.RECEIVE,
                quantity=Decimal("100"),
                ref_type="t",
                ref_id=2,
                operator_id=1,
            ),
        ]
        assert on_hand_from_ledger(ledger, 1001) == Decimal("6")
        assert on_hand_from_ledger(ledger, 2002) == Decimal("100")
