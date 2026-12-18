"""
数据模型基类 —— 所有表都继承它。

SQLAlchemy 是什么？
-------------------
SQLAlchemy 是 Python 里最常用的 ORM（对象关系映射）库。
它的作用是：让你用 Python 类来操作数据库表，而不用手写 SQL。

比如：
    不用 ORM：  cursor.execute("SELECT * FROM sku WHERE id = 1")
    用 ORM：    session.get(Sku, 1)

好处是类型安全、可读性好、换数据库不用改业务代码。
"""

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """所有模型的基类。

    DeclarativeBase 是 SQLAlchemy 2.0 的写法（老版本是 declarative_base()）。
    继承它之后，子类里的每个 Mapped 字段都会被自动映射成数据库的一列。
    """

    pass


class TimestampMixin:
    """时间戳字段混入。

    混入（Mixin）是一种复用方式：多个表都需要"创建时间/更新时间"，
    就把它们定义一次，各表继承即可，不用重复写。
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),  # 由数据库生成当前时间
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),  # 每次 UPDATE 自动刷新
        nullable=False,
    )
