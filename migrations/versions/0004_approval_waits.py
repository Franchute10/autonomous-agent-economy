"""AEOS-RUN-003: approval rules, wait conditions and the durable inbox."""

from alembic import op
import sqlalchemy as sa


revision = "0004_approval_waits"
down_revision = "0003_usage_pricing_settlement"
branch_labels = None
depends_on = None

ID = sa.String(length=255)
TS = sa.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "approval_rules",
        sa.Column(
            "organization_id",
            ID,
            sa.ForeignKey(
                "organizations.id",
                name="fk_approval_rules_organization_id_organizations",
            ),
            nullable=False,
        ),
        sa.Column("capability", sa.String(length=255), nullable=False),
        sa.Column(
            "required_role_id",
            ID,
            sa.ForeignKey("roles.id", name="fk_approval_rules_required_role_id_roles"),
            nullable=False,
        ),
        sa.Column("policy_subject", sa.String(length=255), nullable=False),
        sa.Column("policy_version", sa.String(length=255), nullable=False),
        sa.Column("approval_ttl", sa.Interval(), nullable=False),
        sa.PrimaryKeyConstraint(
            "organization_id",
            "capability",
            "required_role_id",
            name="pk_approval_rules",
        ),
        sa.CheckConstraint(
            "approval_ttl > interval '0'", name="ck_approval_rules_positive_ttl"
        ),
    )
    op.create_table(
        "wait_conditions",
        sa.Column("id", ID, nullable=False),
        sa.Column(
            "workflow_run_id",
            ID,
            sa.ForeignKey(
                "workflow_runs.id",
                name="fk_wait_conditions_workflow_run_id_workflow_runs",
            ),
            nullable=False,
        ),
        sa.Column(
            "node_run_id",
            ID,
            sa.ForeignKey(
                "node_runs.id", name="fk_wait_conditions_node_run_id_node_runs"
            ),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("correlation_key", sa.String(length=255), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("deadline", TS),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("closed_at", TS),
        sa.Column("resolution", sa.String(length=4000)),
        sa.PrimaryKeyConstraint("id", name="pk_wait_conditions"),
        sa.UniqueConstraint(
            "correlation_key", name="uq_wait_conditions_correlation_key"
        ),
        sa.CheckConstraint(
            "(state = 'active') = (closed_at IS NULL)",
            name="ck_wait_conditions_closed_when_not_active",
        ),
    )
    op.create_table(
        "inbox_events",
        sa.Column("event_id", sa.String(length=255), nullable=False),
        sa.Column("correlation_key", sa.String(length=255), nullable=False),
        sa.Column("received_at", TS, nullable=False),
        sa.Column("disposition", sa.String(length=32), nullable=False),
        sa.PrimaryKeyConstraint("event_id", name="pk_inbox_events"),
    )


def downgrade() -> None:
    for table in ("inbox_events", "wait_conditions", "approval_rules"):
        op.drop_table(table)
