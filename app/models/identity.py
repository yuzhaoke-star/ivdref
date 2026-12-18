"""
组织与用户模型。

对应业务中的四类角色：厂商、SPD、医院、商家。
这里把它们统一成"组织（Organization）"加"用户（User）"两层，
而不是四张用户表——这样权限和归属逻辑只有一套。
"""

from enum import Enum

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class OrgType(str, Enum):
    """组织类型。"""

    VENDOR = "vendor"  # 厂商：生产试剂/仪器的厂家
    SPD = "spd"  # SPD：区域供应链服务商，平台实际运营方
    HOSPITAL = "hospital"  # 医院：采购方
    MERCHANT = "merchant"  # 商家：供货渠道商


class Organization(Base, TimestampMixin):
    """组织。

    按角色分成 vendor_users / hospital_users / region_admins / merchant 四张表是常见做法，
    字段各不相同。这里抽象成一张表 + org_type 区分，逻辑统一。
    """

    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_type: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    region_code: Mapped[str] = mapped_column(String(40), default="", index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    users: Mapped[list["User"]] = relationship(back_populates="organization")


class User(Base, TimestampMixin):
    """用户。

    注意 password_hash 字段——有的旧系统把商家密码**明文存储、明文比对**，
    这里只存哈希值，登录时比对哈希。任何人拿到数据库也看不到原始密码。
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    organization: Mapped["Organization"] = relationship(back_populates="users")
