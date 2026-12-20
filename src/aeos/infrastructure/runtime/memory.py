"""In-memory ``AttemptStartStore`` for tests and simulation profiles.

``InMemoryRuntimeState`` is the committed state. Each ``InMemoryAttemptStore``
stages writes and applies them all on ``commit``; leaving without commit
discards them. It rejects a second attempt with the same
``(node_run_id, attempt_number)``, mirroring the PostgreSQL unique constraint.
"""

from dataclasses import dataclass, field

from aeos.core import (
    BudgetId,
    ExecutionLeaseId,
    GovernanceDecisionId,
    NodeAttemptId,
    NodeRunId,
    OrganizationId,
    ReservationId,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.economics.domain.budget import Budget
from aeos.economics.domain.reservation import Reservation
from aeos.governance.domain.decision import GovernanceDecision
from aeos.governance.domain.permission import PermissionCapability, PermissionGrant
from aeos.workflows.domain.attempt import NodeAttempt
from aeos.workflows.domain.definition import WorkflowDefinition
from aeos.workflows.domain.lease import ExecutionLease
from aeos.workflows.domain.node_run import NodeRun
from aeos.workflows.domain.run import WorkflowRun


@dataclass
class InMemoryRuntimeState:
    definitions: dict[WorkflowDefinitionId, WorkflowDefinition] = field(
        default_factory=dict
    )
    runs: dict[WorkflowRunId, WorkflowRun] = field(default_factory=dict)
    node_runs: dict[NodeRunId, NodeRun] = field(default_factory=dict)
    attempts: dict[NodeAttemptId, NodeAttempt] = field(default_factory=dict)
    leases: dict[ExecutionLeaseId, ExecutionLease] = field(default_factory=dict)
    grants: list[PermissionGrant] = field(default_factory=list)
    budgets: dict[BudgetId, Budget] = field(default_factory=dict)
    reservations: dict[ReservationId, Reservation] = field(default_factory=dict)
    decisions: dict[GovernanceDecisionId, GovernanceDecision] = field(
        default_factory=dict
    )
    commits: int = 0


class InMemoryAttemptStore:
    def __init__(self, state: InMemoryRuntimeState) -> None:
        self._state = state
        self._staged: list[tuple[str, object]] = []
        self._active = False

    def __enter__(self) -> "InMemoryAttemptStore":
        if self._active:
            raise RuntimeError("store cannot be entered twice")
        self._active = True
        self._staged = []
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        self._staged = []
        self._active = False

    def _staged_of(self, kind: str) -> list[object]:
        return [value for staged_kind, value in self._staged if staged_kind == kind]

    # reads -----------------------------------------------------------------
    def get_workflow_run(self, run_id: WorkflowRunId) -> WorkflowRun | None:
        for value in reversed(self._staged_of("run")):
            assert isinstance(value, WorkflowRun)
            if value.workflow_run_id == run_id:
                return value
        return self._state.runs.get(run_id)

    def get_workflow_definition(
        self, definition_id: WorkflowDefinitionId
    ) -> WorkflowDefinition | None:
        return self._state.definitions.get(definition_id)

    def get_node_run(self, node_run_id: NodeRunId) -> NodeRun | None:
        for value in reversed(self._staged_of("node_run")):
            assert isinstance(value, NodeRun)
            if value.node_run_id == node_run_id:
                return value
        return self._state.node_runs.get(node_run_id)

    def list_node_runs(self, run_id: WorkflowRunId) -> tuple[NodeRun, ...]:
        ids = [n.node_run_id for n in self._state.node_runs.values()]
        found = (self.get_node_run(node_run_id) for node_run_id in ids)
        return tuple(n for n in found if n is not None and n.workflow_run_id == run_id)

    def list_attempts(self, node_run_id: NodeRunId) -> tuple[NodeAttempt, ...]:
        committed = [
            a for a in self._state.attempts.values() if a.node_run_id == node_run_id
        ]
        staged = [
            a
            for a in self._staged_of("attempt")
            if isinstance(a, NodeAttempt) and a.node_run_id == node_run_id
        ]
        return tuple(committed + staged)

    def get_lease_for_attempt(self, attempt_id: NodeAttemptId) -> ExecutionLease | None:
        leases = list(self._state.leases.values()) + [
            lease
            for lease in self._staged_of("lease")
            if isinstance(lease, ExecutionLease)
        ]
        for lease in leases:
            if lease.node_attempt_id == attempt_id:
                return lease
        return None

    def list_permission_grants(
        self, organization_id: OrganizationId, capability: PermissionCapability
    ) -> tuple[PermissionGrant, ...]:
        return tuple(
            g
            for g in self._state.grants
            if g.organization_id == organization_id and g.capability == capability
        )

    def get_budget(self, budget_id: BudgetId) -> Budget | None:
        return self._state.budgets.get(budget_id)

    def list_reservations(self, budget_id: BudgetId) -> tuple[Reservation, ...]:
        values = list(self._state.reservations.values()) + [
            r for r in self._staged_of("reservation") if isinstance(r, Reservation)
        ]
        return tuple(r for r in values if r.budget_id == budget_id)

    # writes ----------------------------------------------------------------
    def save_workflow_run(self, run: WorkflowRun) -> None:
        self._staged.append(("run", run))

    def save_node_run(self, node_run: NodeRun) -> None:
        self._staged.append(("node_run", node_run))

    def add_attempt(self, attempt: NodeAttempt) -> None:
        for existing in self.list_attempts(attempt.node_run_id):
            if existing.attempt_number == attempt.attempt_number:
                raise ValueError("duplicate (node_run_id, attempt_number)")
        self._staged.append(("attempt", attempt))

    def add_lease(self, lease: ExecutionLease) -> None:
        self._staged.append(("lease", lease))

    def add_reservation(self, reservation: Reservation) -> None:
        self._staged.append(("reservation", reservation))

    def add_governance_decision(self, decision: GovernanceDecision) -> None:
        self._staged.append(("decision", decision))

    def commit(self) -> None:
        state = self._state
        for _, value in self._staged:
            if (
                isinstance(value, GovernanceDecision)
                and value.governance_decision_id in state.decisions
            ):
                raise ValueError("governance decisions are append-only")
        for kind, value in self._staged:
            if isinstance(value, WorkflowRun):
                state.runs[value.workflow_run_id] = value
            elif isinstance(value, NodeRun):
                state.node_runs[value.node_run_id] = value
            elif isinstance(value, NodeAttempt):
                state.attempts[value.node_attempt_id] = value
            elif isinstance(value, ExecutionLease):
                state.leases[value.execution_lease_id] = value
            elif isinstance(value, Reservation):
                state.reservations[value.reservation_id] = value
            elif isinstance(value, GovernanceDecision):
                state.decisions[value.governance_decision_id] = value
            else:  # pragma: no cover - defensive
                raise TypeError(kind)
        state.commits += 1
        self._staged = []
