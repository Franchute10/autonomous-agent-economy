"""PostgreSQL ``AttemptStartStore`` (AEOS-RUN-002).

Wraps one ``SqlAlchemyUnitOfWork`` session so the whole start sequence is a
single database transaction. Two locks serialize competing workers:

* ``get_node_run`` takes ``SELECT ... FOR UPDATE`` on the node run, so two
  starts of the same node cannot both read "no running attempt";
* ``list_reservations`` takes ``SELECT ... FOR UPDATE`` on the budget row, so
  two reservations against one budget cannot both see the same headroom.

The unique ``(node_run_id, attempt_number)`` and ``execution_leases
.node_attempt_id`` constraints remain the last line of defence.
"""

from sqlalchemy import Engine, select

from aeos.core import (
    BudgetId,
    ExecutionLeaseId,
    NodeAttemptId,
    NodeRunId,
    OrganizationId,
    PermissionGrantId,
    ReservationId,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.economics.domain.budget import Budget
from aeos.economics.domain.reservation import Reservation
from aeos.governance.domain.decision import GovernanceDecision
from aeos.governance.domain.permission import PermissionCapability, PermissionGrant
from aeos.infrastructure.persistence import schema
from aeos.infrastructure.persistence.types import id_value
from aeos.infrastructure.persistence.uow import SqlAlchemyUnitOfWork
from aeos.workflows.domain.attempt import NodeAttempt
from aeos.workflows.domain.definition import WorkflowDefinition
from aeos.workflows.domain.lease import ExecutionLease
from aeos.workflows.domain.node_run import NodeRun
from aeos.workflows.domain.run import WorkflowRun


class SqlAlchemyAttemptStore:
    def __init__(self, engine: Engine) -> None:
        self._uow = SqlAlchemyUnitOfWork(engine)

    def __enter__(self) -> "SqlAlchemyAttemptStore":
        self._uow.__enter__()
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        if exc_type is None and self._uow.session.in_transaction():
            # Leaving without commit discards staged writes.
            self._uow.rollback()
        self._uow.__exit__(exc_type, exc_value, traceback)

    @property
    def _session(self):  # type: ignore[no-untyped-def]
        return self._uow.session

    def _ids(self, statement) -> list[str]:  # type: ignore[no-untyped-def]
        return [row[0] for row in self._session.execute(statement)]

    # reads -----------------------------------------------------------------
    def get_workflow_run(self, run_id: WorkflowRunId) -> WorkflowRun | None:
        return self._uow.workflow_runs.get(run_id)

    def get_workflow_definition(
        self, definition_id: WorkflowDefinitionId
    ) -> WorkflowDefinition | None:
        return self._uow.workflow_definitions.get(definition_id)

    def get_node_run(self, node_run_id: NodeRunId) -> NodeRun | None:
        table = schema.node_runs
        self._session.execute(
            select(table.c.id)
            .where(table.c.id == id_value(node_run_id))
            .with_for_update()
        )
        return self._uow.node_runs.get(node_run_id)

    def list_node_runs(self, run_id: WorkflowRunId) -> tuple[NodeRun, ...]:
        table = schema.node_runs
        ids = self._ids(
            select(table.c.id)
            .where(table.c.workflow_run_id == id_value(run_id))
            .order_by(table.c.id)
        )
        found = (self._uow.node_runs.get(NodeRunId(i)) for i in ids)
        return tuple(n for n in found if n is not None)

    def list_attempts(self, node_run_id: NodeRunId) -> tuple[NodeAttempt, ...]:
        table = schema.node_attempts
        ids = self._ids(
            select(table.c.id)
            .where(table.c.node_run_id == id_value(node_run_id))
            .order_by(table.c.attempt_number)
        )
        found = (self._uow.node_attempts.get(NodeAttemptId(i)) for i in ids)
        return tuple(a for a in found if a is not None)

    def get_lease_for_attempt(self, attempt_id: NodeAttemptId) -> ExecutionLease | None:
        table = schema.execution_leases
        row = (
            self._session.execute(
                select(table).where(table.c.node_attempt_id == id_value(attempt_id))
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        return ExecutionLease(
            ExecutionLeaseId(row["id"]),
            NodeAttemptId(row["node_attempt_id"]),
            row["owner"],
            row["acquired_at"],
            row["expires_at"],
            row["released_at"],
        )

    def list_permission_grants(
        self, organization_id: OrganizationId, capability: PermissionCapability
    ) -> tuple[PermissionGrant, ...]:
        table = schema.permission_grants
        ids = self._ids(
            select(table.c.id)
            .where(table.c.organization_id == id_value(organization_id))
            .where(table.c.capability == capability.value)
            .order_by(table.c.id)
        )
        found = (self._uow.permission_grants.get(PermissionGrantId(i)) for i in ids)
        return tuple(g for g in found if g is not None)

    def get_budget(self, budget_id: BudgetId) -> Budget | None:
        return self._uow.budgets.get(budget_id)

    def list_reservations(self, budget_id: BudgetId) -> tuple[Reservation, ...]:
        budgets = schema.budgets
        self._session.execute(
            select(budgets.c.id)
            .where(budgets.c.id == id_value(budget_id))
            .with_for_update()
        )
        table = schema.reservations
        ids = self._ids(
            select(table.c.id)
            .where(table.c.budget_id == id_value(budget_id))
            .order_by(table.c.id)
        )
        found = (self._uow.reservations.get(ReservationId(i)) for i in ids)
        return tuple(r for r in found if r is not None)

    # writes ----------------------------------------------------------------
    def save_workflow_run(self, run: WorkflowRun) -> None:
        self._uow.workflow_runs.save(run)

    def save_node_run(self, node_run: NodeRun) -> None:
        self._uow.node_runs.save(node_run)

    def add_attempt(self, attempt: NodeAttempt) -> None:
        self._uow.node_attempts.add(attempt)

    def add_lease(self, lease: ExecutionLease) -> None:
        self._session.execute(
            schema.execution_leases.insert().values(
                id=id_value(lease.execution_lease_id),
                node_attempt_id=id_value(lease.node_attempt_id),
                owner=lease.owner,
                acquired_at=lease.acquired_at,
                expires_at=lease.expires_at,
                released_at=lease.released_at,
            )
        )

    def add_reservation(self, reservation: Reservation) -> None:
        self._uow.reservations.add(reservation)

    def add_governance_decision(self, decision: GovernanceDecision) -> None:
        self._uow.governance_decisions.add(decision)

    def commit(self) -> None:
        self._uow.commit()
