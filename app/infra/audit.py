"""
审计日志 —— 谁在什么时候做了什么。

为什么需要？
------------
逆向操作（冲销、退货、盘点）会改变已发生的账务。如果没有审计，
出了问题永远查不清是谁改的、为什么改。

不少项目没有统一的审计机制，逆向流程更是完全没有。
"""

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.models.base import Base


class AuditLog(Base):
    """审计日志表。只有 INSERT。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(60), index=True, nullable=False)
    resource_type: Mapped[str] = mapped_column(String(60), nullable=False)
    resource_id: Mapped[int] = mapped_column(nullable=False)
    detail: Mapped[str] = mapped_column(Text, default="")  # JSON 字符串
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def write_audit(
    db: Session,
    actor_id: int,
    action: str,
    resource_type: str,
    resource_id: int,
    detail: dict[str, Any] | None = None,
) -> None:
    """写一条审计记录。

    注意这里只 db.add，不 commit——提交事务的权力交给调用方（服务层），
    这样审计和业务操作在同一个事务里，要么都成功要么都回滚。
    """
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            detail=json.dumps(detail or {}, ensure_ascii=False, default=str),
        )
    )
