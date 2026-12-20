"""AEOS-ECO-004: usage reports, pricing versions and cost allocations."""

from alembic import op
import sqlalchemy as sa


revision = "0003_usage_pricing_settlement"
down_revision = "0002_execution_leases"
branch_labels = None
depends_on = None

ID = sa.String(length=255)
VERSION = sa.String(length=255)
TS = sa.TIMESTAMP(timezone=True)
AMOUNT = sa.Numeric(precision=38, scale=18, asdecimal=True)


def _fk(table: str, column: str, target: str, **kw: str) -> sa.ForeignKey:
    return sa.ForeignKey(f"{target}.id", name=f"fk_{table}_{column}_{target}", **kw)


def _trace() -> list[sa.Column[str]]:
    return [
        sa.Column("trace_actor_id", ID, nullable=False),
        sa.Column("trace_actor_type", sa.String(length=64), nullable=False),
        sa.Column("trace_actor_kind", sa.String(length=32), nullable=False),
        sa.Column("trace_correlation_id", ID, nullable=False),
        sa.Column("trace_idempotency_key", ID, nullable=False),
        sa.Column("trace_causation_id", ID),
    ]


def upgrade() -> None:
    t = "pricing_versions"
    op.create_table(
        t,
        sa.Column("id", ID, nullable=False),
        sa.Column(
            "organization_id",
            ID,
            _fk(t, "organization_id", "organizations"),
            nullable=False,
        ),
        sa.Column("version_subject", VERSION, nullable=False),
        sa.Column("version", VERSION, nullable=False),
        sa.Column(
            "resource_id", ID, _fk(t, "resource_id", "resources"), nullable=False
        ),
        sa.Column("resource_unit", sa.String(length=255), nullable=False),
        sa.Column("effective_from", TS, nullable=False),
        sa.Column("effective_until", TS),
        sa.PrimaryKeyConstraint("id", name=f"pk_{t}"),
    )
    t = "pricing_rates"
    op.create_table(
        t,
        sa.Column(
            "pricing_version_id",
            ID,
            _fk(t, "pricing_version_id", "pricing_versions", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("usage_unit", sa.String(length=255), nullable=False),
        sa.Column("price_per_unit", AMOUNT, nullable=False),
        sa.PrimaryKeyConstraint("pricing_version_id", "usage_unit", name=f"pk_{t}"),
        sa.CheckConstraint("price_per_unit >= 0", name=f"ck_{t}_nonnegative_price"),
    )
    t = "usage_reports"
    op.create_table(
        t,
        sa.Column("id", ID, nullable=False),
        sa.Column(
            "organization_id",
            ID,
            _fk(t, "organization_id", "organizations"),
            nullable=False,
        ),
        sa.Column(
            "node_attempt_id",
            ID,
            _fk(t, "node_attempt_id", "node_attempts"),
            nullable=False,
        ),
        sa.Column("reported_at", TS, nullable=False),
        sa.Column("provider_reference", sa.String(length=1000)),
        *_trace(),
        sa.PrimaryKeyConstraint("id", name=f"pk_{t}"),
        sa.UniqueConstraint("node_attempt_id", name=f"uq_{t}_node_attempt_id"),
    )
    t = "usage_items"
    op.create_table(
        t,
        sa.Column(
            "usage_report_id",
            ID,
            _fk(t, "usage_report_id", "usage_reports", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("quantity", AMOUNT, nullable=False),
        sa.Column("unit", sa.String(length=255), nullable=False),
        sa.PrimaryKeyConstraint("usage_report_id", "ordinal", name=f"pk_{t}"),
        sa.CheckConstraint("quantity >= 0", name=f"ck_{t}_nonnegative_quantity"),
    )
    t = "cost_allocations"
    op.create_table(
        t,
        sa.Column("id", ID, nullable=False),
        sa.Column(
            "organization_id",
            ID,
            _fk(t, "organization_id", "organizations"),
            nullable=False,
        ),
        sa.Column(
            "usage_report_id",
            ID,
            _fk(t, "usage_report_id", "usage_reports"),
            nullable=False,
        ),
        sa.Column(
            "pricing_version_id",
            ID,
            _fk(t, "pricing_version_id", "pricing_versions"),
            nullable=False,
        ),
        sa.Column(
            "reservation_id",
            ID,
            _fk(t, "reservation_id", "reservations"),
            nullable=False,
        ),
        sa.Column("budget_id", ID, _fk(t, "budget_id", "budgets"), nullable=False),
        sa.Column(
            "resource_id", ID, _fk(t, "resource_id", "resources"), nullable=False
        ),
        sa.Column("amount", AMOUNT, nullable=False),
        sa.Column("unit", sa.String(length=255), nullable=False),
        sa.Column(
            "economic_transaction_id",
            ID,
            sa.ForeignKey(
                "economic_transactions.id", name="fk_cost_allocations_transaction"
            ),
        ),
        sa.Column("allocated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=f"pk_{t}"),
        sa.UniqueConstraint("usage_report_id", name=f"uq_{t}_usage_report_id"),
        sa.UniqueConstraint("reservation_id", name=f"uq_{t}_reservation_id"),
        sa.CheckConstraint("amount >= 0", name=f"ck_{t}_nonnegative_amount"),
    )


def downgrade() -> None:
    for table in (
        "cost_allocations",
        "usage_items",
        "usage_reports",
        "pricing_rates",
        "pricing_versions",
    ):
        op.drop_table(table)
