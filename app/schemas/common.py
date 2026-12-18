"""
通用响应结构：分页。

★ 泛型（Generic）是什么？
------------------------
列表接口有十几种，返回的"每一条"类型各不相同（商品、订单、需求单……），
但外层结构一模一样：items + total + page + size。

如果每种都写一遍，就是十几个几乎相同的类；用泛型可以只写一次：

    Page[SkuResponse]      商品分页
    Page[OrderResponse]    订单分页

`Page` 里的 T 就是"占位符"，用的时候再填具体类型。
"""

from typing import Generic, TypeVar

from pydantic import BaseModel

from app.infra.pagination import Page as RawPage

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    """分页响应。"""

    items: list[T]
    total: int
    page: int
    size: int


def build_page(raw: RawPage, model: type[T]) -> Page[T]:
    """把服务层返回的分页对象，转成接口层的分页响应。

    为什么要转换？
    --------------
    服务层返回的是数据库对象（SQLAlchemy 模型），直接丢给前端会暴露内部字段，
    而且日期、Decimal 这些类型 JSON 不认识。
    所以统一在这里转成 Pydantic 模型——它负责"对外长什么样"，
    数据库模型负责"对内怎么存"。两者分开，改表结构才不会连带改接口。
    """
    return Page[T](
        items=[model.model_validate(item) for item in raw.items],  # type: ignore[attr-defined]
        total=raw.total,
        page=raw.page,
        size=raw.size,
    )
