"""RUN-002 against real PostgreSQL: atomicity, idempotency and races."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from os import environ
from pathlib import Path
import threading

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import Table, create_engine, func, select
from sqlalchemy.engine import Engine

from aeos.core import (
    ActorKind,
    ActorRef,
    BudgetId,
    CorrelationId,
    EdgeDefinitionId,
    IdempotencyKey,
    NodeAttemptId,
    PricingVersionId,
    ResourceAccountId,
    NodeDefinitionId,
    NodeRunId,
    OrganizationId,
    PermissionGrantId,
    ResourceId,
    ResourceQuantity,
    ResourceUnit,
    TraceContext,
    VersionRef,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.economics.domain import Budget, BudgetLimit, Resource
from aeos.economics.domain.account import ResourceAccount, ResourceAccountType
from aeos.economics.domain.settlement import PricingRate, PricingVersion
from aeos.governance.domain import (
    PermissionCapability,
    PermissionGrant,
    PermissionScope,
)
from aeos.infrastructure.persistence import schema
from aeos.infrastructure.persistence.uow import SqlAlchemyUnitOfWork
from aeos.infrastructure.runtime import SqlAlchemyAttemptStore
from aeos.organization.domain import Organization, OrganizationStatus
from aeos.runtime import (
    AttemptCompletion,
    AttemptCompletionOutcome,
    AttemptStartOutcome,
    CompleteNodeAttempt,
    ExecutionOutcome,
    StartNodeAttempt,
    complete_node_attempt,
    start_node_attempt,
)
from aeos.workflows import (
    EdgeDefinition,
    NodeDefinition,
    NodeKind,
    NodeRun,
    NodeRunStatus,
    WorkflowDefinition,
    WorkflowRun,
    WorkflowRunStatus,
)

ROOT = Path(__file__).resolve().parents[3]
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
ORG = OrganizationId("org-run002")
AGENT = ActorRef(OrganizationId("agent-run002"), ActorKind.AGENT)
CAP = PermissionCapability("node.execute")
BUDGET = BudgetId("budget-run002")
CREDITS = ResourceId("credits-run002")
RUN = WorkflowRunId("wr-run002")


def _truncate(engine: Engine) -> None:
    names = ", ".join(table.name for table in schema.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.exec_driver_sql(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE")


@pytest.fixture()
def engine() -> Iterator[Engine]:
    dsn = environ.get("AEOS_DATABASE_URL") or environ.get("DATABASE_URL")
    if not dsn:
        pytest.skip("AEOS_DATABASE_URL/DATABASE_URL is required for PostgreSQL tests")
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", dsn.replace("%", "%%"))
    command.upgrade(config, "head")
    db = create_engine(dsn)
    _truncate(db)
    try:
        yield db
    finally:
        _truncate(db)
        db.dispose()


def trace(key: str) -> TraceContext:
    return TraceContext(AGENT, CorrelationId("corr"), IdempotencyKey(key))


def seed(engine: Engine, limit: str = "10", granted: bool = True) -> None:
    a, b = NodeDefinitionId("a"), NodeDefinitionId("b")
    definition = WorkflowDefinition(
        WorkflowDefinitionId("wd-run002"),
        ORG,
        VersionRef("workflow", "1"),
        "two-step",
        (
            NodeDefinition(a, "a", NodeKind.ACTION),
            NodeDefinition(b, "b", NodeKind.END),
        ),
        (EdgeDefinition(EdgeDefinitionId("e1"), a, b),),
        (a,),
    )
    with SqlAlchemyUnitOfWork(engine) as uow:
        uow.organizations.add(Organization(ORG, "RUN-002", OrganizationStatus.ACTIVE))
        uow.resources.add(
            Resource(CREDITS, ORG, "Credits", ResourceUnit("credit"), "test credits")
        )
        uow.budgets.add(
            Budget(
                BUDGET,
                ORG,
                "pilot",
                (
                    BudgetLimit(
                        CREDITS,
                        ResourceQuantity(limit, "credit"),
                        T0,
                        T0 + timedelta(days=30),
                    ),
                ),
                T0,
                T0 + timedelta(days=30),
                trace("seed"),
            )
        )
        if granted:
            uow.permission_grants.add(
                PermissionGrant(
                    PermissionGrantId("g-run002"),
                    ORG,
                    AGENT,
                    CAP,
                    PermissionScope(),
                    VersionRef("policy", "1"),
                    VersionRef("constitution", "1"),
                    T0,
                    None,
                    T0,
                    trace("seed"),
                )
            )
        uow.workflow_definitions.add(definition)
        uow.workflow_runs.add(
            WorkflowRun(
                RUN,
                ORG,
                definition.workflow_definition_id,
                WorkflowRunStatus.PENDING,
                T0,
            )
        )
        for name, node in (("a", a), ("b", b)):
            uow.node_runs.add(
                NodeRun(NodeRunId(f"nr-{name}"), RUN, node, NodeRunStatus.PENDING, T0)
            )
        uow.commit()


class Clock:
    def now(self) -> datetime:
        return T0 + timedelta(minutes=1)


def cmd(key: str, node: str = "a", qty: str = "4") -> StartNodeAttempt:
    return StartNodeAttempt(
        NodeRunId(f"nr-{node}"),
        AGENT,
        CAP,
        VersionRef("constitution", "1"),
        BUDGET,
        CREDITS,
        ResourceQuantity(qty, "credit"),
        "worker",
        timedelta(minutes=5),
        trace(key),
    )


def count(engine: Engine, table: Table) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(select(func.count()).select_from(table)).scalar_one()
        )


def test_start_persists_decision_reservation_attempt_and_lease(engine: Engine) -> None:
    seed(engine)
    result = start_node_attempt(
        lambda: SqlAlchemyAttemptStore(engine), Clock(), cmd("k1")
    )
    assert result.outcome is AttemptStartOutcome.STARTED
    assert count(engine, schema.node_attempts) == 1
    assert count(engine, schema.execution_leases) == 1
    assert count(engine, schema.reservations) == 1
    assert count(engine, schema.governance_decisions) == 1
    with SqlAlchemyUnitOfWork(engine) as uow:
        node_run = uow.node_runs.get(NodeRunId("nr-a"))
        workflow_run = uow.workflow_runs.get(RUN)
    assert node_run is not None and node_run.status is NodeRunStatus.RUNNING
    assert workflow_run is not None and workflow_run.status is WorkflowRunStatus.RUNNING

    again = start_node_attempt(
        lambda: SqlAlchemyAttemptStore(engine), Clock(), cmd("k1")
    )
    assert again.outcome is AttemptStartOutcome.ALREADY_STARTED
    assert again.lease == result.lease
    assert count(engine, schema.node_attempts) == 1


def test_denied_start_leaves_only_the_decision(engine: Engine) -> None:
    seed(engine, granted=False)
    result = start_node_attempt(
        lambda: SqlAlchemyAttemptStore(engine), Clock(), cmd("k1")
    )
    assert result.outcome is AttemptStartOutcome.DENIED
    assert count(engine, schema.governance_decisions) == 1
    assert count(engine, schema.node_attempts) == 0
    assert count(engine, schema.reservations) == 0


def test_concurrent_starts_of_one_node_create_exactly_one_attempt(
    engine: Engine,
) -> None:
    seed(engine)
    barrier = threading.Barrier(4)

    def start(key: str) -> AttemptStartOutcome:
        barrier.wait()
        return start_node_attempt(
            lambda: SqlAlchemyAttemptStore(engine), Clock(), cmd(key)
        ).outcome

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(start, ["w1", "w2", "w3", "w4"]))

    assert outcomes.count(AttemptStartOutcome.STARTED) == 1
    assert set(outcomes) <= {
        AttemptStartOutcome.STARTED,
        AttemptStartOutcome.ALREADY_RUNNING,
    }
    assert count(engine, schema.node_attempts) == 1
    assert count(engine, schema.reservations) == 1


# --- ECO-004 on PostgreSQL ------------------------------------------------------

PRICING = PricingVersionId("price-run002")


def seed_settlement(engine: Engine) -> None:
    with SqlAlchemyUnitOfWork(engine) as uow:
        for kind in (ResourceAccountType.AVAILABLE, ResourceAccountType.CONSUMED):
            uow.resource_accounts.add(
                ResourceAccount(
                    ResourceAccountId(f"acc-{kind.value}"), ORG, CREDITS, kind
                )
            )
        uow.commit()
    with SqlAlchemyAttemptStore(engine) as store:
        store.add_pricing_version(
            PricingVersion(
                PRICING,
                ORG,
                VersionRef("pricing", "1"),
                CREDITS,
                ResourceUnit("credit"),
                (PricingRate(ResourceUnit("token"), Decimal("0.001")),),
                T0,
            )
        )
        store.commit()


def complete(
    engine: Engine, attempt_id: NodeAttemptId, minute: int, tokens: str
) -> AttemptCompletion:
    class At:
        def now(self) -> datetime:
            return T0 + timedelta(minutes=minute)

    return complete_node_attempt(
        lambda: SqlAlchemyAttemptStore(engine),
        At(),
        CompleteNodeAttempt(
            attempt_id,
            "worker",
            ExecutionOutcome.SUCCEEDED,
            (ResourceQuantity(tokens, "token"),),
            PRICING,
            trace(f"done-{attempt_id.value}"),
        ),
    )


def test_two_node_workflow_settles_and_completes_on_postgres(engine: Engine) -> None:
    seed(engine)
    seed_settlement(engine)
    a = start_node_attempt(lambda: SqlAlchemyAttemptStore(engine), Clock(), cmd("ka"))
    assert a.attempt is not None
    assert complete(engine, a.attempt.node_attempt_id, 2, "3000").outcome is (
        AttemptCompletionOutcome.COMPLETED
    )

    class Later:
        def now(self) -> datetime:
            return T0 + timedelta(minutes=3)

    b = start_node_attempt(
        lambda: SqlAlchemyAttemptStore(engine), Later(), cmd("kb", node="b")
    )
    assert b.outcome is AttemptStartOutcome.STARTED and b.attempt is not None
    assert complete(engine, b.attempt.node_attempt_id, 4, "500").outcome is (
        AttemptCompletionOutcome.COMPLETED
    )
    again = complete(engine, b.attempt.node_attempt_id, 5, "500")
    assert again.outcome is AttemptCompletionOutcome.ALREADY_COMPLETED

    with SqlAlchemyUnitOfWork(engine) as uow:
        workflow_run = uow.workflow_runs.get(RUN)
    assert workflow_run is not None
    assert workflow_run.status is WorkflowRunStatus.SUCCEEDED
    assert count(engine, schema.cost_allocations) == 2
    assert count(engine, schema.usage_reports) == 2
    assert count(engine, schema.economic_transactions) == 2
    with engine.connect() as connection:
        consumed: Decimal = connection.execute(
            select(func.sum(schema.ledger_postings.c.quantity)).where(
                schema.ledger_postings.c.resource_account_id == "acc-consumed"
            )
        ).scalar_one()
        states: set[str] = set(
            connection.execute(select(schema.reservations.c.state)).scalars()
        )
        released = connection.execute(
            select(func.count())
            .select_from(schema.execution_leases)
            .where(schema.execution_leases.c.released_at.is_not(None))
        ).scalar_one()
    assert Decimal(consumed) == Decimal("3.5")
    assert states == {"committed"}
    assert released == 2
