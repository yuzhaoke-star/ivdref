"""
种子数据脚本 —— 给本地数据库灌入一批"能跑通业务"的初始数据。

为什么需要它？
--------------
上一轮我们发现：数据库里一个账号都没有，而登录接口只能查库，
所以你永远登不进去；就算登进去，也没有商品、仓库、订单可操作。
这个脚本就是来解决"空库"问题的。

用法：
    python seed.py            # 库为空时灌入数据；已有数据则跳过，不重复插入
    python seed.py --reset    # 先清空所有业务表，再重新灌入（仅本地开发用！）

注意：--reset 会删除数据库里所有业务数据。生产环境绝对不能这么跑。

造出来的数据刻意复刻了原系统 Q3 缺陷的真实场景：
    供应订单 6 件（待入库）→ 销售订单 4 件（待发货）
你入库 6 件、发货 2 件之后，本系统算出的可用库存是 2，
而原系统会算成 0（它漏减了已发货量）。这个对比就是项目的核心卖点。
"""

import sys
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.infra.audit import AuditLog
from app.infra.db import SessionLocal
from app.infra.security import hash_password
from app.models.catalog import (
    InvoiceProfile,
    InvoiceType,
    MerchantCredential,
    Qualification,
    SalesRelation,
    Sku,
    SkuType,
    SupplyRelation,
)
from app.models.finance import Payment, Reversal
from app.models.identity import Organization, OrgType, User
from app.models.inventory import StockLedger, Warehouse
from app.models.onboarding import BindingStatus, HospitalBinding
from app.models.requisition import Requisition
from app.models.order import (
    OrderStatus,
    PayStatus,
    SalesOrder,
    SalesOrderLine,
    SupplyOrder,
    SupplyOrderLine,
)

# 开发环境统一测试密码。真实项目里绝不能这样写，这里只是本地方便。
DEV_PASSWORD = "IvDref@2026"


def reset(db: Session, *, quiet: bool = False) -> None:
    """清空所有业务表。

    删除顺序必须"先子表、后父表"——因为外键约束不允许先删被引用的行。
    这也是为什么不用 TRUNCATE：它对有外键的表更麻烦。

    ★ 新增表时记得加进来。漏了会怎样？
      重置后旧数据还在，再跑验证脚本就会撞唯一约束
      （比如"一家医院只能有一个已通过的归属"）。
    """
    for model in (
        AuditLog,
        Payment,
        Reversal,
        StockLedger,
        # 需求单引用了供应订单和商品，必须在它们之前删
        Requisition,
        HospitalBinding,
        SalesOrderLine,
        SalesOrder,
        SupplyOrderLine,
        SupplyOrder,
        SalesRelation,
        SupplyRelation,
        # 发票口径被两条关联引用，必须在关联之后删
        InvoiceProfile,
        Qualification,
        MerchantCredential,
        Warehouse,
        Sku,
        User,
        Organization,
    ):
        db.execute(delete(model))
    db.commit()
    if not quiet:
        print("已清空所有业务表。")


def already_seeded(db: Session) -> bool:
    """判断是否已经灌过数据。用"有没有用户"来判断最简单。"""
    return db.scalar(select(User.id).limit(1)) is not None


