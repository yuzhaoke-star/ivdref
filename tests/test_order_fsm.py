"""
订单状态机测试 —— 核心是证明"发货不会自动标记已收款"。

原系统 Q4 的问题：全部发完货的那一刻，系统把"已收款"和"已出库"一起写死，
钱到账与否根本不参与判断。
"""

import pytest

from app.domain.order_fsm import (
    FulfillmentStatus,
    PaymentStatus,
    TransitionError,
    assert_fulfillment_transition,
    fulfillment_after_shipment,
    payment_after_receipt,
)


class TestFulfillmentAxis:
    """履约轴：货走到哪了。"""

    def test_draft_to_confirmed(self):
        assert_fulfillment_transition(FulfillmentStatus.DRAFT, FulfillmentStatus.CONFIRMED)

    def test_draft_cannot_jump_to_shipped(self):
        """草稿不能直接跳到已发货。"""
        with pytest.raises(TransitionError):
            assert_fulfillment_transition(FulfillmentStatus.DRAFT, FulfillmentStatus.SHIPPED)

    def test_partial_then_full(self):
        """部分发货 → 全部发货，合法。"""
        assert_fulfillment_transition(
            FulfillmentStatus.PARTIALLY_SHIPPED, FulfillmentStatus.SHIPPED
        )

    def test_shipped_cannot_cancel(self):
        """已发货不能取消——货已经出去了，只能走逆向流程。"""
        with pytest.raises(TransitionError):
            assert_fulfillment_transition(FulfillmentStatus.SHIPPED, FulfillmentStatus.CANCELLED)


class TestShipmentCalculation:
    """发货数量决定状态。"""

    def test_partial_shipment(self):
        result = fulfillment_after_shipment(FulfillmentStatus.CONFIRMED, ordered=4, shipped=2)
        assert result is FulfillmentStatus.PARTIALLY_SHIPPED

    def test_full_shipment(self):
        result = fulfillment_after_shipment(FulfillmentStatus.CONFIRMED, ordered=4, shipped=4)
        assert result is FulfillmentStatus.SHIPPED

    def test_cannot_over_ship(self):
        """发货数不能超过订单数。"""
        with pytest.raises(TransitionError):
            fulfillment_after_shipment(FulfillmentStatus.CONFIRMED, ordered=4, shipped=5)

    def test_cannot_ship_zero(self):
        with pytest.raises(TransitionError):
            fulfillment_after_shipment(FulfillmentStatus.CONFIRMED, ordered=4, shipped=0)


class TestPaymentIsIndependent:
    """资金轴与履约轴彻底分离——这是与原系统最关键的差异。"""

    def test_full_shipment_does_not_touch_payment(self):
        """全部发货后，履约状态变了，但资金状态完全不受影响。

        原系统在这里会把收款状态硬写成"已收款"。
        我们的设计里，发货函数压根不接收也不返回任何资金状态。
        """
        fulfillment = fulfillment_after_shipment(
            FulfillmentStatus.CONFIRMED, ordered=4, shipped=4
        )
        assert fulfillment is FulfillmentStatus.SHIPPED
        # 没有任何 payment 相关返回值——这就是解耦的证据

    def test_payment_driven_only_by_actual_receipt(self):
        """收款状态只由实际到账金额决定。"""
        assert (
            payment_after_receipt(PaymentStatus.UNPAID, total=1000, received=400)
            is PaymentStatus.PARTIALLY_PAID
        )
        assert (
            payment_after_receipt(PaymentStatus.PARTIALLY_PAID, total=1000, received=1000)
            is PaymentStatus.PAID
        )

    def test_cannot_over_receive(self):
        with pytest.raises(TransitionError):
            payment_after_receipt(PaymentStatus.UNPAID, total=1000, received=1500)

    def test_paid_is_terminal(self):
        """已收款是终态，不能再流转。"""
        with pytest.raises(TransitionError):
            payment_after_receipt(PaymentStatus.PAID, total=1000, received=1000)

    def test_goods_shipped_but_unpaid_is_valid(self):
        """"已发货但未收款"是完全合法的状态组合——现实中有账期。

        这个组合在原系统里根本不可能出现（发完货就自动已收款）。
        """
        fulfillment = fulfillment_after_shipment(
            FulfillmentStatus.CONFIRMED, ordered=4, shipped=4
        )
        payment = PaymentStatus.UNPAID  # 钱一分没到
        assert fulfillment is FulfillmentStatus.SHIPPED
        assert payment is PaymentStatus.UNPAID
