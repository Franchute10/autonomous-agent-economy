"""In-memory runtime stores for tests and simulation profiles.

``InMemoryRuntimeState`` is the committed state. ``InMemoryAttemptStore``
implements ``AttemptStartStore``, ``AttemptCompletionStore`` and
``WaitResumeStore``: it stages
writes, applies them all on ``commit`` and discards them when left without
commit. Like PostgreSQL it rejects a duplicate ``(node_run_id,
attempt_number)`` and any rewrite of append-only facts (governance decisions,
usage reports, cost allocations, transactions).
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aeos.core import (
    ApprovalDecisionId,
    ApprovalRequestId,
    BudgetId,
    CostAllocationId,
    EconomicTransactionId,
    ExecutionLeaseId,
    GovernanceDecisionId,
    NodeAttemptId,
    NodeRunId,
    OrganizationId,
    PricingVersionId,
    ReservationId,
    ResourceAccountId,
    ResourceId,
    UsageReportId,
    WaitConditionId,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.economics.domain.account import ResourceAccount, ResourceAccountType
from aeos.economics.domain.budget import Budget
from aeos.economics.domain.reservation import Reservation
from aeos.economics.domain.settlement import CostAllocation, PricingVersion, UsageReport
from aeos.economics.domain.transaction import EconomicTransaction
from aeos.governance.domain.approval import ApprovalDecision, ApprovalRequest
from aeos.governance.domain.authorization import ApprovalRule
from aeos.governance.domain.decision import GovernanceDecision
from aeos.governance.domain.permission import PermissionCapability, PermissionGrant
from aeos.workflows.domain.attempt import NodeAttempt
from aeos.workflows.domain.definition import WorkflowDefinition
from aeos.workflows.domain.lease import ExecutionLease
from aeos.workflows.domain.node_run import NodeRun
from aeos.workflows.domain.run import WorkflowRun
from aeos.workflows.domain.wait import WaitCondition, WaitState
from aeos.runtime.inbox import InboxEvent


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
    accounts: dict[ResourceAccountId, ResourceAccount] = field(default_factory=dict)
    pricing_versions: dict[PricingVersionId, PricingVersion] = field(
        default_factory=dict
    )
    usage_reports: dict[UsageReportId, UsageReport] = field(default_factory=dict)
    allocations: dict[CostAllocationId, CostAllocation] = field(default_factory=dict)
    transactions: dict[EconomicTransactionId, EconomicTransaction] = field(
        default_factory=dict
    )
    approval_rules: list[ApprovalRule] = field(default_factory=list)
    approval_requests: dict[ApprovalRequestId, ApprovalRequest] = field(
        default_factory=dict
    )
    approval_decisions: dict[ApprovalDecisionId, ApprovalDecision] = field(
        default_factory=dict
    )
    waits: dict[WaitConditionId, WaitCondition] = field(default_factory=dict)
    inbox: dict[str, InboxEvent] = field(default_factory=dict)
    commits: int = 0


_APPEND_ONLY = {
    "decisions",
    "usage_reports",
    "allocations",
    "transactions",
    "approval_decisions",
    "inbox",
}


class InMemoryAttemptStore:
    def __init__(self, state: InMemoryRuntimeState) -> None:
        self._state = state
        self._staged: list[tuple[str, Any, Any]] = []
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

    # helpers ----------------------------------------------------------------
    def _view(self, name: str) -> dict[Any, Any]:
        merged = dict(getattr(self._state, name))
        for staged_name, key, value in self._staged:
            if staged_name == name:
                merged[key] = value
        return merged

    def _stage(self, name: str, key: Any, value: Any) -> None:
        if name in _APPEND_ONLY and key in self._view(name):
            raise ValueError(f"{name} are append-only")
        self._staged.append((name, key, value))

    # reads -------------------------------------------------------------------
    def get_workflow_run(self, run_id: WorkflowRunId) -> WorkflowRun | None:
        return self._view("runs").get(run_id)

    def get_workflow_definition(
        self, definition_id: WorkflowDefinitionId
    ) -> WorkflowDefinition | None:
        return self._state.definitions.get(definition_id)

    def get_node_run(self, node_run_id: NodeRunId) -> NodeRun | None:
        return self._view("node_runs").get(node_run_id)

    def list_node_runs(self, run_id: WorkflowRunId) -> tuple[NodeRun, ...]:
        return tuple(
            n for n in self._view("node_runs").values() if n.workflow_run_id == run_id
        )

    def get_attempt(self, attempt_id: NodeAttemptId) -> NodeAttempt | None:
        return self._view("attempts").get(attempt_id)

    def list_attempts(self, node_run_id: NodeRunId) -> tuple[NodeAttempt, ...]:
        return tuple(
            a for a in self._view("attempts").values() if a.node_run_id == node_run_id
        )

    def get_lease_for_attempt(self, attempt_id: NodeAttemptId) -> ExecutionLease | None:
        for lease in self._view("leases").values():
            if lease.node_attempt_id == attempt_id:
                return lease  # type: ignore[no-any-return]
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
        return tuple(
            r for r in self._view("reservations").values() if r.budget_id == budget_id
        )

    def get_reservation(self, reservation_id: ReservationId) -> Reservation | None:
        return self._view("reservations").get(reservation_id)

    def list_cost_allocations(self, budget_id: BudgetId) -> tuple[CostAllocation, ...]:
        return tuple(
            a for a in self._view("allocations").values() if a.budget_id == budget_id
        )

    def get_pricing_version(
        self, pricing_version_id: PricingVersionId
    ) -> PricingVersion | None:
        return self._state.pricing_versions.get(pricing_version_id)

    def get_resource_account(
        self,
        organization_id: OrganizationId,
        resource_id: ResourceId,
        account_type: ResourceAccountType,
    ) -> ResourceAccount | None:
        matches = sorted(
            (
                a
                for a in self._state.accounts.values()
                if a.organization_id == organization_id
                and a.resource_id == resource_id
                and a.account_type is account_type
            ),
            key=lambda a: a.resource_account_id.value,
        )
        return matches[0] if matches else None

    def get_usage_report(self, usage_report_id: UsageReportId) -> UsageReport | None:
        return self._view("usage_reports").get(usage_report_id)

    def list_approval_rules(
        self, organization_id: OrganizationId, capability: PermissionCapability
    ) -> tuple[ApprovalRule, ...]:
        return tuple(
            r
            for r in self._state.approval_rules
            if r.organization_id == organization_id and r.capability == capability
        )

    def get_approval_request(
        self, request_id: ApprovalRequestId
    ) -> ApprovalRequest | None:
        return self._view("approval_requests").get(request_id)

    def get_approval_decision(
        self, decision_id: ApprovalDecisionId
    ) -> ApprovalDecision | None:
        return self._view("approval_decisions").get(decision_id)

    def get_inbox_event(self, event_id: str) -> InboxEvent | None:
        return self._view("inbox").get(event_id)

    def get_wait_by_correlation(self, correlation_key: str) -> WaitCondition | None:
        for wait in self._view("waits").values():
            if wait.correlation_key == correlation_key:
                return wait  # type: ignore[no-any-return]
        return None

    def list_due_waits(self, at: datetime) -> tuple[WaitCondition, ...]:
        return tuple(
            sorted(
                (
                    w
                    for w in self._view("waits").values()
                    if w.state is WaitState.ACTIVE and w.is_due_at(at)
                ),
                key=lambda w: (w.deadline, w.wait_condition_id.value),
            )
        )

    # writes --------------------------------------------------------------------
    def save_workflow_run(self, run: WorkflowRun) -> None:
        self._stage("runs", run.workflow_run_id, run)

    def save_node_run(self, node_run: NodeRun) -> None:
        self._stage("node_runs", node_run.node_run_id, node_run)

    def add_attempt(self, attempt: NodeAttempt) -> None:
        for existing in self.list_attempts(attempt.node_run_id):
            if existing.attempt_number == attempt.attempt_number:
                raise ValueError("duplicate (node_run_id, attempt_number)")
        self._stage("attempts", attempt.node_attempt_id, attempt)

    def save_attempt(self, attempt: NodeAttempt) -> None:
        self._stage("attempts", attempt.node_attempt_id, attempt)

    def add_lease(self, lease: ExecutionLease) -> None:
        self._stage("leases", lease.execution_lease_id, lease)

    def save_lease(self, lease: ExecutionLease) -> None:
        self._stage("leases", lease.execution_lease_id, lease)

    def add_reservation(self, reservation: Reservation) -> None:
        self._stage("reservations", reservation.reservation_id, reservation)

    def save_reservation(self, reservation: Reservation) -> None:
        self._stage("reservations", reservation.reservation_id, reservation)

    def add_governance_decision(self, decision: GovernanceDecision) -> None:
        self._stage("decisions", decision.governance_decision_id, decision)

    def add_usage_report(self, report: UsageReport) -> None:
        self._stage("usage_reports", report.usage_report_id, report)

    def add_cost_allocation(self, allocation: CostAllocation) -> None:
        self._stage("allocations", allocation.cost_allocation_id, allocation)

    def add_transaction(self, transaction: EconomicTransaction) -> None:
        self._stage("transactions", transaction.economic_transaction_id, transaction)

    def add_approval_request(self, request: ApprovalRequest) -> None:
        if request.approval_request_id in self._view("approval_requests"):
            raise ValueError("approval request already exists")
        self._stage("approval_requests", request.approval_request_id, request)

    def save_approval_request(self, request: ApprovalRequest) -> None:
        self._stage("approval_requests", request.approval_request_id, request)

    def add_approval_decision(self, decision: ApprovalDecision) -> None:
        self._stage("approval_decisions", decision.approval_decision_id, decision)

    def add_wait_condition(self, wait: WaitCondition) -> None:
        if wait.wait_condition_id in self._view("waits"):
            raise ValueError("wait condition already exists")
        self._stage("waits", wait.wait_condition_id, wait)

    def save_wait_condition(self, wait: WaitCondition) -> None:
        self._stage("waits", wait.wait_condition_id, wait)

    def add_inbox_event(self, event: InboxEvent) -> None:
        self._stage("inbox", event.event_id, event)

    def commit(self) -> None:
        for name, key, value in self._staged:
            getattr(self._state, name)[key] = value
        self._state.commits += 1
        self._staged = []