def seed(db: Session, *, quiet: bool = False) -> None:
    """灌入种子数据。

    quiet=True 时不打印任何东西——集成测试会成百上千次调用它，
    打印会把测试输出淹没。只看结果，不看过程。
    """
    # ---------- 1. 组织：四类角色各一个 ----------
    vendor = Organization(
        org_type=OrgType.VENDOR.value, name="示例厂商（试剂厂家）", region_code="120000"
    )
    spd = Organization(
        org_type=OrgType.SPD.value, name="示例 SPD（区域供应链服务商）", region_code="120000"
    )
    hospital = Organization(
        org_type=OrgType.HOSPITAL.value, name="示例医院", region_code="120000"
    )
    merchant = Organization(
        org_type=OrgType.MERCHANT.value, name="示例商家（渠道商）", region_code="120000"
    )
    db.add_all([vendor, spd, hospital, merchant])
    db.flush()  # flush 把对象写进事务并拿到自增 id，但还不提交

    # ---------- 2. 用户：每个组织一个账号 ----------
    # 密码一律存哈希，不存明文（对应原系统"明文存储"缺陷的修复）
    pwd = hash_password(DEV_PASSWORD)
    users = {
        "vendor": User(username="vendor_demo", password_hash=pwd, org_id=vendor.id),
        "spd_operator": User(username="spd_operator", password_hash=pwd, org_id=spd.id),
        "spd_admin": User(username="spd_admin", password_hash=pwd, org_id=spd.id),
        "hospital": User(username="hospital_demo", password_hash=pwd, org_id=hospital.id),
        "merchant": User(username="merchant_demo", password_hash=pwd, org_id=merchant.id),
    }
    db.add_all(users.values())
    db.flush()

    # ---------- 3. 仓库：归 SPD 所有 ----------
    warehouse = Warehouse(name="SPD 天津中心仓", owner_org_id=spd.id)
    db.add(warehouse)
    db.flush()

    # ---------- 4. 商品（SKU）：一个试剂、一个仪器 ----------
    reagent = Sku(
        sku_type=SkuType.REAGENT.value,
        code="R-001",
        name="示例化学发光试剂盒",
        model="CL-100",
        category="医疗",
        origin="国产",
        vendor_org_id=vendor.id,
    )
    instrument = Sku(
        sku_type=SkuType.INSTRUMENT.value,
        code="I-001",
        name="示例全自动发光仪",
        model="AN-2000",
        category="医疗",
        origin="进口",
        vendor_org_id=vendor.id,
    )
    db.add_all([reagent, instrument])
    db.flush()

    # ---------- 5. 发票口径：管理员统一配置，税率只有这一个来源 ----------
    profile = InvoiceProfile(
        spd_org_id=spd.id,
        name="增值税专用发票 13%",
        invoice_type=InvoiceType.SPECIAL_VAT.value,
        tax_rate=Decimal("13.00"),
        is_default=True,
        is_active=True,
    )
    db.add(profile)
    db.flush()

    # ---------- 5.1 医院归属：示例医院已审核通过归属本 SPD ----------
    # ★ 这一条以前是缺的：种子直接建了销售关联，却没建归属记录，
    #   等于绕过了"医院必须先归属才能定价"这条规则。
    #   结果就是：换个账号去建销售关联会被拒，而库里却已经有一条——
    #   数据和规则对不上，最难查的那种问题。
    binding = HospitalBinding(
        hospital_org_id=hospital.id,
        spd_org_id=spd.id,
        status=BindingStatus.APPROVED.value,
        remark="种子数据：示例医院已归属本 SPD",
        applied_by=users["hospital"].id,
        approved_by=users["spd_admin"].id,
    )
    db.add(binding)
    db.flush()

    # ---------- 6. 供应关联：SKU × 商家，约定进货价 ----------
    supply_rel = SupplyRelation(
        sku_id=reagent.id,
        merchant_org_id=merchant.id,
        vendor_org_id=vendor.id,
        base_price=Decimal("100.00"),
        discount_rate=Decimal("10.00"),
        lead_time_days=7,
        invoice_profile_id=profile.id,
        invoice_type=profile.invoice_type,
        tax_rate=profile.tax_rate,  # 税率来自口径，厂商不能自己填
        is_active=True,
    )
    db.add(supply_rel)
    db.flush()

    # ---------- 7. 销售关联：SKU × 医院，按收购价的倍数定价 ----------
    # 收购价 = 100 × (1 - 10%) = 90；倍数 1.6667 → 售价 150.00
    # spd_org_id 是**交易主体**，下单后锁定，不可自动变更（对应 Q2 缺陷修复）
    sales_rel = SalesRelation(
        sku_id=reagent.id,
        hospital_org_id=hospital.id,
        spd_org_id=spd.id,
        supply_relation_id=supply_rel.id,
        markup_rate=Decimal("1.6667"),
        sale_price=Decimal("150.00"),
        discount_rate=Decimal("0.00"),
        invoice_profile_id=profile.id,
        invoice_type=profile.invoice_type,
        tax_rate=profile.tax_rate,
        is_active=True,
    )
    db.add(sales_rel)
    db.flush()

    # ---------- 8. 供应订单：SPD 向商家采购 6 件（尚未入库） ----------
    supply_order = SupplyOrder(
        order_no="SO-20261217-001",
        spd_org_id=spd.id,
        merchant_org_id=merchant.id,
        fulfillment_status=OrderStatus.CONFIRMED.value,
        payment_status=PayStatus.UNPAID.value,
        total_amount=Decimal("600.00"),  # 6 件 × 100 元
        remark="种子数据：待入库",
    )
    db.add(supply_order)
    db.flush()

    supply_line = SupplyOrderLine(
        order_id=supply_order.id,
        sku_id=reagent.id,
        supply_relation_id=supply_rel.id,
        quantity=Decimal("6"),
        received_quantity=Decimal("0"),  # 还没入库
        unit_price=Decimal("100.00"),
        tax_rate=Decimal("13.00"),
    )
    db.add(supply_line)

    # ---------- 9. 销售订单：医院向 SPD 采购 4 件（尚未发货） ----------
    sales_order = SalesOrder(
        order_no="PO-20261217-001",
        hospital_org_id=hospital.id,
        spd_org_id=spd.id,
        fulfillment_status=OrderStatus.CONFIRMED.value,
        payment_status=PayStatus.UNPAID.value,
        total_amount=Decimal("600.00"),  # 4 件 × 150 元
        remark="种子数据：待发货",
    )
    db.add(sales_order)
    db.flush()

    sales_line = SalesOrderLine(
        order_id=sales_order.id,
        sku_id=reagent.id,
        sales_relation_id=sales_rel.id,
        quantity=Decimal("4"),
        shipped_quantity=Decimal("0"),  # 还没发货
        unit_price=Decimal("150.00"),
        tax_rate=Decimal("13.00"),
    )
    db.add(sales_line)

    db.commit()

    if quiet:
        return

    # ---------- 打印可用的账号和 id，方便你去 /docs 里填 ----------
    print("\n种子数据已写入。关键 id（后面调接口要用）：")
    print(f"  仓库 warehouse_id      = {warehouse.id}")
    print(f"  试剂 sku_id            = {reagent.id}")
    print(f"  仪器 sku_id            = {instrument.id}")
    print(f"  供应订单 order_id      = {supply_order.id}   订单行 line_id = {supply_line.id}")
    print(f"  销售订单 order_id      = {sales_order.id}   订单行 line_id = {sales_line.id}")
    print("\n测试账号（密码统一为 %s）：" % DEV_PASSWORD)
    for key, u in users.items():
        print(f"  {key:14s} 用户名 {u.username}")
    print("\n注意：SPD 账号登录时必须传 role 参数：")
    print('  spd_operator → role="operator"（下单/入库/发货）')
    print('  spd_admin    → role="admin"（审批/收款登记）')
    print("\n此时库存为 0（还没有任何流水）。去 /docs 里：")
    print("  1) 用 spd_operator 登录")
    print("  2) 调 /api/supply/receive 入库 6 件 → 库存变 6，可用 2（4 件被销售订单占用）")
    print("  3) 调 /api/sales/ship 发货 2 件      → 在库 4，可用 2（原系统这里会算成 0）")


def main() -> None:
    db = SessionLocal()
    try:
        if "--reset" in sys.argv:
            reset(db)
        elif already_seeded(db):
            print("数据库里已有数据，跳过。如需重来请用：python seed.py --reset")
            return
        seed(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()
