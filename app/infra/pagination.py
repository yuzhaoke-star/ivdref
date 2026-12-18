"""
分页工具。

为什么需要它？
--------------
列表接口不能一次把几万条数据全返回给前端——网络会堵、页面会卡。
标准做法是**分页**：每次只返回一页，前端点"下一页"再取。

分页有两个必须返回的数字：
    total  一共多少条（前端要靠它算"共几页"）
    page/size  当前第几页、每页几条

这里把"取总数 + 取当前页"封装成一个函数，所有列表接口统一调用，
就不会出现"有的接口忘了返回 total"这种不一致。
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

DEFAULT_SIZE = 20
MAX_SIZE = 100  # 上限：防止有人传 size=100000 把库拖死


@dataclass(frozen=True)
class Page:
    """一页数据。"""

    items: list[Any]
    total: int
    page: int
    size: int


def paginate(
    db: Session,
    stmt: Select,
    page: int = 1,
    size: int = DEFAULT_SIZE,
) -> Page:
    """对一条查询语句做分页。

    参数 stmt 是"查什么"（还没加 limit/offset 的完整语句）。
    这里做两件事：
        1. 把语句包成子查询，数出总条数
        2. 加 limit（每页几条）和 offset（跳过前几条）取当前页
    """
    # 防御：页码和每页条数都不允许是离谱的值
    page = max(1, page)
    size = min(max(1, size), MAX_SIZE)

    # 数总数：把原语句包成子查询再 count。
    # order_by(None) 是去掉排序——排序对数总数没意义，还拖慢速度。
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = db.scalar(count_stmt) or 0

    # 取当前页：offset = 前面跳过几条
    rows = db.scalars(stmt.limit(size).offset((page - 1) * size)).all()

    return Page(items=list(rows), total=total, page=page, size=size)
