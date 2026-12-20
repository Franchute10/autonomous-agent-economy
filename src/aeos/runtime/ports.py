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
    ApprovalDecisionId,
    ApprovalRequestId,
    BudgetId,
    PricingVersionId,
    ReservationId,
    ResourceId,
    UsageReportId,
    NodeAttemptId,
    NodeRunId,
    OrganizationId,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.economics.domain.budget import Budget
from aeos.economics.domain.account import ResourceAccount, ResourceAccountType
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
from aeos.workflows.domain.wait import WaitCondition
from aeos.runtime.inbox import InboxEvent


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

    def list_cost_allocations(
        self, budget_id: BudgetId
    ) -> tuple[CostAllocation, ...]: ...

    def list_approval_rules(
        self, organization_id: OrganizationId, capability: PermissionCapability
    ) -> tuple[ApprovalRule, ...]: ...

    def get_approval_request(
        self, request_id: ApprovalRequestId
    ) -> ApprovalRequest | None: ...

    def get_approval_decision(
        self, decision_id: ApprovalDecisionId
    ) -> ApprovalDecision | None: ...

    def add_approval_request(self, request: ApprovalRequest) -> None: ...

    def add_wait_condition(self, wait: WaitCondition) -> None: ...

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


class AttemptCompletionStore(Protocol):
    """Unit of work for settling and finishing one attempt (ECO-004)."""

    def get_attempt(self, attempt_id: NodeAttemptId) -> NodeAttempt | None: ...

    def get_lease_for_attempt(
        self, attempt_id: NodeAttemptId
    ) -> ExecutionLease | None: ...

    def get_node_run(self, node_run_id: NodeRunId) -> NodeRun | None: ...

    def get_workflow_run(self, run_id: WorkflowRunId) -> WorkflowRun | None: ...

    def get_workflow_definition(
        self, definition_id: WorkflowDefinitionId
    ) -> WorkflowDefinition | None: ...

    def list_node_runs(self, run_id: WorkflowRunId) -> tuple[NodeRun, ...]: ...

    def get_reservation(self, reservation_id: ReservationId) -> Reservation | None: ...

    def get_pricing_version(
        self, pricing_version_id: PricingVersionId
    ) -> PricingVersion | None: ...

    def get_resource_account(
        self,
        organization_id: OrganizationId,
        resource_id: ResourceId,
        account_type: ResourceAccountType,
    ) -> ResourceAccount | None: ...

    def get_usage_report(
        self, usage_report_id: UsageReportId
    ) -> UsageReport | None: ...

    def save_attempt(self, attempt: NodeAttempt) -> None: ...

    def save_lease(self, lease: ExecutionLease) -> None: ...

    def save_reservation(self, reservation: Reservation) -> None: ...

    def save_node_run(self, node_run: NodeRun) -> None: ...

    def save_workflow_run(self, run: WorkflowRun) -> None: ...

    def add_usage_report(self, report: UsageReport) -> None: ...

    def add_cost_allocation(self, allocation: CostAllocation) -> None: ...

    def add_transaction(self, transaction: EconomicTransaction) -> None: ...

    def commit(self) -> None: ...

    def __enter__(self) -> "AttemptCompletionStore": ...

    def __exit__(
        self, exc_type: object, exc_value: object, traceback: object
    ) -> None: ...


class WaitResumeStore(Protocol):
    """Unit of work for approval decisions and wait deadlines (RUN-003)."""

    def get_inbox_event(self, event_id: str) -> InboxEvent | None: ...

    def add_inbox_event(self, event: InboxEvent) -> None: ...

    def get_approval_request(
        self, request_id: ApprovalRequestId
    ) -> ApprovalRequest | None: ...

    def save_approval_request(self, request: ApprovalRequest) -> None: ...

    def add_approval_decision(self, decision: ApprovalDecision) -> None: ...

    def get_wait_by_correlation(self, correlation_key: str) -> WaitCondition | None: ...

    def list_due_waits(self, at: datetime) -> tuple[WaitCondition, ...]: ...

    def save_wait_condition(self, wait: WaitCondition) -> None: ...

    def get_node_run(self, node_run_id: NodeRunId) -> NodeRun | None: ...

    def get_workflow_run(self, run_id: WorkflowRunId) -> WorkflowRun | None: ...

    def get_workflow_definition(
        self, definition_id: WorkflowDefinitionId
    ) -> WorkflowDefinition | None: ...

    def list_node_runs(self, run_id: WorkflowRunId) -> tuple[NodeRun, ...]: ...

    def save_node_run(self, node_run: NodeRun) -> None: ...

    def save_workflow_run(self, run: WorkflowRun) -> None: ...

    def commit(self) -> None: ...

    def __enter__(self) -> "WaitResumeStore": ...

    def __exit__(
        self, exc_type: object, exc_value: object, traceback: object
    ) -> None: ...


class Clock(Protocol):
    """Single source of 'now' for runtime services; simulation swaps it."""

    def now(self) -> datetime: ...
