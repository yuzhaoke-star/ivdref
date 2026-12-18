"""
开户与归属模型 —— 医院归属 SPD 的申请-审核状态机。

对应 Q1（归属流程缺失）：
    "医院归属哪个 SPD"常常是**人工直接改数据库**定的，没有流程、没有留痕。
    医院换个 SPD 归属，没人知道是谁改的、什么时候改的、为什么改。

本模块的做法：把归属做成一张**申请单**。
    医院提交申请 → SPD 管理员审核 → 通过后归属生效
每一步都有状态、有操作人、有时间，全部可追溯。

★ 注意 __table_args__ 里那个"部分唯一索引"：
    一家医院只能有一个**已通过**的归属，但可以有任意多条待审/被拒的记录。
    普通唯一索引做不到"只对某一种状态唯一"，PostgreSQL 的部分索引可以。
    这也是我们当初选 PostgreSQL 而不是 MySQL 的理由之一。
"""

from enum import Enum

from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class BindingStatus(str, Enum):
    """归属申请的状态。"""

    PENDING = "pending"  # 待审核
    APPROVED = "approved"  # 已通过：归属生效
    REJECTED = "rejected"  # 已拒绝


class HospitalBinding(Base, TimestampMixin):
    """医院归属 SPD 的申请单。"""

    __tablename__ = "hospital_bindings"

    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )
    spd_org_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(20), default=BindingStatus.PENDING.value, nullable=False
    )

    remark: Mapped[str] = mapped_column(Text, default="")  # 申请说明
    reject_reason: Mapped[str] = mapped_column(Text, default="")  # 拒绝原因

    applied_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    __table_args__ = (
        # 部分唯一索引：同一家医院在 status='approved' 的记录只能有一条。
        # pending / rejected 的记录不受限制——历史申请要留痕，不能删。
        Index(
            "uq_hospital_binding_approved",
            "hospital_org_id",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
    )
