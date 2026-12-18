"""
金额计算 —— 全部使用 Decimal，绝不使用 float。

为什么需要这个模块？
--------------------
金额用 float 会出 0.1 + 0.2 = 0.30000000000000004 这类问题。
在订单金额上这会直接导致对不上账。所以金融相关计算一律用 Decimal。

把金额计算集中在这里，是为了让"钱怎么算出来的"只有一个答案。
"""

from decimal import ROUND_HALF_UP, Decimal

# 金额统一保留两位小数
CENT = Decimal("0.01")
# 扣率用百分比，保留两位小数
RATE = Decimal("0.01")


def money(value: str | int | Decimal) -> Decimal:
    """转成金额。注意：传入字符串最安全，直接传 float 会被拒绝。"""
    if isinstance(value, float):
        raise TypeError("金额不允许使用 float，请传入 str / int / Decimal")
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def rate(value: str | int | Decimal) -> Decimal:
    """转成扣率（0~100 的百分比）。"""
    if isinstance(value, float):
        raise TypeError("扣率不允许使用 float，请传入 str / int / Decimal")
    result = Decimal(str(value)).quantize(RATE, rounding=ROUND_HALF_UP)
    if not (Decimal("0") <= result <= Decimal("100")):
        raise ValueError(f"扣率必须在 0~100 之间，收到 {result}")
    return result


def supply_price(base_price: Decimal, discount_rate: Decimal) -> Decimal:
    """供应进价 = 基准价 × (1 - 扣率/100)。"""
    return money(base_price * (Decimal("100") - discount_rate) / Decimal("100"))


def sales_price(sale_price: Decimal, discount_rate: Decimal) -> Decimal:
    """销售价 = 标价 × (1 - 扣率/100)。

    和 supply_price 是同一个公式，但语义不同：
    供应侧算的是"我们进货多少钱"，销售侧算的是"医院买要多少钱"。
    放在一起是为了让"价格怎么算"只有一个答案，不会出现两处各算各的。
    """
    return money(sale_price * (Decimal("100") - discount_rate) / Decimal("100"))


def line_total(unit_price: Decimal, quantity: Decimal) -> Decimal:
    """行合计 = 单价 × 数量。"""
    return money(unit_price * quantity)


# 倍数保留四位小数：1.2 表示加价 20%，1.0250 表示加价 2.5%
MARKUP = Decimal("0.0001")


def markup(value: str | int | Decimal) -> Decimal:
    """转成加价倍数。

    倍数必须大于 0：1 是平价，1.2 是加价 20%，0.9 是折价 10%。
    允许小于 1（折价卖），但不允许 0 或负数——那等于白送或倒贴。
    """
    if isinstance(value, float):
        raise TypeError("倍数不允许使用 float，请传入 str / int / Decimal")
    result = Decimal(str(value)).quantize(MARKUP, rounding=ROUND_HALF_UP)
    if result <= Decimal("0"):
        raise ValueError(f"加价倍数必须大于 0，收到 {result}")
    return result


def marked_up_price(cost: Decimal, markup_rate: Decimal) -> Decimal:
    """售价 = 收购价 × 倍数。

    ★ 为什么让管理员填倍数而不是直接填售价？
    因为倍数是"规则"，售价只是"结果"。
    填倍数的好处：厂商调了进价，售价自动跟着走，管理员不用逐条去改；
    而且任何人拿到这条关联都能自己验算一遍，定价没有黑箱。
    """
    return money(cost * markup_rate)
