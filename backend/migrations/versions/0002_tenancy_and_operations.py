"""Add organizations, memberships, synthetic patients, RPM and integration registry."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_tenancy_ops"
down_revision: Union[str, None] = "0001_users"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table("organizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(160), nullable=False), sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("slug"))
    op.create_index("ix_organizations_slug", "organizations", ["slug"], unique=True)
    # Preserve access for accounts created before tenancy was introduced.
    op.execute("INSERT INTO organizations (id, name, slug) SELECT id, 'Personal Workspace', 'workspace-' || replace(id::text, '-', '') FROM users")
    op.create_table("memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_memberships_organization_id", "memberships", ["organization_id"])
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])
    op.execute("INSERT INTO memberships (id, organization_id, user_id, role) SELECT gen_random_uuid(), id, id, 'admin' FROM organizations")
    op.create_table("patients",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.String(80), nullable=False), sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False), sa.Column("birth_year", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(24), nullable=False), sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("organization_id", "external_id", name="uq_patient_org_external_id"))
    op.create_index("ix_patients_organization_id", "patients", ["organization_id"])
    op.create_table("observations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("value", sa.Float(), nullable=False), sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("source", sa.String(40), nullable=False), sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_observations_organization_id", "observations", ["organization_id"])
    op.create_index("ix_observations_patient_id", "observations", ["patient_id"])
    op.create_table("integration_connections",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(32), nullable=False), sa.Column("provider", sa.String(80), nullable=False),
        sa.Column("status", sa.String(24), nullable=False), sa.Column("details", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_integration_connections_organization_id", "integration_connections", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_integration_connections_organization_id", table_name="integration_connections")
    op.drop_table("integration_connections")
    op.drop_index("ix_observations_patient_id", table_name="observations")
    op.drop_index("ix_observations_organization_id", table_name="observations")
    op.drop_table("observations")
    op.drop_index("ix_patients_organization_id", table_name="patients")
    op.drop_table("patients")
    op.drop_index("ix_memberships_user_id", table_name="memberships")
    op.drop_index("ix_memberships_organization_id", table_name="memberships")
    op.drop_table("memberships")
    op.drop_index("ix_organizations_slug", table_name="organizations")
    op.drop_table("organizations")
