"""AEOS-RUN-002: execution leases for node attempts."""

from alembic import op
import sqlalchemy as sa


revision = "0002_execution_leases"
down_revision = "0001_initial_persistence"
branch_labels = None
depends_on = None

ID = sa.String(length=255)
TS = sa.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "execution_leases",
        sa.Column("id", ID, nullable=False),
        sa.Column(
            "node_attempt_id",
            ID,
            sa.ForeignKey(
                "node_attempts.id",
                name="fk_execution_leases_node_attempt_id_node_attempts",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column("owner", sa.String(length=255), nullable=False),
        sa.Column("acquired_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("released_at", TS),
        sa.PrimaryKeyConstraint("id", name="pk_execution_leases"),
        sa.UniqueConstraint(
            "node_attempt_id", name="uq_execution_leases_node_attempt_id"
        ),
        sa.CheckConstraint(
            "expires_at > acquired_at",
            name="ck_execution_leases_positive_duration",
        ),
    )


def downgrade() -> None:
    op.drop_table("execution_leases")
