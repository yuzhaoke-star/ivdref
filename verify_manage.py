"""
业务写入口端到端验证。

跑法（先确保服务已启动）：
    python verify_manage.py

它验证的是"系统真的能用"，而不是"规则算得对"（那是 tests/ 里单元测试的事）。
每个步骤都有断言，最后如实汇总——**失败就打印失败，不会假装通过**。

★ 这个脚本刻意覆盖了三类东西：
    1. 正常流程能不能走通（开户→归属→商品→资质→关联→下单→需求→采购）
    2. 权限边界拦不拦得住（该 403 的必须 403）
    3. 业务规则守不守得住（该 400 的必须 400，比如未归属不能定价）
"""

import json
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.infra.db import SessionLocal
from app.models.identity import Organization
from app.models.inventory import Warehouse
from seed import DEV_PASSWORD  # 测试密码只在 seed.py 里定义一次

BASE = "http://127.0.0.1:8000"

results: list[tuple[bool, str]] = []


def check(condition: bool, description: str) -> None:
    results.append((bool(condition), description))
    print(f"  [{'通过' if condition else '失败'}] {description}")


def call(method: str, path: str, token: str | None = None, body: dict | None = None):
    """发一个 HTTP 请求，返回 (状态码, 响应体)。"""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return e.code, {"raw": raw[:300]}


def login(username: str, role: str = "") -> str:
    body: dict = {"username": username, "password": DEV_PASSWORD}
    if role:
        body["role"] = role
    status, data = call("POST", "/auth/login", None, body)
    if status != 200:
        raise RuntimeError(f"登录失败 {username}: HTTP {status} {data}")
    return data["access_token"]


def dec(value) -> Decimal:
    """把接口返回的数字字符串转成 Decimal 再比较。

    ★ 不要用字符串直接比数字：Decimal("0") 和 Decimal("0.0000")
    数值相等但字符串不同，用 == 比字符串会误判失败。
    """
    return Decimal(str(value))


