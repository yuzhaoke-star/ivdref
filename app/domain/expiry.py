"""
资质有效期判定 —— 纯规则，不碰数据库。

为什么单独放一个文件？
------------------------
"临期"是一个业务口径：常见定义是"距离到期 ≤ 30 天"。
这种规则的特点是**没有副作用、不依赖数据库、但很容易被写错**。
把它放在领域层（domain），好处是：
    1. 可以脱离整个项目单独写测试（tests/ 里直接调它）
    2. 全项目只有一处定义，不会出现"这里 30 天、那里 15 天"

这就是分层架构里"领域层"的意义：把最容易出错的业务规则单独隔离出来。
"""

from datetime import date

# 临期阈值：距离到期不超过 30 天算"临期"。
# 全项目统一用这个口径，不在别处另写一个天数。
EXPIRING_SOON_DAYS = 30


def expiry_state(valid_to: date | None, today: date | None = None) -> str:
    """判断一份资质/凭证的有效期状态。

    参数 today 做成可选，是为了让测试能"固定今天"——
    否则测试结果会随运行日期变化，今天过、明天挂。
    这是一个写可测试代码的小技巧。

    返回值：
        "permanent"      长期有效（没有填到期日）
        "expired"        已过期
        "expiring_soon"  临期（30 天内到期）
        "valid"          正常有效
    """
    if valid_to is None:
        return "permanent"

    today = today or date.today()
    if valid_to < today:
        return "expired"
    if (valid_to - today).days <= EXPIRING_SOON_DAYS:
        return "expiring_soon"
    return "valid"
