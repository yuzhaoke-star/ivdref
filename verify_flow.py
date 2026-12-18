"""
端到端验证脚本 —— 把整条业务链路真实跑一遍。

为什么需要它？
--------------
单元测试（tests/）只验证"规则算得对"，不碰数据库。
这个脚本连着**真实运行的服务器 + 真实的 PostgreSQL**，把
"登录 → 入库 → 发货 → 收款 → 逆向" 整条链走一遍，
证明系统不是"规则写对了"，而是"真的能用"。

用法（先启动服务：python -m uvicorn app.main:app --reload）：
    python verify_flow.py

安全说明：脚本**不会打印令牌和密码**，只打印业务数字。

设计要点：
    - 不硬编码 id，一律从数据库查（否则 seed.py --reset 之后 id 会变）
    - 逐项断言，最后统一汇总；不用 assert，因为 assert 失败会中断，后面的问题就看不到了
    - 任何一项不通过，脚本以非零状态码退出，方便以后接进 CI
"""

import json
import sys
import urllib.error
import urllib.request
from decimal import Decimal

BASE = "http://127.0.0.1:8000"
PASSWORD = "IvDref@2026"  # 本地开发测试密码，与 seed.py 一致

FAILURES: list[str] = []


def load_ids() -> dict:
    """从数据库查出要用到的 id，而不是硬编码。

    ★ 为什么不能写死 WAREHOUSE_ID = 1？
    因为你一旦执行 `python seed.py --reset`，Postgres 的自增序列**不会归零**，
    新插入的行 id 会变成 2、3、4……硬编码的脚本就全错了。
    """
    from sqlalchemy import select

    from app.infra.db import SessionLocal
    from app.models.catalog import Sku
    from app.models.inventory import Warehouse
    from app.models.order import (
        SalesOrder,
        SalesOrderLine,
        SupplyOrder,
        SupplyOrderLine,
    )

    db = SessionLocal()
    try:
        warehouse = db.scalar(select(Warehouse))
        sku = db.scalar(select(Sku).where(Sku.code == "R-001"))
        supply_order = db.scalar(
            select(SupplyOrder).where(SupplyOrder.order_no == "SO-20261217-001")
        )
        supply_line = db.scalar(
            select(SupplyOrderLine).where(SupplyOrderLine.order_id == supply_order.id)
        )
        sales_order = db.scalar(
            select(SalesOrder).where(SalesOrder.order_no == "PO-20261217-001")
        )
        sales_line = db.scalar(
            select(SalesOrderLine).where(SalesOrderLine.order_id == sales_order.id)
        )
        return {
            "warehouse_id": warehouse.id,
            "sku_id": sku.id,
            "supply_order_id": supply_order.id,
            "supply_line_id": supply_line.id,
            "sales_order_id": sales_order.id,
            "sales_line_id": sales_line.id,
        }
    finally:
        db.close()


IDS = load_ids()
WAREHOUSE_ID = IDS["warehouse_id"]
SKU_ID = IDS["sku_id"]
SUPPLY_ORDER_ID = IDS["supply_order_id"]
SUPPLY_LINE_ID = IDS["supply_line_id"]
SALES_ORDER_ID = IDS["sales_order_id"]
SALES_LINE_ID = IDS["sales_line_id"]


def call(method: str, path: str, token: str | None = None, body: dict | None = None):
    """发一个 HTTP 请求，返回 (状态码, 响应体)。

    urllib 是 Python 自带的 HTTP 客户端，不需要额外安装。
    """
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        # Bearer 是 JWT 的标准携带方式：Authorization: Bearer <令牌>
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            # 500 这类错误返回的不是 JSON（可能是纯文本），原样带回前 300 字方便排查
            return e.code, {"detail": raw[:300]}


def login(username: str, role: str | None = None) -> str:
    body = {"username": username, "password": PASSWORD}
    if role:
        body["role"] = role
    status, data = call("POST", "/auth/login", body=body)
    if status != 200:
        raise SystemExit(f"登录失败（{username}）：HTTP {status} {data}")
    token = data["access_token"]
    print(f"  登录成功：{username} → 角色 {data['role']}，令牌已签发（长度 {len(token)}，已隐藏）")
    return token


def show_stock(token: str, label: str) -> dict:
    """查库存快照并打印，返回快照字典供断言使用。"""
    status, d = call("GET", f"/api/stock/{SKU_ID}?warehouse_id={WAREHOUSE_ID}", token)
    print(
        f"  [{label}] HTTP {status} → 在库 {d['on_hand']} | 占用 {d['reserved']} | "
        f"可用 {d['available']}"
    )
    return d


def num(value: str) -> Decimal:
    """把接口返回的数字字符串转成 Decimal 再比较。

    ★ 为什么不能直接比字符串？
    Decimal("0") 的字符串是 "0"，而 Decimal("0.0000") 是 "0.0000"——
    数值相等但字符串不等。断言里写死 "0.0000" 就会把正确的结果误判成失败。
    **数字一律转成数值再比，不要比字符串。**
    """
    return Decimal(str(value))


def check(condition: bool, description: str) -> None:
    """断言一条。失败只记录、不中断，这样一次能看到所有问题。"""
    mark = "通过" if condition else "失败"
    print(f"  [{mark}] {description}")
    if not condition:
        FAILURES.append(description)