def main() -> int:
    suffix = uuid4().hex[:6]
    db = SessionLocal()

    # 从数据库查出种子数据里的组织 id（不硬编码——重置后 id 会变）。
    # ★ 用 setdefault 而不是直接赋值：跑第二遍时库里会有多家医院，
    #   直接赋值会被"后查到的"覆盖，反例就打到已经归属过的医院上了。
    #   按 id 升序取第一条，拿到的一定是最早的种子组织。
    orgs: dict[str, int] = {}
    for o in db.scalars(select(Organization).order_by(Organization.id)).all():
        orgs.setdefault(o.org_type, o.id)
    spd_org_id = orgs["spd"]
    hospital_org_id = orgs["hospital"]
    warehouse_id = db.scalar(select(Warehouse.id))
    db.close()

    print("=" * 68)
    print("业务写入口端到端验证")
    print("=" * 68)

    # ── 0. 登录各类角色 ──
    print("\n【0】登录")
    admin = login("spd_admin", "admin")
    operator = login("spd_operator", "operator")
    vendor = login("vendor_demo")
    check(True, "SPD 管理员 / 操作员 / 厂商 登录成功")

    # ── 1. 开户 ──
    print("\n【1】开户（对应原系统 Q5：商家没有开户入口）")
    merchant_username = f"m_{suffix}"
    hospital_username = f"h_{suffix}"

    s, merchant_acc = call(
        "POST",
        "/api/accounts/merchant",
        admin,
        {"org_name": "验证用商家", "username": merchant_username, "password": DEV_PASSWORD},
    )
    check(s == 200, f"SPD 管理员给商家开户 → HTTP {s}")
    new_merchant_org_id = merchant_acc.get("org_id")

    s, hospital_acc = call(
        "POST",
        "/api/accounts/hospital",
        admin,
        {
            "org_name": "验证用医院",
            "username": hospital_username,
            "password": DEV_PASSWORD,
            "region_code": "120000",
        },
    )
    check(s == 200, f"SPD 管理员给医院开户 → HTTP {s}")
    new_hospital_org_id = hospital_acc.get("org_id")

    s, _ = call(
        "POST",
        "/api/accounts/merchant",
        operator,
        {"org_name": "越权商家", "username": f"x_{suffix}", "password": DEV_PASSWORD},
    )
    check(s == 403, f"操作员越权开户被拒 → HTTP {s}（期望 403）")

    # ── 2. 医院归属 ──
    print("\n【2】医院归属 SPD（对应原系统 Q1：归属靠人工改库）")
    hospital2 = login(hospital_username)

    s, binding = call(
        "POST", "/api/bindings", hospital2, {"spd_org_id": spd_org_id, "remark": "申请归属"}
    )
    check(s == 200 and binding.get("status") == "pending", f"医院提交归属申请 → {binding.get('status')}")
    binding_id = binding.get("id")

    s, page = call("GET", "/api/bindings?status_filter=pending", admin)
    check(s == 200 and page.get("total", 0) >= 1, f"管理员看到待审申请 → 共 {page.get('total')} 条")

    s, binding = call("POST", f"/api/bindings/{binding_id}/approve", admin)
    check(s == 200 and binding.get("status") == "approved", f"管理员审核通过 → {binding.get('status')}")

    s, _ = call("POST", "/api/bindings", hospital2, {"spd_org_id": spd_org_id})
    check(s == 400, f"已归属的医院重复申请被拒 → HTTP {s}（期望 400）")

    # ── 3. 商品与资质 ──
    print("\n【3】商品条目与资质")
    sku_code = f"R-{suffix}"
    s, sku = call(
        "POST",
        "/api/skus",
        vendor,
        {"sku_type": "reagent", "code": sku_code, "name": "验证用试剂", "origin": "国产"},
    )
    check(s == 200, f"厂商新建商品 → HTTP {s}")
    sku_id = sku.get("id")

    s, _ = call(
        "POST", "/api/skus", hospital2, {"sku_type": "reagent", "code": "X", "name": "越权"}
    )
    check(s == 403, f"医院越权建商品被拒 → HTTP {s}（期望 403）")

    valid_to = (date.today() + timedelta(days=20)).isoformat()
    s, qual = call(
        "POST",
        "/api/qualifications",
        vendor,
        {
            "sku_id": sku_id,
            "qualification_type": "注册证",
            "file_name": "cert.pdf",
            "file_path": "/tmp/cert.pdf",
            "valid_to": valid_to,
        },
    )
    check(s == 200 and qual.get("audit_status") == "pending", f"厂商提交资质 → {qual.get('audit_status')}")
    check(
        qual.get("expiry_state") == "expiring_soon",
        f"有效期状态判定为临期（20 天后到期）→ {qual.get('expiry_state')}",
    )
    qual_id = qual.get("id")

    s, _ = call("POST", f"/api/qualifications/{qual_id}/review", vendor, {"approve": True})
    check(s == 403, f"厂商自己审资质被拒 → HTTP {s}（期望 403）")

    s, qual = call("POST", f"/api/qualifications/{qual_id}/review", admin, {"approve": True})
    check(s == 200 and qual.get("audit_status") == "approved", f"管理员审核资质 → {qual.get('audit_status')}")

    # ── 4. 商家凭证 ──
    print("\n【4】商家凭证（改过必须重新审核）")
    merchant2 = login(merchant_username)

    s, cred = call(
        "POST",
        "/api/credentials",
        merchant2,
        {"credential_type": "营业执照", "credential_no": "91120000MA0000000X", "issuer": "市场监管委"},
    )
    check(s == 200 and cred.get("audit_status") == "pending", f"商家提交凭证 → {cred.get('audit_status')}")
    cred_id = cred.get("id")

    s, cred = call("POST", f"/api/credentials/{cred_id}/review", admin, {"approve": True})
    check(s == 200 and cred.get("audit_status") == "approved", f"管理员审核凭证 → {cred.get('audit_status')}")

    s, cred = call("PATCH", f"/api/credentials/{cred_id}", merchant2, {"credential_no": "91120000MA0000000Y"})
    check(
        s == 200 and cred.get("audit_status") == "pending",
        f"商家修改凭证后退回待审核 → {cred.get('audit_status')}",
    )

    # ── 5. 供应关联 ──
    print("\n【5】供应关联与销售关联")
    s, supply_rel = call(
        "POST",
        "/api/supply-relations",
        vendor,
        {
            "sku_id": sku_id,
            "merchant_org_id": new_merchant_org_id,
            "base_price": "100.00",
            "discount_rate": "10",
            "tax_rate": "13",
            "lead_time_days": 7,
        },
    )
    check(s == 200 and dec(supply_rel.get("base_price")) == Decimal("100"), "厂商建立供应关联，基准价 100")
    supply_relation_id = supply_rel.get("id")

    s, _ = call("PATCH", f"/api/supply-relations/{supply_relation_id}", admin, {"base_price": "80.00"})
    check(s == 403, f"SPD 管理员改基准价被拒 → HTTP {s}（期望 403，定价权在厂商）")

    s, supply_rel = call(
        "PATCH", f"/api/supply-relations/{supply_relation_id}", admin, {"discount_rate": "5"}
    )
    check(
        s == 200 and dec(supply_rel.get("discount_rate")) == Decimal("5"),
        f"SPD 管理员改扣率 → {supply_rel.get('discount_rate')}",
    )

    s, _ = call(
        "POST",
        "/api/sales-relations",
        admin,
        {
            "hospital_org_id": hospital_org_id,  # 种子医院，没有归属记录
            "sku_id": sku_id,
            "supply_relation_id": supply_relation_id,
            "sale_price": "150.00",
        },
    )
    check(s == 400, f"给未归属的医院定价被拒 → HTTP {s}（期望 400，Q1 防线）")

    s, sales_rel = call(
        "POST",
        "/api/sales-relations",
        admin,
        {
            "hospital_org_id": new_hospital_org_id,
            "sku_id": sku_id,
            "supply_relation_id": supply_relation_id,
            "sale_price": "150.00",
        },
    )
    check(s == 200, f"给已归属医院建立销售关联 → HTTP {s}")
    sales_relation_id = sales_rel.get("id")

    # ── 6. 下销售单（缺货） ──
    print("\n【6】医院下单（此时没货，应报缺货而不是报错）")
    s, created = call(
        "POST",
        "/api/sales-orders",
        hospital2,
        {
            "spd_org_id": spd_org_id,
            "lines": [{"sku_id": sku_id, "sales_relation_id": sales_relation_id, "quantity": "5"}],
        },
    )
    check(s == 200, f"医院下单成功 → HTTP {s}")
    order = created.get("order", {})
    shortages = created.get("shortages", [])
    sales_order_id = order.get("id")
    check(
        len(shortages) == 1 and dec(shortages[0].get("shortfall")) == Decimal("5"),
        f"缺货清单如实报告差 5 件 → {shortages[0] if shortages else '无'}",
    )

    s, snap = call("GET", f"/api/stock/{sku_id}?warehouse_id={warehouse_id}", operator)
    check(
        s == 200
        and dec(snap.get("on_hand")) == Decimal("0")
        and dec(snap.get("reserved")) == Decimal("5")
        and dec(snap.get("available")) == Decimal("-5"),
        f"下单后占用 5、可用 -5（负数=缺货信号）→ 在库 {snap.get('on_hand')} 占用 {snap.get('reserved')}",
    )

    # ── 7. 缺货需求单 → 转采购 ──
    print("\n【7】缺货需求单转采购（对应原系统 Q6：缺货信息断链）")
    s, req = call(
        "POST",
        "/api/requisitions",
        hospital2,
        {"sku_id": sku_id, "quantity": "5", "spd_org_id": spd_org_id, "reason": "临床急需"},
    )
    check(s == 200 and req.get("status") == "open", f"医院提交需求单 → {req.get('status')}")
    requisition_id = req.get("id")

    s, _ = call("POST", f"/api/requisitions/{requisition_id}/convert", hospital2, {"supply_relation_id": supply_relation_id})
    check(s == 403, f"医院自己转采购被拒 → HTTP {s}（期望 403）")

    s, po = call(
        "POST",
        f"/api/requisitions/{requisition_id}/convert",
        operator,
        {"supply_relation_id": supply_relation_id},
    )
    check(s == 200, f"操作员把需求单转成采购单 → HTTP {s}")
    # 进价 = 100 × (1 - 5%) = 95.00，5 件 = 475.00
    check(
        s == 200 and dec(po.get("total_amount")) == Decimal("475.00"),
        f"采购金额按扣率算对（100×0.95×5=475.00）→ {po.get('total_amount')}",
    )

    s, page = call("GET", "/api/requisitions?status_filter=converted", operator)
    linked = [
        r for r in page.get("items", []) if r.get("id") == requisition_id
    ]
    check(
        len(linked) == 1 and linked[0].get("converted_supply_order_id") == po.get("id"),
        f"需求单记下了它变成了哪张采购单 → 关联订单 id {linked[0].get('converted_supply_order_id') if linked else '无'}",
    )

    # ── 8. 直接下采购单 + 仓库 ──
    print("\n【8】直接下采购单、建仓库")
    s, po2 = call(
        "POST",
        "/api/supply-orders",
        operator,
        {
            "merchant_org_id": new_merchant_org_id,
            "lines": [{"sku_id": sku_id, "supply_relation_id": supply_relation_id, "quantity": "3"}],
        },
    )
    check(
        s == 200 and dec(po2.get("total_amount")) == Decimal("285.00"),
        f"直接下采购单 3 件（95.00×3=285.00）→ {po2.get('total_amount')}",
    )

    s, _ = call("POST", "/api/warehouses", operator, {"name": f"越权仓-{suffix}"})
    check(s == 403, f"操作员建仓库被拒 → HTTP {s}（期望 403）")

    s, wh = call("POST", "/api/warehouses", admin, {"name": f"验证仓-{suffix}"})
    check(s == 200, f"管理员建仓库 → HTTP {s}")

    # ── 9. 取消订单释放占用 ──
    print("\n【9】取消订单（对应原系统 Q8：删单不能冲库存）")
    s, cancelled = call(
        "POST",
        f"/api/sales-orders/{sales_order_id}/cancel",
        hospital2,
        {"reason": "验证脚本取消订单"},
    )
    check(
        s == 200 and cancelled.get("fulfillment_status") == "cancelled",
        f"未发货订单可以取消 → {cancelled.get('fulfillment_status')}",
    )

    s, snap = call("GET", f"/api/stock/{sku_id}?warehouse_id={warehouse_id}", operator)
    check(
        s == 200 and dec(snap.get("reserved")) == Decimal("0"),
        f"取消后库存占用自动归零（不用手工冲库存）→ 占用 {snap.get('reserved')}",
    )

    s, _ = call(
        "POST",
        f"/api/sales-orders/{sales_order_id}/cancel",
        hospital2,
        {"reason": "重复取消测试"},
    )
    check(s == 400, f"重复取消被拒 → HTTP {s}（期望 400）")

    # ── 汇总 ──
    passed = sum(1 for ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 68)
    print(f"结果：{passed}/{total} 项通过")
    if passed != total:
        print("\n未通过的项：")
        for ok, desc in results:
            if not ok:
                print(f"  - {desc}")
        print("=" * 68)
        return 1
    print("全部通过。")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(main())
