"""
库存服务 —— 领域引擎与数据库之间的桥。

这个文件的唯一职责：把数据库里的流水和订单行取出来，
交给 domain/stock_engine.py 计算，再把结果返回。

**关键约束：本文件里不允许出现任何库存计算公式。**
所有计算都在 stock_engine 里。这里只做"取数"和"调用"。
"""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.stock_engine import (
    DIRECTION,
    LedgerEntry,
    MovementType,
    Reservation,
    StockSnapshot,
    snapshot,
)
from app.models.inventory import StockLedger
from app.models.order import SalesOrderLine


def _load_ledger_entries(db: Session, sku_id: int, warehouse_id: int) -> list[LedgerEntry]:
    """从数据库取出流水，转成领域对象。

    "领域对象"（LedgerEntry）是纯 Python 数据类，不依赖数据库。
    这样领域层的计算逻辑可以脱离数据库单独测试。
    """
    rows = db.scalars(
        select(StockLedger).where(
            StockLedger.sku_id == sku_id,
            StockLedger.warehouse_id == warehouse_id,
        )
    ).all()

    return [
        LedgerEntry(
            sku_id=r.sku_id,
            movement_type=MovementType(r.movement_type),
            quantity=r.quantity,
            ref_type=r.ref_type,
            ref_id=r.ref_id,
            operator_id=r.operator_id,
            reason=r.reason,
        )
        for r in rows
    ]


def _load_reservations(db: Session, sku_id: int) -> list[Reservation]:
    """取出该 SKU 的所有销售订单行（库存占用来源）。"""
    rows = db.scalars(
        select(SalesOrderLine).where(
            SalesOrderLine.sku_id == sku_id,
            SalesOrderLine.is_cancelled.is_(False),
        )
    ).all()

    return [
        Reservation(
            sku_id=r.sku_id,
            quantity=r.quantity,
            shipped_quantity=r.shipped_quantity,
            cancelled=r.is_cancelled,
        )
        for r in rows
    ]


def get_snapshot(db: Session, sku_id: int, warehouse_id: int) -> StockSnapshot:
    """获取库存快照。全项目唯一入口。

    其他服务想查库存，只能调这个函数——不允许自己写 SQL 算。
    """
    entries = _load_ledger_entries(db, sku_id, warehouse_id)
    reservations = _load_reservations(db, sku_id)
    return snapshot(entries, reservations, sku_id)


def _load_ledger_entries_all_warehouses(db: Session, sku_id: int) -> list[LedgerEntry]:
    """取出该 SKU 在**所有仓库**的流水。"""
    rows = db.scalars(select(StockLedger).where(StockLedger.sku_id == sku_id)).all()

    return [
        LedgerEntry(
            sku_id=r.sku_id,
            movement_type=MovementType(r.movement_type),
            quantity=r.quantity,
            ref_type=r.ref_type,
            ref_id=r.ref_id,
            operator_id=r.operator_id,
            reason=r.reason,
        )
        for r in rows
    ]


def get_sku_snapshot(db: Session, sku_id: int) -> StockSnapshot:
    """跨仓库的 SKU 级快照。

    为什么需要它？
    --------------
    下单时我们并不知道货会从哪个仓库发，但"能不能满足这笔订单"必须看全局：
        实物库存 = 所有仓库的流水合计
        占用     = 所有未取消销售订单行的未发货量（本来就是 SKU 级的）

    注意：公式仍然只有 stock_engine.snapshot 一个，只是喂给它的流水范围不同。
    **这正是"单一事实来源"的好处**——同一套公式，换个取数范围就能回答新问题，
    而不需要再写一套新算法（这正是原系统出 bug 的方式）。
    """
    entries = _load_ledger_entries_all_warehouses(db, sku_id)
    reservations = _load_reservations(db, sku_id)
    return snapshot(entries, reservations, sku_id)


def list_ledger(
    db: Session,
    sku_id: int,
    warehouse_id: int | None = None,
    limit: int = 100,
) -> list[tuple[StockLedger, Decimal]]:
    """列出库存流水（新的在前），附带按引擎方向算好的带符号数量。

    为什么返回 (流水, 带符号数量) 而不是只返回流水？
    --------------------------------------------
    流水表里 quantity 存的是**正数**，方向由 movement_type 决定。
    如果让前端自己判断方向，就等于把"哪个类型是加、哪个是减"这条规则
    复制到了前端——将来新增流水类型，两边就会不一致。

    这里统一用 stock_engine.DIRECTION 算，前端只负责显示。
    """
    stmt = select(StockLedger).where(StockLedger.sku_id == sku_id)
    if warehouse_id is not None:
        stmt = stmt.where(StockLedger.warehouse_id == warehouse_id)
    stmt = stmt.order_by(StockLedger.id.desc()).limit(limit)

    rows = db.scalars(stmt).all()
    return [
        (row, row.quantity * Decimal(DIRECTION[MovementType(row.movement_type)]))
        for row in rows
    ]


def append_ledger(
    db: Session,
    sku_id: int,
    warehouse_id: int,
    movement_type: MovementType,
    quantity: Decimal,
    ref_type: str,
    ref_id: int,
    operator_id: int,
    reason: str = "",
) -> StockLedger:
    """追加一条库存流水。

    这是**唯一**能改变库存的地方。只有 INSERT，没有 UPDATE/DELETE。
    """
    row = StockLedger(
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        movement_type=movement_type.value,
        quantity=quantity,
        ref_type=ref_type,
        ref_id=ref_id,
        operator_id=operator_id,
        reason=reason,
    )
    db.add(row)
    return row
