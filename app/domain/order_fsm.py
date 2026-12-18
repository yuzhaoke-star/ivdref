"""
订单状态机 —— 物流轴与资金轴彻底分离。

为什么需要这个模块？
--------------------
被分析的原系统把"全部发货"硬编码成"已收款"：货发完的那一刻，
数据库里就把收款状态写成已收。至于钱到没到账，根本不参与判断。

这在现实里是错的：医院采购常有账期，发货和回款是两件事。

本模块的做法：每张订单有**两条互不干扰的状态轴**。
    - 履约轴（物流）：草稿 → 已确认 → 部分发货 → 已发货
    - 资金轴（钱）  ：未收款 → 部分收款 → 已收款

两条轴各自独立流转，任何一条都不会自动推动另一条。
"""

from enum import Enum


class FulfillmentStatus(str, Enum):
    """履约轴：货走到哪一步了。"""

    DRAFT = "draft"  # 草稿，未提交
    CONFIRMED = "confirmed"  # 已确认，占用库存
    PARTIALLY_SHIPPED = "partially_shipped"  # 部分发货
    SHIPPED = "shipped"  # 全部发货完成
    CANCELLED = "cancelled"  # 已取消（仅未发货时可取消）


class PaymentStatus(str, Enum):
    """资金轴：钱走到哪一步了。与履约轴完全独立。"""

    UNPAID = "unpaid"
    PARTIALLY_PAID = "partially_paid"
    PAID = "paid"


class TransitionError(ValueError):
    """非法的状态流转。"""


# 履约轴允许的流转。用白名单表，非法流转直接拒绝。
FULFILLMENT_TRANSITIONS: dict[FulfillmentStatus, set[FulfillmentStatus]] = {
    FulfillmentStatus.DRAFT: {FulfillmentStatus.CONFIRMED, FulfillmentStatus.CANCELLED},
    FulfillmentStatus.CONFIRMED: {
        FulfillmentStatus.PARTIALLY_SHIPPED,
        FulfillmentStatus.SHIPPED,
        FulfillmentStatus.CANCELLED,
    },
    FulfillmentStatus.PARTIALLY_SHIPPED: {
        FulfillmentStatus.PARTIALLY_SHIPPED,  # 再发一批，仍是部分发货
        FulfillmentStatus.SHIPPED,
    },
    # 已发货后不能再取消——货已经出去了，只能走逆向流程（退货/冲销）
    FulfillmentStatus.SHIPPED: set(),
    FulfillmentStatus.CANCELLED: set(),
}

PAYMENT_TRANSITIONS: dict[PaymentStatus, set[PaymentStatus]] = {
    PaymentStatus.UNPAID: {PaymentStatus.PARTIALLY_PAID, PaymentStatus.PAID},
    PaymentStatus.PARTIALLY_PAID: {PaymentStatus.PARTIALLY_PAID, PaymentStatus.PAID},
    PaymentStatus.PAID: set(),
}


def assert_fulfillment_transition(
    current: FulfillmentStatus, target: FulfillmentStatus
) -> None:
    """校验履约状态流转，非法则抛异常。"""
    if target not in FULFILLMENT_TRANSITIONS[current]:
        raise TransitionError(f"非法履约流转: {current.value} -> {target.value}")


def assert_payment_transition(current: PaymentStatus, target: PaymentStatus) -> None:
    """校验资金状态流转，非法则抛异常。"""
    if target not in PAYMENT_TRANSITIONS[current]:
        raise TransitionError(f"非法资金流转: {current.value} -> {target.value}")


def fulfillment_after_shipment(
    current: FulfillmentStatus, ordered: int, shipped: int
) -> FulfillmentStatus:
    """发货后履约状态怎么变。

    这是唯一决定"发完货之后状态是什么"的地方。
    注意：这个函数**完全不碰资金状态**——这正是与原系统的核心差异。
    """
    if shipped <= 0:
        raise TransitionError("发货数量必须大于 0")
    if shipped > ordered:
        raise TransitionError(f"发货数量 {shipped} 超过订单数量 {ordered}")

    target = (
        FulfillmentStatus.SHIPPED
        if shipped == ordered
        else FulfillmentStatus.PARTIALLY_SHIPPED
    )
    assert_fulfillment_transition(current, target)
    return target


def payment_after_receipt(
    current: PaymentStatus, total: int, received: int
) -> PaymentStatus:
    """收到钱后资金状态怎么变。

    收款只认实际到账金额，绝不由发货状态推导。
    """
    if received <= 0:
        raise TransitionError("收款金额必须大于 0")
    if received > total:
        raise TransitionError(f"收款金额 {received} 超过应收总额 {total}")

    target = PaymentStatus.PAID if received == total else PaymentStatus.PARTIALLY_PAID
    assert_payment_transition(current, target)
    return target
