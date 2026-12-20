"""Storage port for the attempt-start transaction (AEOS-RUN-002).

One ``AttemptStartStore`` instance is one unit of work: reads see committed
state plus this unit's staged writes, ``commit`` applies every staged write
atomically and leaving the context without commit discards them. The
PostgreSQL adapter must additionally enforce the existing unique
``(node_run_id, attempt_number)`` constraint so a concurrent start loses.
"""

from datetime import datetime
from typing import Protocol

from aeos.core import (
    BudgetId,
    NodeAttemptId,
    NodeRunId,
    OrganizationId,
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


class AttemptStartStore(Protocol):
    def get_workflow_run(self, run_id: WorkflowRunId) -> WorkflowRun | None: ...

    def get_workflow_definition(
        self, definition_id: WorkflowDefinitionId
    ) -> WorkflowDefinition | None: ...

    def get_node_run(self, node_run_id: NodeRunId) -> NodeRun | None: ...

    def list_node_runs(self, run_id: WorkflowRunId) -> tuple[NodeRun, ...]: ...

    def list_attempts(self, node_run_id: NodeRunId) -> tuple[NodeAttempt, ...]: ...

    def get_lease_for_attempt(
        self, attempt_id: NodeAttemptId
    ) -> ExecutionLease | None: ...

    def list_permission_grants(
        self, organization_id: OrganizationId, capability: PermissionCapability
    ) -> tuple[PermissionGrant, ...]: ...

    def get_budget(self, budget_id: BudgetId) -> Budget | None: ...

    def list_reservations(self, budget_id: BudgetId) -> tuple[Reservation, ...]: ...

    def save_workflow_run(self, run: WorkflowRun) -> None: ...

    def save_node_run(self, node_run: NodeRun) -> None: ...

    def add_attempt(self, attempt: NodeAttempt) -> None: ...

    def add_lease(self, lease: ExecutionLease) -> None: ...

    def add_reservation(self, reservation: Reservation) -> None: ...

    def add_governance_decision(self, decision: GovernanceDecision) -> None: ...

    def commit(self) -> None: ...

    def __enter__(self) -> "AttemptStartStore": ...

    def __exit__(
        self, exc_type: object, exc_value: object, traceback: object
    ) -> None: ...


class Clock(Protocol):
    """Single source of 'now' for runtime services; simulation swaps it."""

    def now(self) -> datetime: ...
