"""
集成测试（一）：核心业务闭环 —— 入库 → 发货 → 收款 → 逆向。

★ 集成测试和单元测试的区别
--------------------------
单元测试（tests/test_stock_engine.py 等）：只测"规则算得对不对"，
    不连数据库、不发 HTTP，毫秒级跑完。
集成测试（本文件）：连**真实 PostgreSQL**、通过**真实 HTTP 接口**，
    把整条业务链路跑一遍，证明"系统真的能用"。

★ 为什么每个测试都要自己把前置步骤做一遍？
----------------------------------------
verify_flow.py 是一个从上到下的大脚本：先入库、再发货、再收款……
它有个致命问题：**你不能单独跑其中某一步**。想验证"收款"，
必须先把入库和发货重跑一遍；改了入库逻辑，后面的步骤全跟着变。

这里改成"每个测试自己准备前置数据"：
    test_发货后可用库存是2  →  自己先入库 6 件，再发货 2 件，然后断言
    test_收款不改履约状态   →  自己先入库、发货，再收款，然后断言

代价是重复写几行前置代码，换来的是：
    - 任何一个测试都能单独跑：pytest tests/integration/test_flow.py::test_xxx
    - 改一个测试不会连累别的
    - 失败时一眼看出是哪一步坏了
这是测试的黄金原则：**测试之间互不依赖**。

★ 关于数字比较
--------------
接口返回的数字是字符串（"6.0000" / "0"）。
永远先转成 Decimal 再比较，不要比字符串——
Decimal("0") 和 Decimal("0.0000") 数值相等但字符串不等。
"""

from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import auth


# ---------------------------------------------------------------------------
# 小工具：把"前置步骤"封装成函数，测试里一行调用
# ---------------------------------------------------------------------------


