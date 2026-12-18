"""
权限与逆向流程测试。
"""

from decimal import Decimal

import pytest

from app.domain.allocation import AllocationError, WarehouseStock, allocate
from app.domain.money import money, rate, supply_price
from app.domain.permission import (
    Action,
    Actor,
    PermissionDenied,
    Resource,
    Role,
    assert_can,
    assert_scope,
    can,
)
from app.domain.reversal import (
    ReversalError,
    ReversalRequest,
    ReversalType,
    validate_reversal,
)


class TestPermissionMatrix:
    """权限判定集中在矩阵里。"""

    def test_vendor_can_create_catalog(self):
        assert can(Role.VENDOR, Resource.CATALOG, Action.CREATE) is True

    def test_hospital_cannot_create_catalog(self):
        """医院对目录只读。"""
        assert can(Role.HOSPITAL, Resource.CATALOG, Action.CREATE) is False

    def test_spd_admin_cannot_place_supply_order(self):
        """SPD 管理员模式只能审核，不能下单——这是原系统的核心权限设计。"""
        assert can(Role.SPD_ADMIN, Resource.SUPPLY_ORDER, Action.PLACE_ORDER) is False

    def test_spd_operator_can_place_supply_order(self):
        assert can(Role.SPD_OPERATOR, Resource.SUPPLY_ORDER, Action.PLACE_ORDER) is True

    def test_hospital_cannot_ship(self):
        """医院不能发货——原系统实测也是这个结论。"""
        assert can(Role.HOSPITAL, Resource.SALES_ORDER, Action.SHIP) is False

    def test_merchant_only_sees_credential(self):
        """商家只有凭证模块权限。"""
        assert can(Role.MERCHANT, Resource.CREDENTIAL, Action.CREATE) is True
        assert can(Role.MERCHANT, Resource.CATALOG, Action.READ) is False

    def test_assert_can_raises(self):
        with pytest.raises(PermissionDenied):
            assert_can(Role.HOSPITAL, Resource.CATALOG, Action.DELETE)


class TestDataScope:
    """光有权限不够，还要数据在你的范围内。"""

    def test_vendor_sees_only_own(self):
        actor = Actor(user_id=1, role=Role.VENDOR, org_id=10)
        assert_scope(actor, Resource.CATALOG, owner_org_id=10)

    def test_vendor_cannot_see_others(self):
        actor = Actor(user_id=1, role=Role.VENDOR, org_id=10)
        with pytest.raises(PermissionDenied):
            assert_scope(actor, Resource.CATALOG, owner_org_id=99)

    def test_spd_admin_sees_all(self):
        actor = Actor(user_id=1, role=Role.SPD_ADMIN, org_id=5)
        assert_scope(actor, Resource.CATALOG, owner_org_id=99)


class TestAllocation:
    """交易主体锁定 —— 针对原系统 Q2 缺陷。"""

    def test_only_locked_org_warehouses_used(self):
        """即使别的组织库存更多，也不允许跨主体供货。"""
        stocks = [
            WarehouseStock(warehouse_id=1, owner_org_id=10, available=Decimal("3")),
            WarehouseStock(warehouse_id=2, owner_org_id=20, available=Decimal("100")),
        ]
        result = allocate(stocks, required=Decimal("3"), locked_org_id=10)
        assert len(result) == 1
        assert result[0].warehouse_id == 1

    def test_insufficient_within_locked_org_fails(self):
        """锁定主体库存不足时直接失败，不去别的主体借。"""
        stocks = [
            WarehouseStock(warehouse_id=1, owner_org_id=10, available=Decimal("3")),
            WarehouseStock(warehouse_id=2, owner_org_id=20, available=Decimal("100")),
        ]
        with pytest.raises(AllocationError):
            allocate(stocks, required=Decimal("5"), locked_org_id=10)

    def test_split_within_same_org(self):
        """同一主体内允许多仓拆分。"""
        stocks = [
            WarehouseStock(warehouse_id=1, owner_org_id=10, available=Decimal("3")),
            WarehouseStock(warehouse_id=2, owner_org_id=10, available=Decimal("4")),
        ]
        result = allocate(stocks, required=Decimal("5"), locked_org_id=10)
        assert sum((a.quantity for a in result), Decimal("0")) == Decimal("5")

    def test_no_warehouse_for_org(self):
        with pytest.raises(AllocationError):
            allocate([], required=Decimal("1"), locked_org_id=10)


class TestMoney:
    """金额计算必须精确。"""

    def test_float_rejected(self):
        """禁止传 float——这是精度问题的源头。"""
        with pytest.raises(TypeError):
            money(0.1)

    def test_rounding(self):
        assert money("10.005") == Decimal("10.01")

    def test_rate_range(self):
        with pytest.raises(ValueError):
            rate("150")

    def test_supply_price(self):
        """基准价 100，扣率 20% → 进价 80。"""
        assert supply_price(Decimal("100"), Decimal("20")) == Decimal("80.00")


class TestReversalRules:
    """逆向操作必须关联原单据、必须写原因、账务调整必须审批。"""

    def _req(self, **overrides) -> ReversalRequest:
        base = dict(
            reversal_type=ReversalType.SALES_RETURN,
            sku_id=1,
            quantity=Decimal("2"),
            original_ref_type="sales_order",
            original_ref_id=100,
            operator_id=1,
            reason="医院退回 2 台，已验收",
            approved_by=None,
        )
        base.update(overrides)
        return ReversalRequest(**base)

    def test_valid_sales_return(self):
        assert validate_reversal(self._req()).value == "reverse_ship"

    def test_must_link_original_document(self):
        """没有原单据的逆向操作一律拒绝——防止凭空改库存。"""
        with pytest.raises(ReversalError):
            validate_reversal(self._req(original_ref_id=0))

    def test_reason_required(self):
        with pytest.raises(ReversalError):
            validate_reversal(self._req(reason="错了"))

    def test_quantity_must_be_positive(self):
        with pytest.raises(ReversalError):
            validate_reversal(self._req(quantity=Decimal("0")))

    def test_wrong_receive_needs_approval(self):
        """冲销属于账务调整，必须有审批人。"""
        with pytest.raises(ReversalError):
            validate_reversal(
                self._req(reversal_type=ReversalType.WRONG_RECEIVE, approved_by=None)
            )

    def test_wrong_receive_with_approval_ok(self):
        result = validate_reversal(
            self._req(reversal_type=ReversalType.WRONG_RECEIVE, approved_by=9)
        )
        assert result.value == "reverse_receive"

    def test_creation_does_not_require_approval(self):
        """创建单据时还没有审批人，所以创建流程要关掉审批校验。

        这条测试钉住了一个真实踩过的坑：早期版本在创建时就要求审批人，
        导致冲销、盘点这四类单据**永远创建不出来**。
        """
        result = validate_reversal(
            self._req(reversal_type=ReversalType.WRONG_RECEIVE, approved_by=None),
            require_approval=False,
        )
        assert result.value == "reverse_receive"

    def test_creation_still_checks_other_rules(self):
        """关掉审批校验不等于放水——数量、原因、原单据照样要校验。"""
        with pytest.raises(ReversalError):
            validate_reversal(
                self._req(reversal_type=ReversalType.WRONG_RECEIVE, reason="错了"),
                require_approval=False,
            )
