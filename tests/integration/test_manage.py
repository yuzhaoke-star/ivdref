"""
集成测试（二）：业务写入口 —— 从零录入一整条业务。

★ 这一组验证什么？
------------------
上一组（test_flow.py）用的是 seed.py 预置好的订单，
验证"货和钱流转得对不对"。
这一组验证"**能不能从零把业务录进去**"：
开户 → 医院归属 → 建商品 → 传资质 → 审资质 → 建关联 → 下单 → 缺货需求 → 转采购。

这正是原系统缺的东西（Q1 医院归属靠人工改库、Q5 商家没开户入口、Q6 缺货信息断链）。

★ 三个层次的断言
----------------
每个功能都按三层来测，缺一层都算没测透：
    1. 正常流程能不能走通（该 200 的必须 200）
    2. 权限边界拦不拦得住（该 403 的必须 403）
    3. 业务规则守不守得住（该 400 的必须 400）

只测第 1 层的测试很危险：功能"能用"，但任何人都能随便改别人的数据。
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

from seed import DEV_PASSWORD
from tests.conftest import auth


def num(value) -> Decimal:
    return Decimal(str(value))


def login(client: TestClient, username: str, role: str | None = None) -> str:
    """登录拿令牌。用于测试里新建的账号。"""
    body: dict = {"username": username, "password": DEV_PASSWORD}
    if role:
        body["role"] = role
    resp = client.post("/auth/login", json=body)
    assert resp.status_code == 200, f"登录失败 {username}: {resp.text}"
    return resp.json()["access_token"]


# ---------------------------------------------------------------------------
# 开户（对应原系统 Q5：商家没有开户入口）
# ---------------------------------------------------------------------------


def test_管理员给商家和医院开户(client: TestClient, tokens: dict) -> None:
    """SPD 管理员可以给商家和医院开账号。

    ★ 原系统里商家账号是人工在数据库里插一行，没有界面也没有流程。
    这里做成了正式接口，且密码走 bcrypt 哈希（不是明文）。
    """
    suffix = uuid4().hex[:6]

    resp = client.post(
        "/api/accounts/merchant",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "测试商家",
            "username": f"m_{suffix}",
            "password": DEV_PASSWORD,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["org_id"] > 0

    resp = client.post(
        "/api/accounts/hospital",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "测试医院",
            "username": f"h_{suffix}",
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    assert resp.status_code == 200, resp.text

    # 新账号能登录，且角色正确
    token = login(client, f"h_{suffix}")
    resp = client.get("/auth/me", headers=auth(token))
    assert resp.status_code == 200
    assert resp.json()["role"] == "hospital"


def test_操作员不能开户(client: TestClient, tokens: dict) -> None:
    """开户是管理动作，操作员不该有这个权限。"""
    suffix = uuid4().hex[:6]
    resp = client.post(
        "/api/accounts/merchant",
        headers=auth(tokens["operator"]),
        json={
            "org_name": "越权商家",
            "username": f"x_{suffix}",
            "password": DEV_PASSWORD,
        },
    )
    assert resp.status_code == 403, "操作员开户必须被拒（403）"


def test_用户名重复被拒(client: TestClient, tokens: dict) -> None:
    """同一个用户名不能开两次——否则登录时到底进哪个账号？"""
    resp = client.post(
        "/api/accounts/merchant",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "重复商家",
            "username": "merchant_demo",  # seed.py 里已经存在
            "password": DEV_PASSWORD,
        },
    )
    assert resp.status_code in (400, 409), f"重复用户名必须被拒，实际 {resp.status_code}"


# ---------------------------------------------------------------------------
# 医院归属（对应原系统 Q1：归属靠人工改数据库）
# ---------------------------------------------------------------------------


def test_医院归属申请与审核流程(client: TestClient, tokens: dict, db_session) -> None:
    """医院提交申请 → 管理员审核通过 → 归属建立。

    ★ 原系统里"医院归哪个 SPD"是人工改数据库字段，没有申请也没有审核，
    谁改的、什么时候改的都查不到。这里做成了带状态机的正式流程。
    """
    from sqlalchemy import select

    from app.models.identity import Organization, OrgType

    spd = db_session.scalar(
        select(Organization).where(Organization.org_type == OrgType.SPD.value)
    )

    suffix = uuid4().hex[:6]
    client.post(
        "/api/accounts/hospital",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "归属测试医院",
            "username": f"h_{suffix}",
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    hospital_token = login(client, f"h_{suffix}")

    # 医院提交申请
    resp = client.post(
        "/api/bindings",
        headers=auth(hospital_token),
        json={"spd_org_id": spd.id, "remark": "申请归属"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "pending", "新申请应该是待审批"
    binding_id = resp.json()["id"]

    # 管理员能看到待审申请
    resp = client.get(
        "/api/bindings?status_filter=pending", headers=auth(tokens["admin"])
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["total"] >= 1, "管理员应该看得到待审申请"

    # 审核通过
    resp = client.post(
        f"/api/bindings/{binding_id}/approve", headers=auth(tokens["admin"])
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "approved", "审核通过后状态应为 approved"


def test_已归属的医院不能重复申请(client: TestClient, tokens: dict, db_session) -> None:
    """★ 一家医院只能有一个"已通过"的归属。

    实现上靠 PostgreSQL 的**部分唯一索引**：
        UNIQUE (hospital_org_id) WHERE status = 'approved'
    普通唯一索引做不到"允许多条待审、但只允许一条已通过"。
    """
    from sqlalchemy import select

    from app.models.identity import Organization, OrgType

    spd = db_session.scalar(
        select(Organization).where(Organization.org_type == OrgType.SPD.value)
    )

    suffix = uuid4().hex[:6]
    client.post(
        "/api/accounts/hospital",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "重复申请医院",
            "username": f"h_{suffix}",
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    hospital_token = login(client, f"h_{suffix}")

    # 第一次申请 + 审核通过
    resp = client.post(
        "/api/bindings",
        headers=auth(hospital_token),
        json={"spd_org_id": spd.id, "remark": "第一次申请"},
    )
    binding_id = resp.json()["id"]
    client.post(f"/api/bindings/{binding_id}/approve", headers=auth(tokens["admin"]))

    # 第二次申请必须被拒
    resp = client.post(
        "/api/bindings",
        headers=auth(hospital_token),
        json={"spd_org_id": spd.id, "remark": "第二次申请"},
    )
    assert resp.status_code == 400, "已归属的医院重复申请必须被拒（400）"


def test_医院不能审批自己的归属申请(client: TestClient, tokens: dict, db_session) -> None:
    """自己申请、自己审批 = 没有控制。审批权必须在管理员手里。"""
    from sqlalchemy import select

    from app.models.identity import Organization, OrgType

    spd = db_session.scalar(
        select(Organization).where(Organization.org_type == OrgType.SPD.value)
    )

    suffix = uuid4().hex[:6]
    client.post(
        "/api/accounts/hospital",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "自审测试医院",
            "username": f"h_{suffix}",
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    hospital_token = login(client, f"h_{suffix}")

    resp = client.post(
        "/api/bindings",
        headers=auth(hospital_token),
        json={"spd_org_id": spd.id},
    )
    binding_id = resp.json()["id"]

    resp = client.post(
        f"/api/bindings/{binding_id}/approve", headers=auth(hospital_token)
    )
    assert resp.status_code == 403, "医院自审必须被拒（403）"


# ---------------------------------------------------------------------------
# 商品与资质
# ---------------------------------------------------------------------------


def test_厂商建商品并提交资质(client: TestClient, tokens: dict) -> None:
    """厂商建商品 → 提交资质 → 管理员审核通过。

    ★ 资质有有效期，系统会自动判定"临期 / 过期"，
    这是原系统没有的——过期资质如果没人管，医疗合规风险很大。
    """
    suffix = uuid4().hex[:6]
    resp = client.post(
        "/api/skus",
        headers=auth(tokens["vendor"]),
        json={
            "sku_type": "reagent",
            "code": f"R-{suffix}",
            "name": "测试试剂",
            "origin": "国产",
        },
    )
    assert resp.status_code == 200, resp.text
    sku_id = resp.json()["id"]

    # 20 天后到期 → 应判定为"临期"
    valid_to = (date.today() + timedelta(days=20)).isoformat()
    resp = client.post(
        "/api/qualifications",
        headers=auth(tokens["vendor"]),
        json={
            "sku_id": sku_id,
            "qualification_type": "注册证",
            "file_name": "cert.pdf",
            "file_path": "/tmp/cert.pdf",
            "valid_to": valid_to,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["audit_status"] == "pending"
    assert resp.json()["expiry_state"] == "expiring_soon", "20 天后到期应判定为临期"
    qual_id = resp.json()["id"]

    # 厂商不能自己审
    resp = client.post(
        f"/api/qualifications/{qual_id}/review",
        headers=auth(tokens["vendor"]),
        json={"approve": True},
    )
    assert resp.status_code == 403, "厂商自审资质必须被拒（403）"

    # 管理员审核通过
    resp = client.post(
        f"/api/qualifications/{qual_id}/review",
        headers=auth(tokens["admin"]),
        json={"approve": True},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["audit_status"] == "approved"


def test_医院不能建商品(client: TestClient, tokens: dict) -> None:
    """商品是厂商的，医院只能看和买，不能造。"""
    resp = client.post(
        "/api/skus",
        headers=auth(tokens["hospital"]),
        json={"sku_type": "reagent", "code": "X-001", "name": "越权商品"},
    )
    assert resp.status_code == 403


def test_商家改凭证后必须重新审核(client: TestClient, tokens: dict) -> None:
    """★ 审核通过后商家又改了内容 → 自动退回待审核。

    如果不改，那"审核通过"就只对提交那一刻的内容有效——
    商家可以先交一份合规的，审核通过后偷偷改成不合规的。
    """
    suffix = uuid4().hex[:6]
    resp = client.post(
        "/api/accounts/merchant",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "凭证测试商家",
            "username": f"m_{suffix}",
            "password": DEV_PASSWORD,
        },
    )
    merchant_token = login(client, f"m_{suffix}")

    resp = client.post(
        "/api/credentials",
        headers=auth(merchant_token),
        json={
            "credential_type": "营业执照",
            "credential_no": "91120000MA0000000X",
            "issuer": "市场监管委",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["audit_status"] == "pending"
    cred_id = resp.json()["id"]

    # 管理员审核通过
    resp = client.post(
        f"/api/credentials/{cred_id}/review",
        headers=auth(tokens["admin"]),
        json={"approve": True},
    )
    assert resp.status_code == 200
    assert resp.json()["audit_status"] == "approved"

    # 商家修改 → 必须退回待审核
    resp = client.patch(
        f"/api/credentials/{cred_id}",
        headers=auth(merchant_token),
        json={"credential_no": "91120000MA0000000Y"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["audit_status"] == "pending", "改过内容必须重新审核"


# ---------------------------------------------------------------------------
# 供应关联与销售关联
# ---------------------------------------------------------------------------


def _setup_relation_chain(client: TestClient, tokens: dict, db_session) -> dict:
    """把"开户 → 归属 → 商品 → 供应关联 → 销售关联"整条前置链跑一遍。

    ★ 这是一个"测试夹具函数"。多个测试都需要这条前置链，
    抽成一个函数就不用复制粘贴。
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

    # 医院开户 + 归属
    client.post(
        "/api/accounts/hospital",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "链路测试医院",
            "username": f"h_{suffix}",
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    hospital_token = login(client, f"h_{suffix}")
    resp = client.post(
        "/api/bindings",
        headers=auth(hospital_token),
        json={"spd_org_id": spd.id},
    )
    binding_id = resp.json()["id"]
    client.post(f"/api/bindings/{binding_id}/approve", headers=auth(tokens["admin"]))

    # 厂商建商品
    resp = client.post(
        "/api/skus",
        headers=auth(tokens["vendor"]),
        json={
            "sku_type": "reagent",
            "code": f"R-{suffix}",
            "name": "链路测试试剂",
            "origin": "国产",
        },
    )
    sku_id = resp.json()["id"]

    # 供应关联：厂商定价，扣率 10%
    # ★ 注意这里**不能**传 tax_rate——税率改由管理员的发票口径统一配置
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

    # 销售关联：SPD 管理员只填加价倍数，售价由系统算
    # 收购价 = 100 × (1 - 10%) = 90；倍数 1.5 → 售价 135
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
    sales_relation_id = resp.json()["id"]
    assert num(resp.json()["sale_price"]) == Decimal("135.00")

    return {
        "spd_org_id": spd.id,
        "merchant_org_id": merchant.id,
        "sku_id": sku_id,
        "supply_relation_id": supply_relation_id,
        "sales_relation_id": sales_relation_id,
        "hospital_token": hospital_token,
        "suffix": suffix,
    }


def _org_id_of(client: TestClient, token: str) -> int:
    """从 /auth/me 拿当前登录者所属组织 id。"""
    resp = client.get("/auth/me", headers=auth(token))
    return resp.json()["org_id"]


def test_定价权在厂商(client: TestClient, tokens: dict, db_session) -> None:
    """★ 基准价只有厂商能定，SPD 管理员不能改——但扣率可以。

    这条规则背后的业务逻辑：
        基准价是厂商的成本底线，SPD 改了就等于替厂商做主；
        扣率是 SPD 的谈判结果，本来就该 SPD 定。
    """
    ctx = _setup_relation_chain(client, tokens, db_session)

    # SPD 管理员改基准价 → 403
    resp = client.patch(
        f"/api/supply-relations/{ctx['supply_relation_id']}",
        headers=auth(tokens["admin"]),
        json={"base_price": "80.00"},
    )
    assert resp.status_code == 403, "SPD 管理员改基准价必须被拒（403）"

    # SPD 管理员改扣率 → 200
    resp = client.patch(
        f"/api/supply-relations/{ctx['supply_relation_id']}",
        headers=auth(tokens["admin"]),
        json={"discount_rate": "5"},
    )
    assert resp.status_code == 200, resp.text
    assert num(resp.json()["discount_rate"]) == 5


def test_未归属的医院不能被定价(client: TestClient, tokens: dict, db_session) -> None:
    """★ Q1 的防线：医院没归属任何 SPD，就不能给它建销售关联。

    否则一个 SPD 可以随便往"别人家的医院"名下塞商品和价格。

    ★ 注意这里要**新开一家医院**：种子里的示例医院是已经归属本 SPD 的
    （种子数据里补了归属记录），直接拿它来测会拿到 200，测不出这条规则。
    """
    from sqlalchemy import select

    from app.models.identity import Organization, OrgType

    merchant = db_session.scalar(
        select(Organization).where(Organization.org_type == OrgType.MERCHANT.value)
    )

    suffix = uuid4().hex[:6]

    # 新开一家医院，**故意不申请归属**
    resp = client.post(
        "/api/accounts/hospital",
        headers=auth(tokens["admin"]),
        json={
            "org_name": "未归属测试医院",
            "username": f"nh_{suffix}",
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    assert resp.status_code == 200, resp.text
    unbound_hospital_id = resp.json()["org_id"]

    resp = client.post(
        "/api/skus",
        headers=auth(tokens["vendor"]),
        json={
            "sku_type": "reagent",
            "code": f"R-{suffix}",
            "name": "未归属测试试剂",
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
    supply_relation_id = resp.json()["id"]

    resp = client.post(
        "/api/sales-relations",
        headers=auth(tokens["admin"]),
        json={
            "hospital_org_id": unbound_hospital_id,
            "sku_id": sku_id,
            "supply_relation_id": supply_relation_id,
            "markup_rate": "1.5",
        },
    )
    assert resp.status_code == 400, "给未归属医院定价必须被拒（400）"


# ---------------------------------------------------------------------------
# 下单、缺货、需求单转采购（对应原系统 Q6）
# ---------------------------------------------------------------------------


def test_下单缺货如实报告而不是报错(client: TestClient, tokens: dict, db_session) -> None:
    """★ 没货时下单仍然成功，但返回缺货清单告诉调用方"差多少"。

    原系统的问题：缺货信息断了——医院下不了单，SPD 也不知道该补什么货。
    """
    ctx = _setup_relation_chain(client, tokens, db_session)

    resp = client.post(
        "/api/sales-orders",
        headers=auth(ctx["hospital_token"]),
        json={
            "spd_org_id": ctx["spd_org_id"],
            "lines": [
                {
                    "sku_id": ctx["sku_id"],
                    "sales_relation_id": ctx["sales_relation_id"],
                    "quantity": "5",
                }
            ],
        },
    )
    assert resp.status_code == 200, f"缺货不该导致下单失败：{resp.text}"
    data = resp.json()
    assert data["order"]["id"] > 0

    shortages = data["shortages"]
    assert len(shortages) == 1, "应该报告 1 项缺货"
    assert num(shortages[0]["shortfall"]) == 5, "应如实报告差 5 件"


def test_下单后库存占用增加(client: TestClient, tokens: dict, db_session) -> None:
    """下单会占用库存——即使仓库里还没货。

    ★ 占用是"算出来的"：订单行只要没取消、没发完，就计入占用。
    所以这里不需要任何"库存字段"被写入，查询时自动算出来。
    """
    from sqlalchemy import select

    from app.models.inventory import Warehouse

    ctx = _setup_relation_chain(client, tokens, db_session)
    warehouse = db_session.scalar(select(Warehouse))

    client.post(
        "/api/sales-orders",
        headers=auth(ctx["hospital_token"]),
        json={
            "spd_org_id": ctx["spd_org_id"],
            "lines": [
                {
                    "sku_id": ctx["sku_id"],
                    "sales_relation_id": ctx["sales_relation_id"],
                    "quantity": "5",
                }
            ],
        },
    )

    resp = client.get(
        f"/api/stock/{ctx['sku_id']}?warehouse_id={warehouse.id}",
        headers=auth(tokens["operator"]),
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()
    assert num(s["on_hand"]) == 0
    assert num(s["reserved"]) == 5, "5 件被订单占用"
    assert num(s["available"]) == -5, "可用为负 = 缺货信号"


def test_需求单转采购单并记下关联(client: TestClient, tokens: dict, db_session) -> None:
    """★ Q6 的完整闭环：缺货 → 需求单 → 转采购单 → 需求单记下它变成了哪张单。

    原系统缺货信息断链：医院提了需求，SPD 那边看不到，也没法转成采购动作。
    """
    ctx = _setup_relation_chain(client, tokens, db_session)

    resp = client.post(
        "/api/requisitions",
        headers=auth(ctx["hospital_token"]),
        json={
            "sku_id": ctx["sku_id"],
            "quantity": "5",
            "spd_org_id": ctx["spd_org_id"],
            "reason": "临床急需",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "open"
    requisition_id = resp.json()["id"]

    # 医院不能自己转采购
    resp = client.post(
        f"/api/requisitions/{requisition_id}/convert",
        headers=auth(ctx["hospital_token"]),
        json={"supply_relation_id": ctx["supply_relation_id"]},
    )
    assert resp.status_code == 403, "医院自己转采购必须被拒（403）"

    # 操作员转采购
    resp = client.post(
        f"/api/requisitions/{requisition_id}/convert",
        headers=auth(tokens["operator"]),
        json={"supply_relation_id": ctx["supply_relation_id"]},
    )
    assert resp.status_code == 200, resp.text
    po = resp.json()

    # 进价 = 基准价 100 × (1 - 扣率 10%) = 90，5 件 = 450
    assert num(po["total_amount"]) == Decimal("450.00"), (
        f"金额应按扣率算对：100×0.9×5=450，实际 {po['total_amount']}"
    )

    # 需求单记下了它变成了哪张采购单
    resp = client.get(
        "/api/requisitions?status_filter=converted", headers=auth(tokens["operator"])
    )
    assert resp.status_code == 200, resp.text
    linked = [r for r in resp.json()["items"] if r["id"] == requisition_id]
    assert len(linked) == 1
    assert linked[0]["converted_supply_order_id"] == po["id"], (
        "需求单必须记下它变成了哪张采购单——否则需求和采购还是断的"
    )


def test_重复转采购被拒(client: TestClient, tokens: dict, db_session) -> None:
    """一张需求单只能转一次采购，否则会重复下单、重复占钱。"""
    ctx = _setup_relation_chain(client, tokens, db_session)

    resp = client.post(
        "/api/requisitions",
        headers=auth(ctx["hospital_token"]),
        json={
            "sku_id": ctx["sku_id"],
            "quantity": "5",
            "spd_org_id": ctx["spd_org_id"],
            "reason": "临床急需",
        },
    )
    requisition_id = resp.json()["id"]

    client.post(
        f"/api/requisitions/{requisition_id}/convert",
        headers=auth(tokens["operator"]),
        json={"supply_relation_id": ctx["supply_relation_id"]},
    )
    resp = client.post(
        f"/api/requisitions/{requisition_id}/convert",
        headers=auth(tokens["operator"]),
        json={"supply_relation_id": ctx["supply_relation_id"]},
    )
    assert resp.status_code == 400, "重复转采购必须被拒（400）"


# ---------------------------------------------------------------------------
# 仓库与取消订单（对应原系统 Q8）
# ---------------------------------------------------------------------------


def test_只有管理员能建仓库(client: TestClient, tokens: dict) -> None:
    """仓库是资产归口，建仓库是管理动作。"""
    suffix = uuid4().hex[:6]

    resp = client.post(
        "/api/warehouses", headers=auth(tokens["operator"]), json={"name": f"越权仓-{suffix}"}
    )
    assert resp.status_code == 403, "操作员建仓库必须被拒（403）"

    resp = client.post(
        "/api/warehouses", headers=auth(tokens["admin"]), json={"name": f"测试仓-{suffix}"}
    )
    assert resp.status_code == 200, resp.text


def test_取消订单自动释放库存占用(client: TestClient, tokens: dict, db_session) -> None:
    """★ Q8 的根治：取消订单不需要"冲库存"这个动作。

    因为占用是**算出来的**（订单行没取消就计入占用），
    把订单行标记为已取消，占用自动归零——不存在"忘了冲库存"这种 bug。
    """
    from sqlalchemy import select

    from app.models.inventory import Warehouse

    ctx = _setup_relation_chain(client, tokens, db_session)
    warehouse = db_session.scalar(select(Warehouse))

    resp = client.post(
        "/api/sales-orders",
        headers=auth(ctx["hospital_token"]),
        json={
            "spd_org_id": ctx["spd_org_id"],
            "lines": [
                {
                    "sku_id": ctx["sku_id"],
                    "sales_relation_id": ctx["sales_relation_id"],
                    "quantity": "5",
                }
            ],
        },
    )
    sales_order_id = resp.json()["order"]["id"]

    # 取消前：占用 5
    resp = client.get(
        f"/api/stock/{ctx['sku_id']}?warehouse_id={warehouse.id}",
        headers=auth(tokens["operator"]),
    )
    assert num(resp.json()["reserved"]) == 5

    # 取消
    resp = client.post(
        f"/api/sales-orders/{sales_order_id}/cancel",
        headers=auth(ctx["hospital_token"]),
        json={"reason": "测试取消订单释放占用"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["fulfillment_status"] == "cancelled"

    # 取消后：占用自动归零，没有做任何"冲库存"操作
    resp = client.get(
        f"/api/stock/{ctx['sku_id']}?warehouse_id={warehouse.id}",
        headers=auth(tokens["operator"]),
    )
    assert num(resp.json()["reserved"]) == 0, "取消后占用应自动归零"


def test_重复取消被拒(client: TestClient, tokens: dict, db_session) -> None:
    """已取消的订单不能再取消——状态机不允许。"""
    ctx = _setup_relation_chain(client, tokens, db_session)

    resp = client.post(
        "/api/sales-orders",
        headers=auth(ctx["hospital_token"]),
        json={
            "spd_org_id": ctx["spd_org_id"],
            "lines": [
                {
                    "sku_id": ctx["sku_id"],
                    "sales_relation_id": ctx["sales_relation_id"],
                    "quantity": "5",
                }
            ],
        },
    )
    sales_order_id = resp.json()["order"]["id"]

    client.post(
        f"/api/sales-orders/{sales_order_id}/cancel",
        headers=auth(ctx["hospital_token"]),
        json={"reason": "第一次取消"},
    )
    resp = client.post(
        f"/api/sales-orders/{sales_order_id}/cancel",
        headers=auth(ctx["hospital_token"]),
        json={"reason": "第二次取消测试"},
    )
    assert resp.status_code == 400, "重复取消必须被拒（400）"


def test_取消原因太短被拒(client: TestClient, tokens: dict, db_session) -> None:
    """★ Pydantic 在**入口**就拦下格式不对的请求，根本不会走到业务逻辑。

    这就是"参数校验前置"的价值：业务代码可以假设"传进来的参数一定合法"。
    返回 422（Unprocessable Entity）而不是 400——
    422 是专门表示"请求格式对但内容校验没过"的状态码。
    """
    ctx = _setup_relation_chain(client, tokens, db_session)

    resp = client.post(
        "/api/sales-orders",
        headers=auth(ctx["hospital_token"]),
        json={
            "spd_org_id": ctx["spd_org_id"],
            "lines": [
                {
                    "sku_id": ctx["sku_id"],
                    "sales_relation_id": ctx["sales_relation_id"],
                    "quantity": "5",
                }
            ],
        },
    )
    sales_order_id = resp.json()["order"]["id"]

    resp = client.post(
        f"/api/sales-orders/{sales_order_id}/cancel",
        headers=auth(ctx["hospital_token"]),
        json={"reason": "太短"},  # 少于 5 个字
    )
    assert resp.status_code == 422, f"格式校验没过应返回 422，实际 {resp.status_code}"
