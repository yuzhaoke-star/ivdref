"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

# revision identifiers, used by Alembic.
revision: str = ${repr(up_revision)}
down_revision: str | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """升级：把数据库改到新版本。"""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """降级：撤销这次改动。

    每个迁移都必须能撤销，否则出问题回滚不了。
    """
    ${downgrades if downgrades else "pass"}
