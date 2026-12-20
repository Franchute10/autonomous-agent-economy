"""RUN-002 against real PostgreSQL: atomicity, idempotency and races."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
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
from aeos.governance.domain import (
    PermissionCapability,
    PermissionGrant,
    PermissionScope,
)
from aeos.infrastructure.persistence import schema
from aeos.infrastructure.persistence.uow import SqlAlchemyUnitOfWork
from aeos.infrastructure.runtime import SqlAlchemyAttemptStore
from aeos.organization.domain import Organization, OrganizationStatus
from aeos.runtime import AttemptStartOutcome, StartNodeAttempt, start_node_attempt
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
