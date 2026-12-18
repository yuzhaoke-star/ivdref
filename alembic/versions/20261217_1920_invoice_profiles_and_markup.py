"""invoice profiles, markup pricing, relation deactivation

Revision ID: b7d31c5a94e2
Revises: 366ad5a67af4
Create Date: 2026-12-17 19:20:00.000000

这次迁移做三件事：
    1. 新建 invoice_profiles 表 —— 税率和发票类型改为由 SPD 管理员统一配置
    2. sales_relations 增加 markup_rate —— 售价改为"收购价 × 倍数"
    3. 两条关联都增加 is_active —— 支持停用（软删除）

★ 迁移不只是"改表结构"，还要**回填老数据**。
  如果只加列不填值，老的销售关联倍数会全是默认的 1.0000，
  一改供应价，售价就全被重算成收购价——历史数据直接被改坏。
  所以这里用现有售价反算倍数，保证迁移前后价格一致。
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d31c5a94e2'
down_revision: str | None = '366ad5a67af4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ---------- 1. 发票口径表 ----------
    op.create_table(
        'invoice_profiles',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('spd_org_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('invoice_type', sa.String(length=30), nullable=False),
        sa.Column('tax_rate', sa.Numeric(precision=6, scale=2), nullable=False, server_default='0'),
        sa.Column('is_default', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['spd_org_id'], ['organizations.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(
        op.f('ix_invoice_profiles_spd_org_id'), 'invoice_profiles', ['spd_org_id'], unique=False
    )
    # 同一个 SPD 只能有一条"启用中的默认口径"——部分唯一索引
    op.create_index(
        'uq_invoice_profile_default',
        'invoice_profiles',
        ['spd_org_id'],
        unique=True,
        postgresql_where=sa.text("is_default = true AND is_active = true"),
    )

    # ---------- 2. 供应关联：发票口径 + 停用 ----------
    op.add_column('supply_relations', sa.Column('invoice_profile_id', sa.Integer(), nullable=True))
    op.add_column('supply_relations', sa.Column('invoice_type', sa.String(length=30), nullable=False, server_default=''))
    op.add_column('supply_relations', sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')))
    op.create_foreign_key(
        'fk_supply_relations_invoice_profile',
        'supply_relations',
        'invoice_profiles',
        ['invoice_profile_id'],
        ['id'],
    )

    # ---------- 3. 销售关联：倍数 + 发票口径 + 停用 ----------
    op.add_column('sales_relations', sa.Column('markup_rate', sa.Numeric(precision=10, scale=4), nullable=False, server_default='1.0000'))
    op.add_column('sales_relations', sa.Column('invoice_profile_id', sa.Integer(), nullable=True))
    op.add_column('sales_relations', sa.Column('invoice_type', sa.String(length=30), nullable=False, server_default=''))
    op.add_column('sales_relations', sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')))
    op.create_foreign_key(
        'fk_sales_relations_invoice_profile',
        'sales_relations',
        'invoice_profiles',
        ['invoice_profile_id'],
        ['id'],
    )

    # ---------- 4. 回填老数据 ----------
    conn = op.get_bind()

    # 4.1 给每个 SPD 建一条默认口径（专票 13%）。
    #     老关联上的税率保持原值不动——历史单据不能因为这次改造而变。
    conn.execute(sa.text("""
        INSERT INTO invoice_profiles
            (spd_org_id, name, invoice_type, tax_rate, is_default, is_active)
        SELECT id, '增值税专用发票 13%', 'special_vat', 13.00, true, true
        FROM organizations
        WHERE org_type = 'spd'
    """))

    # 4.2 把老关联挂到本 SPD 的默认口径上（只挂 id 和发票类型，税率不动）
    conn.execute(sa.text("""
        UPDATE supply_relations sr
        SET invoice_profile_id = ip.id,
            invoice_type = ip.invoice_type
        FROM invoice_profiles ip
        WHERE ip.spd_org_id = (SELECT MIN(id) FROM organizations WHERE org_type = 'spd')
          AND sr.invoice_profile_id IS NULL
    """))
    conn.execute(sa.text("""
        UPDATE sales_relations sl
        SET invoice_profile_id = ip.id,
            invoice_type = ip.invoice_type
        FROM invoice_profiles ip
        WHERE ip.spd_org_id = sl.spd_org_id
          AND sl.invoice_profile_id IS NULL
    """))

    # 4.3 用现有售价反算倍数：倍数 = 售价 / 收购价
    #     收购价 = 基准价 × (100 - 扣率) / 100
    #     分母为 0 的（基准价或扣率异常）保持默认 1.0000，不去动它。
    conn.execute(sa.text("""
        UPDATE sales_relations sl
        SET markup_rate = ROUND(
            sl.sale_price / (sup.base_price * (100 - sup.discount_rate) / 100), 4
        )
        FROM supply_relations sup
        WHERE sup.id = sl.supply_relation_id
          AND (sup.base_price * (100 - sup.discount_rate)) > 0
    """))


def downgrade() -> None:
    """撤销这次改动。注意顺序：先删外键和列，再删被引用的表。"""
    op.drop_constraint('fk_sales_relations_invoice_profile', 'sales_relations', type_='foreignkey')
    op.drop_constraint('fk_supply_relations_invoice_profile', 'supply_relations', type_='foreignkey')

    op.drop_column('sales_relations', 'is_active')
    op.drop_column('sales_relations', 'invoice_type')
    op.drop_column('sales_relations', 'invoice_profile_id')
    op.drop_column('sales_relations', 'markup_rate')

    op.drop_column('supply_relations', 'is_active')
    op.drop_column('supply_relations', 'invoice_type')
    op.drop_column('supply_relations', 'invoice_profile_id')

    op.drop_index('uq_invoice_profile_default', table_name='invoice_profiles', postgresql_where=sa.text("is_default = true AND is_active = true"))
    op.drop_index(op.f('ix_invoice_profiles_spd_org_id'), table_name='invoice_profiles')
    op.drop_table('invoice_profiles')
