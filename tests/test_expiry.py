"""
资质有效期判定的单元测试。

★ 为什么要给这么小的函数写测试？
因为它是纯函数（不碰数据库、不依赖框架），测试成本极低——
几行代码就能把"临期=30天"这个口径钉死。
以后有人想把 30 改成 15，这个测试会立刻告诉他"你改的是业务口径"。

★ 注意每个用例都显式传 today：
不传的话结果会随运行日期变化，测试就成了"今天过、明天挂"的定时炸弹。
"""

from datetime import date

from app.domain.expiry import EXPIRING_SOON_DAYS, expiry_state


class TestExpiryState:
    def test_no_valid_to_is_permanent(self):
        assert expiry_state(None, today=date(2026, 12, 17)) == "permanent"

    def test_past_date_is_expired(self):
        assert expiry_state(date(2026, 12, 16), today=date(2026, 12, 17)) == "expired"

    def test_today_is_expiring_soon(self):
        # 到期日 = 今天，算临期（不是过期）
        assert expiry_state(date(2026, 12, 17), today=date(2026, 12, 17)) == "expiring_soon"

    def test_boundary_is_expiring_soon(self):
        # 正好 30 天：边界值算临期
        today = date(2026, 12, 17)
        boundary = date.fromordinal(today.toordinal() + EXPIRING_SOON_DAYS)
        assert expiry_state(boundary, today=today) == "expiring_soon"

    def test_one_day_beyond_boundary_is_valid(self):
        # 31 天：不算临期
        today = date(2026, 12, 17)
        beyond = date.fromordinal(today.toordinal() + EXPIRING_SOON_DAYS + 1)
        assert expiry_state(beyond, today=today) == "valid"

    def test_far_future_is_valid(self):
        assert expiry_state(date(2028, 1, 1), today=date(2026, 12, 17)) == "valid"
