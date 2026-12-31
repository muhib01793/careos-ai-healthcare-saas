"""Add organization-scoped patient appointments."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0008_appointments"
down_revision: Union[str, None] = "0007_care_plans_tasks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "appointments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), server_default="30", nullable=False),
        sa.Column("reason", sa.String(length=200), server_default="", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="scheduled", nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("duration_minutes >= 5 AND duration_minutes <= 240", name="ck_appointments_duration_minutes"),
        sa.CheckConstraint("status IN ('requested', 'scheduled', 'cancelled', 'completed', 'no_show')", name="ck_appointments_status"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_appointments_org_patient_scheduled", "appointments",
        ["organization_id", "patient_id", "scheduled_at"],
    )
    op.create_index(
        "ix_appointments_org_scheduled_status", "appointments",
        ["organization_id", "scheduled_at", "status"],
    )


def downgrade() -> None:
    appointment_count = op.get_bind().execute(sa.text("SELECT count(*) FROM appointments")).scalar_one()
    if appointment_count:
        raise RuntimeError("Refusing to downgrade 0008_appointments while appointment records exist")
    op.drop_index("ix_appointments_org_scheduled_status", table_name="appointments")
    op.drop_index("ix_appointments_org_patient_scheduled", table_name="appointments")
    op.drop_table("appointments")