def get_stock(client: TestClient, token: str, ids: dict) -> dict:
    """查库存快照。返回 {"on_hand": ..., "reserved": ..., "available": ...}"""
    resp = client.get(
        f"/api/stock/{ids['sku_id']}?warehouse_id={ids['warehouse_id']}",
        headers=auth(token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def num(value) -> Decimal:
    """把接口返回的数字字符串转成 Decimal。"""
    return Decimal(str(value))


def receive(client: TestClient, token: str, ids: dict, quantity: str) -> None:
    """供应订单入库（货进来）。"""
    resp = client.post(
        "/api/supply/receive",
        headers=auth(token),
        json={
            "order_id": ids["supply_order_id"],
            "line_id": ids["supply_line_id"],
            "quantity": quantity,
            "warehouse_id": ids["warehouse_id"],
        },
    )
    assert resp.status_code == 200, f"入库失败：{resp.text}"


def ship(client: TestClient, token: str, ids: dict, quantity: str) -> None:
    """销售订单发货（货出去）。"""
    resp = client.post(
        "/api/sales/ship",
        headers=auth(token),
        json={
            "order_id": ids["sales_order_id"],
            "line_id": ids["sales_line_id"],
            "quantity": quantity,
            "warehouse_id": ids["warehouse_id"],
        },
    )
    assert resp.status_code == 200, f"发货失败：{resp.text}"


# ---------------------------------------------------------------------------
# 鉴权
# ---------------------------------------------------------------------------


def test_未登录不能调业务接口(client: TestClient, ids: dict) -> None:
    """没带令牌直接调接口，必须被 401 拦下。

    ★ 这是"鉴权真的生效了吗"的证明。如果哪天你改了鉴权代码不小心把它弄坏了，
    这个测试会立刻变红——这就是测试的"回归保护"作用。
    """
    resp = client.get(f"/api/stock/{ids['sku_id']}?warehouse_id={ids['warehouse_id']}")
    assert resp.status_code == 401


def test_错误密码登录被拒(client: TestClient) -> None:
    """密码错了必须 401，而且不能提示"用户不存在"——那会泄露账号是否存在。"""
    resp = client.post(
        "/auth/login", json={"username": "spd_operator", "password": "wrong"}
    )
    assert resp.status_code == 401
    assert "用户名或密码错误" in resp.json()["detail"]


def test_SPD登录必须指定角色(client: TestClient) -> None:
    """SPD 有操作员/管理员两种模式，登录时必须明说自己是哪种。

    ★ 对应原系统的缺陷：它靠"前端勾选 + 第二套密码"区分模式，
    权限边界在浏览器里，拦不住直接调接口的人。
    这里改成服务端强制要求，权限判定全在后端。
    """
    from seed import DEV_PASSWORD

    resp = client.post(
        "/auth/login",
        json={"username": "spd_operator", "password": DEV_PASSWORD},
    )
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# 库存口径（对应原系统 Q3 缺陷）
# ---------------------------------------------------------------------------


def test_入库前库存为0且被订单占用(client: TestClient, tokens: dict, ids: dict) -> None:
    """种子状态：还没入库，但销售订单已经占了 4 件。

    ★ 可用库存是负数（-4），这不是 bug——
    它是"订单已经占了货、但仓库里还没有"的缺货信号。
    """
    s = get_stock(client, tokens["operator"], ids)
    assert num(s["on_hand"]) == 0
    assert num(s["reserved"]) == 4
    assert num(s["available"]) == -4


def test_入库6件后可用库存为2(client: TestClient, tokens: dict, ids: dict) -> None:
    """入库 6 件，在库变 6；4 件被订单占用，所以可用是 2。"""
    receive(client, tokens["operator"], ids, "6")
    s = get_stock(client, tokens["operator"], ids)
    assert num(s["on_hand"]) == 6
    assert num(s["reserved"]) == 4
    assert num(s["available"]) == 2


def test_发货后可用库存是2而不是0(client: TestClient, tokens: dict, ids: dict) -> None:
    """★ 这是整个项目的核心回归测试。

    场景：入库 6 件 → 销售订单占 4 件 → 发货 2 件
    正确结果：在库 4、占用 2、可用 2

    原系统在这里会算出可用 = 0，因为它有 4 处 SQL 各自 SUM(shuliang)，
    其中一处漏减了已发货量。本项目所有库存数字都来自
    app/domain/stock_engine.py 这**唯一**一个公式，所以不会犯这个错。
    """
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")

    s = get_stock(client, tokens["operator"], ids)
    assert num(s["on_hand"]) == 4, "在库应是 6 - 2 = 4"
    assert num(s["reserved"]) == 2, "占用应是 4 - 2 = 2"
    assert num(s["available"]) == 2, "可用应是 4 - 2 = 2（原系统会算成 0）"


def test_库存流水只追加不修改(client: TestClient, tokens: dict, ids: dict, db_session) -> None:
    """★ 证明库存是"算出来的"而不是"存出来的"。

    做三次操作：入库 6 → 发货 2 → 退货冲回 2
    然后查流水表：应该有 3 条记录，一条都没被 UPDATE 或 DELETE。

    ★ 为什么这很重要？
    因为库存数字如果靠"改一个字段"来维护，出了错就查不清历史。
    靠流水累加，任何时点都能重算，也永远能追溯"这个数字怎么来的"。
    """
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")

    # 医院退货 2 件（先建单，再审批）
    resp = client.post(
        "/api/reversals",
        headers=auth(tokens["operator"]),
        json={
            "reversal_type": "sales_return",
            "sku_id": ids["sku_id"],
            "warehouse_id": ids["warehouse_id"],
            "quantity": "2",
            "original_ref_type": "sales_order",
            "original_ref_id": ids["sales_order_id"],
            "reason": "医院验收发现 2 件包装破损，拒收退回",
        },
    )
    assert resp.status_code == 200, resp.text
    reversal_id = resp.json()["id"]
    resp = client.post(
        f"/api/reversals/{reversal_id}/approve", headers=auth(tokens["admin"])
    )
    assert resp.status_code == 200, resp.text

    # 查流水表：3 条，类型分别是 入库 / 发货 / 冲回
    #
    # ★ 注意 quantity 一律存**正数**，方向由 movement_type 表达：
    #   receive（入库）→ 加；ship（发货）→ 减；reverse_ship（冲回发货）→ 加
    # 为什么不用负数？因为"数量 2 件"本身没有方向，
    # 方向是业务含义，交给 movement_type 表达更清楚、也更好统计。
    rows = db_session.execute(
        text(
            "SELECT movement_type, quantity FROM stock_ledger ORDER BY id"
        )
    ).all()
    assert len(rows) == 3, f"应该正好 3 条流水，实际 {len(rows)} 条"
    assert rows[0][0] == "receive"
    assert num(rows[0][1]) == 6
    assert rows[1][0] == "ship"
    assert num(rows[1][1]) == 2
    assert rows[2][0] == "reverse_ship"
    assert num(rows[2][1]) == 2

    # 流水累加 = 在库数量
    s = get_stock(client, tokens["operator"], ids)
    assert num(s["on_hand"]) == 6, "6 - 2 + 2 = 6"


# ---------------------------------------------------------------------------
# 资金与履约分离（对应原系统 Q4 缺陷）
# ---------------------------------------------------------------------------


def test_操作员不能自己登记收款(client: TestClient, tokens: dict, ids: dict) -> None:
    """★ 货和钱分离的组织体现：管货的人不能自己确认钱到账。

    原系统的坑：操作员点"全部发货"时，系统把订单硬编码成"已收款"——
    货一发出去，钱就自动算收到了，账实不符。
    """
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")

    resp = client.post(
        "/api/finance/inbound",
        headers=auth(tokens["operator"]),  # 操作员，不是管理员
        json={
            "sales_order_id": ids["sales_order_id"],
            "amount": "600.00",
            "voucher_no": "TEST-001",
        },
    )
    assert resp.status_code == 403, "操作员登记收款必须被拒（403）"


def test_收款不改变履约状态(client: TestClient, tokens: dict, ids: dict) -> None:
    """★ 两条状态轴独立：收了钱，货的状态不受影响。

    收款前：履约=部分发货，资金=未收款
    收款后：履约=部分发货（不变），资金=已收清
    """
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")

    resp = client.post(
        "/api/finance/inbound",
        headers=auth(tokens["admin"]),
        json={
            "sales_order_id": ids["sales_order_id"],
            "amount": "600.00",
            "voucher_no": "BK-20261217-001",
            "remark": "医院首笔回款",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["payment_status"] == "paid", "钱应该变成已收清"
    assert data["fulfillment_status"] == "partially_shipped", (
        "履约状态不该被收款改动——货和钱是两条独立的轴"
    )


def test_财务视图同时显示两条轴(client: TestClient, tokens: dict, ids: dict) -> None:
    """财务视图里，货和钱的状态并排显示，互不推导。"""
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")
    client.post(
        "/api/finance/inbound",
        headers=auth(tokens["admin"]),
        json={
            "sales_order_id": ids["sales_order_id"],
            "amount": "600.00",
            "voucher_no": "BK-20261217-002",
        },
    )

    resp = client.get(
        f"/api/orders/{ids['sales_order_id']}/financial",
        headers=auth(tokens["admin"]),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["fulfillment_status"] == "partially_shipped"
    assert data["payment_status"] == "paid"


def test_收款金额不能超过应收(client: TestClient, tokens: dict, ids: dict) -> None:
    """订单应收 600 元，收 700 元必须被拒——否则账会乱。"""
    resp = client.post(
        "/api/finance/inbound",
        headers=auth(tokens["admin"]),
        json={
            "sales_order_id": ids["sales_order_id"],
            "amount": "700.00",
            "voucher_no": "BK-OVER-001",
        },
    )
    assert resp.status_code == 400, "超额收款必须被拒（400）"


# ---------------------------------------------------------------------------
# 逆向流程（对应原系统 Q8 缺陷）
# ---------------------------------------------------------------------------


def test_逆向单审批前不生效(client: TestClient, tokens: dict, ids: dict) -> None:
    """★ 逆向单是"先申请、后审批"，审批通过前库存不能动。

    如果创建时就直接改库存，那"申请退货"和"退货完成"就没区别了，
    任何人建个单就能把库存改掉——这是原系统删单不能冲库存的同类问题。
    """
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")

    resp = client.post(
        "/api/reversals",
        headers=auth(tokens["operator"]),
        json={
            "reversal_type": "sales_return",
            "sku_id": ids["sku_id"],
            "warehouse_id": ids["warehouse_id"],
            "quantity": "2",
            "original_ref_type": "sales_order",
            "original_ref_id": ids["sales_order_id"],
            "reason": "医院验收发现 2 件包装破损，拒收退回",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "pending", "新逆向单应该是待审批"

    s = get_stock(client, tokens["operator"], ids)
    assert num(s["on_hand"]) == 4, "待审批期间库存不变（仍是 4）"


def test_逆向审批后靠追加流水冲回(client: TestClient, tokens: dict, ids: dict) -> None:
    """★ 审批通过后库存从 4 回到 6，而且历史流水一条都没被改。

    原系统的坑：删单不能冲库存，库存数字和实际对不上。
    本项目的做法：逆向是一等单据，靠**追加一条反向流水**抵消，
    历史记录原封不动——所以任何时点都能重算和对账。
    """
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")

    resp = client.post(
        "/api/reversals",
        headers=auth(tokens["operator"]),
        json={
            "reversal_type": "sales_return",
            "sku_id": ids["sku_id"],
            "warehouse_id": ids["warehouse_id"],
            "quantity": "2",
            "original_ref_type": "sales_order",
            "original_ref_id": ids["sales_order_id"],
            "reason": "医院验收发现 2 件包装破损，拒收退回",
        },
    )
    reversal_id = resp.json()["id"]

    resp = client.post(
        f"/api/reversals/{reversal_id}/approve", headers=auth(tokens["admin"])
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "approved"

    s = get_stock(client, tokens["operator"], ids)
    assert num(s["on_hand"]) == 6, "4 + 2 = 6，靠追加反向流水，不是改历史"


def test_操作员不能审批逆向单(client: TestClient, tokens: dict, ids: dict) -> None:
    """建单和审批必须是不同的人——否则自己建自己批，控制就失效了。"""
    receive(client, tokens["operator"], ids, "6")
    ship(client, tokens["operator"], ids, "2")

    resp = client.post(
        "/api/reversals",
        headers=auth(tokens["operator"]),
        json={
            "reversal_type": "sales_return",
            "sku_id": ids["sku_id"],
            "warehouse_id": ids["warehouse_id"],
            "quantity": "2",
            "original_ref_type": "sales_order",
            "original_ref_id": ids["sales_order_id"],
            "reason": "医院验收发现 2 件包装破损，拒收退回",
        },
    )
    reversal_id = resp.json()["id"]

    resp = client.post(
        f"/api/reversals/{reversal_id}/approve", headers=auth(tokens["operator"])
    )
    assert resp.status_code == 403, "操作员审批必须被拒（403）"
