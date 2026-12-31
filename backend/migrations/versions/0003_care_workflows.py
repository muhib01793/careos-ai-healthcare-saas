"""Add simulated RPM, voice, knowledge, patient portal, billing and EHR workflows."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_care_workflows"
down_revision: Union[str, None] = "0002_tenancy_ops"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table("devices",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("patient_id", uuid, nullable=False), sa.Column("device_key", sa.String(100), nullable=False),
        sa.Column("device_type", sa.String(40), nullable=False), sa.Column("status", sa.String(24), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("organization_id", "device_key", name="uq_device_org_key"))
    op.create_index("ix_devices_organization_id", "devices", ["organization_id"])
    op.create_index("ix_devices_patient_id", "devices", ["patient_id"])
    op.create_table("rpm_thresholds",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("kind", sa.String(40), nullable=False), sa.Column("operator", sa.String(4), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False), sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("organization_id", "kind", name="uq_threshold_org_kind"))
    op.create_index("ix_rpm_thresholds_organization_id", "rpm_thresholds", ["organization_id"])
    op.create_table("rpm_alerts",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("patient_id", uuid, nullable=False), sa.Column("observation_id", uuid, nullable=False),
        sa.Column("title", sa.String(160), nullable=False), sa.Column("status", sa.String(20), nullable=False),
        sa.Column("triggered_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["observation_id"], ["observations.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_rpm_alerts_organization_id", "rpm_alerts", ["organization_id"])
    op.create_index("ix_rpm_alerts_patient_id", "rpm_alerts", ["patient_id"])
    op.create_table("voice_sessions",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("patient_id", uuid, nullable=True), sa.Column("purpose", sa.String(40), nullable=False),
        sa.Column("status", sa.String(24), nullable=False), sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="SET NULL"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_voice_sessions_organization_id", "voice_sessions", ["organization_id"])
    op.create_index("ix_voice_sessions_patient_id", "voice_sessions", ["patient_id"])
    op.create_table("knowledge_documents",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_label", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_knowledge_documents_organization_id", "knowledge_documents", ["organization_id"])
    op.create_table("portal_access",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("patient_id", uuid, nullable=False), sa.Column("user_id", uuid, nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("patient_id", name="uq_portal_patient"), sa.UniqueConstraint("user_id", name="uq_portal_user"))
    op.create_index("ix_portal_access_organization_id", "portal_access", ["organization_id"])
    op.create_table("billing_entries",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("description", sa.String(200), nullable=False), sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("period", sa.String(7), nullable=False), sa.Column("status", sa.String(20), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_billing_entries_organization_id", "billing_entries", ["organization_id"])
    op.create_table("ehr_mappings",
        sa.Column("id", uuid, nullable=False), sa.Column("organization_id", uuid, nullable=False),
        sa.Column("resource_type", sa.String(40), nullable=False), sa.Column("local_id", sa.String(100), nullable=False),
        sa.Column("external_id", sa.String(120), nullable=True), sa.Column("status", sa.String(24), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "resource_type", "local_id", name="uq_ehr_local_resource"))
    op.create_index("ix_ehr_mappings_organization_id", "ehr_mappings", ["organization_id"])


def downgrade() -> None:
    for table in ("ehr_mappings", "billing_entries", "portal_access", "knowledge_documents", "voice_sessions", "rpm_alerts", "rpm_thresholds", "devices"):
        op.drop_table(table)
