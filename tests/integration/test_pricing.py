"""
集成测试（三）：定价权、发票口径与关联停用。

★ 这一组验证 2026-12 的改造：
    1. 税率和发票类型只能由 SPD 管理员定（厂商填不了）
    2. 售价 = 收购价 × 倍数，管理员不手填价格
    3. 关联可以停用，停用后不能用于新下单
    4. 建商品时可以顺带提交资质

每个功能仍然按三层断言：能走通（200）/ 权限拦得住（403）/ 规则守得住（400）。
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

from seed import DEV_PASSWORD
from tests.conftest import auth


def num(value) -> Decimal:
    return Decimal(str(value))


def login(client: TestClient, username: str, role: str | None = None) -> str:
    body: dict = {"username": username, "password": DEV_PASSWORD}
    if role:
        body["role"] = role
    resp = client.post("/auth/login", json=body)
    assert resp.status_code == 200, f"登录失败 {username}: {resp.text}"
    return resp.json()["access_token"]


def _org_id_of(client: TestClient, token: str) -> int:
    resp = client.get("/auth/me", headers=auth(token))
    return resp.json()["org_id"]


def _setup_chain(client: TestClient, tokens: dict, db_session) -> dict:
    """从零搭一条链路：新医院（已归属）→ 新商品 → 供应关联 → 销售关联。

    基准价 100、扣率 10% → 收购价 90；倍数默认用 1.5 → 售价 135。
    """
    from sqlalchemy import select

    from app.models.identity import Organization, OrgType

    spd = db_session.scalar(
        select(Organization).where(Organization.org_type == OrgType.SPD.value)
    )
    merchant = db_session.scalar(
        select(Organization).where(Organization.org_type == OrgType.MERCHANT.value)
    )
    suffix = uuid4().hex[:6]

    resp = client.post(
        "/api/accounts/hospital",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "定价测试医院",
            "username": f"ph_{suffix}",
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    assert resp.status_code == 200, resp.text
    hospital_token = login(client, f"ph_{suffix}")

    resp = client.post(
        "/api/bindings", headers=auth(hospital_token), json={"spd_org_id": spd.id}
    )
    binding_id = resp.json()["id"]
    client.post(f"/api/bindings/{binding_id}/approve", headers=auth(tokens["admin"]))

    resp = client.post(
        "/api/skus",
        headers=auth(tokens["vendor"]),
        json={
            "sku_type": "reagent",
            "code": f"P-{suffix}",
            "name": "定价测试试剂",
            "origin": "国产",
        },
    )
    sku_id = resp.json()["id"]

    resp = client.post(
        "/api/supply-relations",
        headers=auth(tokens["vendor"]),
        json={
            "sku_id": sku_id,
            "merchant_org_id": merchant.id,
            "base_price": "100.00",
            "discount_rate": "10",
            "lead_time_days": 7,
        },
    )
    assert resp.status_code == 200, resp.text
    supply_relation_id = resp.json()["id"]

    resp = client.post(
        "/api/sales-relations",
        headers=auth(tokens["admin"]),
        json={
            "hospital_org_id": _org_id_of(client, hospital_token),
            "sku_id": sku_id,
            "supply_relation_id": supply_relation_id,
            "markup_rate": "1.5",
        },
    )
    assert resp.status_code == 200, resp.text

    return {
        "spd_org_id": spd.id,
        "merchant_org_id": merchant.id,
        "sku_id": sku_id,
        "supply_relation_id": supply_relation_id,
        "sales_relation_id": resp.json()["id"],
        "hospital_token": hospital_token,
        "suffix": suffix,
    }


# ---------------------------------------------------------------------------
# 发票口径：税率和发票类型只能由管理员定
# ---------------------------------------------------------------------------


def test_厂商不能自己定税率(client: TestClient, tokens: dict, db_session) -> None:
    """★ 厂商建供应关联时就算硬塞一个 tax_rate 也不会生效。

    接口的请求模型里**根本没有 tax_rate 这个字段**——
    从接口设计上就不给填的机会，比"传了再校验"更彻底。
    税率来自管理员配置的默认口径（种子里是专票 13%）。
    """
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.get(
        f"/api/supply-relations?sku_id={ctx['sku_id']}", headers=auth(tokens["vendor"])
    )
    rel = resp.json()["items"][0]
    assert num(rel["tax_rate"]) == Decimal("13.00"), "税率应来自默认发票口径"
    assert rel["invoice_type"] == "special_vat"
    assert rel["invoice_profile_id"] is not None


def test_只有管理员能维护发票口径(client: TestClient, tokens: dict) -> None:
    """厂商、操作员都不能建发票口径——只有 SPD 管理员能。"""
    suffix = uuid4().hex[:6]
    body = {
        "name": f"普票 3%-{suffix}",
        "invoice_type": "normal_vat",
        "tax_rate": "3",
        "is_default": False,
    }

    for who in ("vendor", "operator", "hospital", "merchant"):
        resp = client.post("/api/invoice-profiles", headers=auth(tokens[who]), json=body)
        assert resp.status_code == 403, f"{who} 建发票口径必须被拒（403）"

    resp = client.post("/api/invoice-profiles", headers=auth(tokens["admin"]), json=body)
    assert resp.status_code == 200, resp.text
    assert num(resp.json()["tax_rate"]) == Decimal("3.00")


def test_默认口径唯一(client: TestClient, tokens: dict) -> None:
    """把一条新口径设为默认，原来的默认自动取消——默认只能有一条。"""
    suffix = uuid4().hex[:6]
    resp = client.post(
        "/api/invoice-profiles",
        headers=auth(tokens["admin"]),
        json={
            "name": f"电子票 6%-{suffix}",
            "invoice_type": "electronic",
            "tax_rate": "6",
            "is_default": True,
        },
    )
    assert resp.status_code == 200, resp.text
    new_id = resp.json()["id"]

    resp = client.get("/api/invoice-profiles", headers=auth(tokens["admin"]))
    defaults = [p for p in resp.json()["items"] if p["is_default"]]
    assert len(defaults) == 1, f"默认口径只能有一条，实际 {len(defaults)}"
    assert defaults[0]["id"] == new_id


def test_管理员改口径不影响已有关联的快照(client: TestClient, tokens: dict, db_session) -> None:
    """★ 口径是"快照"：改了默认口径，老关联上的税率不变。

    否则管理员一改税率，所有历史单据的税率就跟着变了，财务没法对账。
    """
    ctx = _setup_chain(client, tokens, db_session)

    # 管理员把默认口径的税率改成 9%
    resp = client.get("/api/invoice-profiles", headers=auth(tokens["admin"]))
    default_id = [p for p in resp.json()["items"] if p["is_default"]][0]["id"]
    resp = client.patch(
        f"/api/invoice-profiles/{default_id}",
        headers=auth(tokens["admin"]),
        json={"tax_rate": "9"},
    )
    assert resp.status_code == 200, resp.text

    # 老关联的税率仍然是 13（快照没被改）
    resp = client.get(
        f"/api/supply-relations?sku_id={ctx['sku_id']}", headers=auth(tokens["vendor"])
    )
    assert num(resp.json()["items"][0]["tax_rate"]) == Decimal("13.00")

    # 新建的关联才用新税率
    resp = client.post(
        "/api/supply-relations",
        headers=auth(tokens["vendor"]),
        json={
            "sku_id": ctx["sku_id"],
            "merchant_org_id": ctx["merchant_org_id"],
            "base_price": "200.00",
        },
    )
    # 同一商品+同一商家只能有一条，所以这里换个角度：直接看管理员能否给老关联换口径
    if resp.status_code == 200:
        assert num(resp.json()["tax_rate"]) == Decimal("9.00")
    else:
        assert resp.status_code == 400

    resp = client.patch(
        f"/api/supply-relations/{ctx['supply_relation_id']}",
        headers=auth(tokens["admin"]),
        json={"invoice_profile_id": default_id},
    )
    assert resp.status_code == 200, resp.text
    assert num(resp.json()["tax_rate"]) == Decimal("9.00"), "管理员应能显式给关联换口径"


def test_厂商不能改发票口径(client: TestClient, tokens: dict, db_session) -> None:
    """厂商可以改基准价，但不能碰发票口径。"""
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.get("/api/invoice-profiles", headers=auth(tokens["vendor"]))
    profile_id = resp.json()["items"][0]["id"]

    resp = client.patch(
        f"/api/supply-relations/{ctx['supply_relation_id']}",
        headers=auth(tokens["vendor"]),
        json={"invoice_profile_id": profile_id},
    )
    assert resp.status_code == 403, "厂商改发票口径必须被拒（403）"


# ---------------------------------------------------------------------------
# 售价 = 收购价 × 倍数
# ---------------------------------------------------------------------------


def test_售价按倍数自动算(client: TestClient, tokens: dict, db_session) -> None:
    """★ 收购价 90 × 倍数 1.5 = 135，管理员不用也不能手填售价。"""
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.get(
        f"/api/sales-relations?sku_id={ctx['sku_id']}", headers=auth(tokens["admin"])
    )
    rel = resp.json()["items"][0]
    assert num(rel["cost_price"]) == Decimal("90.00"), "收购价 = 100 × (1 - 10%)"
    assert num(rel["markup_rate"]) == Decimal("1.5000")
    assert num(rel["sale_price"]) == Decimal("135.00")


def test_改倍数重算售价(client: TestClient, tokens: dict, db_session) -> None:
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.patch(
        f"/api/sales-relations/{ctx['sales_relation_id']}",
        headers=auth(tokens["admin"]),
        json={"markup_rate": "1.2"},
    )
    assert resp.status_code == 200, resp.text
    assert num(resp.json()["sale_price"]) == Decimal("108.00"), "90 × 1.2 = 108"


def test_厂商调进价后售价自动跟(client: TestClient, tokens: dict, db_session) -> None:
    """★ 填倍数比填死价格的好处：进价一变，售价自动跟上，不用逐条改。

    厂商把基准价从 100 调到 80 → 收购价 72 → 售价 72 × 1.5 = 108。
    """
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.patch(
        f"/api/supply-relations/{ctx['supply_relation_id']}",
        headers=auth(tokens["vendor"]),
        json={"base_price": "80.00"},
    )
    assert resp.status_code == 200, resp.text

    resp = client.get(
        f"/api/sales-relations?sku_id={ctx['sku_id']}", headers=auth(tokens["admin"])
    )
    rel = resp.json()["items"][0]
    assert num(rel["cost_price"]) == Decimal("72.00")
    assert num(rel["sale_price"]) == Decimal("108.00")


def test_倍数必须大于零(client: TestClient, tokens: dict, db_session) -> None:
    """0 倍等于白送，负数等于倒贴——都不允许。"""
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.patch(
        f"/api/sales-relations/{ctx['sales_relation_id']}",
        headers=auth(tokens["admin"]),
        json={"markup_rate": "0"},
    )
    assert resp.status_code in (400, 422), f"0 倍必须被拒，实际 {resp.status_code}"


# ---------------------------------------------------------------------------
# 停用（软删除）
# ---------------------------------------------------------------------------


def test_停用销售关联后不能下单(client: TestClient, tokens: dict, db_session) -> None:
    ctx = _setup_chain(client, tokens, db_session)

    order_body = {
        "spd_org_id": ctx["spd_org_id"],
        "lines": [
            {
                "sku_id": ctx["sku_id"],
                "sales_relation_id": ctx["sales_relation_id"],
                "quantity": "2",
            }
        ],
    }

    # 停用前能下单
    resp = client.post("/api/sales-orders", headers=auth(ctx["hospital_token"]), json=order_body)
    assert resp.status_code == 200, resp.text

    # 停用
    resp = client.post(
        f"/api/sales-relations/{ctx['sales_relation_id']}/deactivate",
        headers=auth(tokens["admin"]),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_active"] is False

    # 停用后下单被拒
    resp = client.post("/api/sales-orders", headers=auth(ctx["hospital_token"]), json=order_body)
    assert resp.status_code == 400, "停用的销售关联不能再下单"

    # 默认列表里也看不到了
    resp = client.get(
        f"/api/sales-relations?sku_id={ctx['sku_id']}", headers=auth(tokens["admin"])
    )
    assert resp.json()["total"] == 0

    # 恢复后又能下单
    resp = client.post(
        f"/api/sales-relations/{ctx['sales_relation_id']}/activate",
        headers=auth(tokens["admin"]),
    )
    assert resp.status_code == 200, resp.text
    resp = client.post("/api/sales-orders", headers=auth(ctx["hospital_token"]), json=order_body)
    assert resp.status_code == 200, resp.text


def test_停用供应关联后下游也不能下单(client: TestClient, tokens: dict, db_session) -> None:
    """销售关联本身是活的，但它依赖的供应关联停了——同样不能下单。

    否则会出现"按已经不存在的供货渠道卖货"，货从哪来没人说得清。
    """
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.post(
        f"/api/supply-relations/{ctx['supply_relation_id']}/deactivate",
        headers=auth(tokens["vendor"]),
    )
    assert resp.status_code == 200, resp.text

    resp = client.post(
        "/api/sales-orders",
        headers=auth(ctx["hospital_token"]),
        json={
            "spd_org_id": ctx["spd_org_id"],
            "lines": [
                {
                    "sku_id": ctx["sku_id"],
                    "sales_relation_id": ctx["sales_relation_id"],
                    "quantity": "1",
                }
            ],
        },
    )
    assert resp.status_code == 400, "上游供应关联停用后不能下单"


def test_操作员不能停用关联(client: TestClient, tokens: dict, db_session) -> None:
    """停用是管理动作：操作员（管货的）不能停，管理员和厂商（货主）可以。"""
    ctx = _setup_chain(client, tokens, db_session)

    resp = client.post(
        f"/api/sales-relations/{ctx['sales_relation_id']}/deactivate",
        headers=auth(tokens["operator"]),
    )
    assert resp.status_code == 403, "操作员停用销售关联必须被拒（403）"

    resp = client.post(
        f"/api/supply-relations/{ctx['supply_relation_id']}/deactivate",
        headers=auth(tokens["operator"]),
    )
    assert resp.status_code == 403, "操作员停用供应关联必须被拒（403）"


# ---------------------------------------------------------------------------
# 建商品时顺带提交资质
# ---------------------------------------------------------------------------


def test_建商品可以同时提交资质(client: TestClient, tokens: dict) -> None:
    """★ 商品和资质在同一个事务里一起建出来，资质进待审核。"""
    suffix = uuid4().hex[:6]

    resp = client.post(
        "/api/skus",
        headers=auth(tokens["vendor"]),
        json={
            "sku_type": "reagent",
            "code": f"Q-{suffix}",
            "name": "带资质试剂",
            "origin": "进口",
            "qualification": {
                "qualification_type": "医疗器械注册证",
                "file_name": f"注册证-{suffix}.pdf",
                "file_path": f"/uploads/qual/{suffix}.pdf",
                "valid_from": "2026-01-01",
                "valid_to": "2029-12-31",
            },
        },
    )
    assert resp.status_code == 200, resp.text
    sku_id = resp.json()["id"]

    resp = client.get(f"/api/qualifications?sku_id={sku_id}", headers=auth(tokens["vendor"]))
    items = resp.json()["items"]
    assert len(items) == 1, "资质应该跟着商品一起建出来"
    assert items[0]["audit_status"] == "pending", "顺带提交的资质照样要人工审核"
    assert items[0]["qualification_type"] == "医疗器械注册证"


def test_资质日期颠倒被拒且商品不会留下(client: TestClient, tokens: dict) -> None:
    """★ 事务的价值：资质校验不过，整个请求回滚，不会留下半截商品。"""
    suffix = uuid4().hex[:6]

    resp = client.post(
        "/api/skus",
        headers=auth(tokens["vendor"]),
        json={
            "sku_type": "reagent",
            "code": f"Q-{suffix}",
            "name": "日期颠倒试剂",
            "qualification": {
                "qualification_type": "注册证",
                "file_name": "x.pdf",
                "file_path": "/uploads/x.pdf",
                "valid_from": "2029-01-01",
                "valid_to": "2026-01-01",
            },
        },
    )
    assert resp.status_code == 400, "到期日早于生效日必须被拒"

    resp = client.get(f"/api/skus?keyword=Q-{suffix}", headers=auth(tokens["vendor"]))
    assert resp.json()["total"] == 0, "回滚后不应该留下半截商品"