def main() -> None:
    print("=" * 66)
    print("第 1 段：入库前")
    print("=" * 66)
    op_token = login("spd_operator", "operator")
    s = show_stock(op_token, "入库前")
    check(
        num(s["on_hand"]) == 0 and num(s["reserved"]) == 4 and num(s["available"]) == -4,
        "入库前：在库 0、占用 4、可用 -4（负数是缺货信号，不是 bug）",
    )

    print("\n" + "=" * 66)
    print("第 2 段：供应订单入库 6 件（货进来）")
    print("=" * 66)
    status, d = call(
        "POST",
        "/api/supply/receive",
        op_token,
        {
            "order_id": SUPPLY_ORDER_ID,
            "line_id": SUPPLY_LINE_ID,
            "quantity": "6",
            "warehouse_id": WAREHOUSE_ID,
        },
    )
    print(f"  入库 HTTP {status} → {d}")
    check(status == 200, "入库接口返回 200")
    s = show_stock(op_token, "入库后")
    check(
        num(s["on_hand"]) == 6 and num(s["reserved"]) == 4 and num(s["available"]) == 2,
        "入库后：在库 6、占用 4、可用 2",
    )

    print("\n" + "=" * 66)
    print("第 3 段：销售订单发货 2 件（货出去）")
    print("=" * 66)
    status, d = call(
        "POST",
        "/api/sales/ship",
        op_token,
        {
            "order_id": SALES_ORDER_ID,
            "line_id": SALES_LINE_ID,
            "quantity": "2",
            "warehouse_id": WAREHOUSE_ID,
        },
    )
    print(f"  发货 HTTP {status} → {d}")
    check(status == 200, "发货接口返回 200")
    s = show_stock(op_token, "发货后")
    check(
        num(s["on_hand"]) == 4 and num(s["reserved"]) == 2 and num(s["available"]) == 2,
        "发货后：在库 4、占用 2、可用 2（原系统在这里会算成 0）",
    )

    print("\n" + "=" * 66)
    print("第 4 段：越权测试 —— 操作员能不能自己登记收款？")
    print("=" * 66)
    status, d = call(
        "POST",
        "/api/finance/inbound",
        op_token,
        {"sales_order_id": SALES_ORDER_ID, "amount": "600.00", "voucher_no": "TEST-001"},
    )
    print(f"  操作员登记收款 HTTP {status} → {d.get('detail')}")
    check(status == 403, "操作员登记收款被拒（403）：管货的人不能自己确认钱到账")

    print("\n" + "=" * 66)
    print("第 5 段：管理员登记收款 600 元（钱进来）")
    print("=" * 66)
    admin_token = login("spd_admin", "admin")
    status, d = call(
        "POST",
        "/api/finance/inbound",
        admin_token,
        {
            "sales_order_id": SALES_ORDER_ID,
            "amount": "600.00",
            "voucher_no": "BK-20261217-001",
            "remark": "医院首笔回款",
        },
    )
    print(f"  收款 HTTP {status} → {d}")
    check(status == 200 and d.get("payment_status") == "paid", "收款后资金状态变为 paid")
    check(
        d.get("fulfillment_status") == "partially_shipped",
        "收款没有改动履约状态（仍是部分发货）——货和钱两条轴独立",
    )

    print("\n" + "=" * 66)
    print("第 6 段：看订单的两条状态轴")
    print("=" * 66)
    status, d = call("GET", f"/api/orders/{SALES_ORDER_ID}/financial", admin_token)
    print(f"  HTTP {status} → {d}")
    check(
        d.get("fulfillment_status") == "partially_shipped" and d.get("payment_status") == "paid",
        "两条轴并存：货=部分发货、钱=已收清",
    )

    print("\n" + "=" * 66)
    print("第 7 段：逆向流程 —— 医院退货 2 件")
    print("=" * 66)
    status, d = call(
        "POST",
        "/api/reversals",
        op_token,
        {
            "reversal_type": "sales_return",
            "sku_id": SKU_ID,
            "warehouse_id": WAREHOUSE_ID,
            "quantity": "2",
            "original_ref_type": "sales_order",
            "original_ref_id": SALES_ORDER_ID,
            "reason": "医院验收发现 2 件包装破损，拒收退回",
        },
    )
    print(f"  创建逆向单 HTTP {status} → {d}")
    check(status == 200 and d.get("status") == "pending", "逆向单创建成功，状态为待审批")
    reversal_id = d.get("id")
    s = show_stock(op_token, "逆向待审批")
    check(num(s["on_hand"]) == 4, "待审批期间库存不变（仍是 4）——审批前不生效")

    if reversal_id is None:
        check(False, "逆向单未创建成功，无法继续审批步骤")
    else:
        status, d = call("POST", f"/api/reversals/{reversal_id}/approve", admin_token)
        print(f"  审批通过 HTTP {status} → {d}")
        check(status == 200 and d.get("status") == "approved", "逆向单审批通过")
        s = show_stock(op_token, "逆向生效后")
        check(
            num(s["on_hand"]) == 6,
            "审批后库存从 4 回到 6：靠追加反向流水，历史流水一条没改",
        )

    print("\n" + "=" * 66)
    if FAILURES:
        print(f"有 {len(FAILURES)} 项未通过：")
        for item in FAILURES:
            print("  -", item)
        print("=" * 66)
        sys.exit(1)
    print("全部检查通过：整条业务链路真实跑通。")
    print("=" * 66)


if __name__ == "__main__":
    main()
