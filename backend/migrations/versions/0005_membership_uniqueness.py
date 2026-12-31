"""Enforce one membership per user and organization."""
from typing import Sequence, Union

from alembic import op

revision: str = "0005_membership_unique"
down_revision: Union[str, None] = "0004_audit_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint("uq_membership_org_user", "memberships", ["organization_id", "user_id"])


def downgrade() -> None:
    op.drop_constraint("uq_membership_org_user", "memberships", type_="unique")
