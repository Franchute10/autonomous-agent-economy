"""PostgreSQL runtime store: attempt start, completion and WAIT/RESUME.

One class implements ``AttemptStartStore`` (RUN-002),
``AttemptCompletionStore`` (ECO-004) and ``WaitResumeStore`` (RUN-003).

Wraps one ``SqlAlchemyUnitOfWork`` session so the whole start sequence is a
single database transaction. Two locks serialize competing workers:

* ``get_node_run`` takes ``SELECT ... FOR UPDATE`` on the node run, so two
  starts of the same node cannot both read "no running attempt";
* ``list_reservations`` takes ``SELECT ... FOR UPDATE`` on the budget row, so
  two reservations against one budget cannot both see the same headroom.

The unique ``(node_run_id, attempt_number)`` and ``execution_leases
.node_attempt_id`` constraints remain the last line of defence.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, select, update

from aeos.core import (
    ApprovalDecisionId,
    ApprovalRequestId,
    RoleId,
    WaitConditionId,
    CostAllocationId,
    EconomicTransactionId,
    PricingVersionId,
    ResourceAccountId,
    ResourceId,
    ResourceUnit,
    UsageReportId,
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
from aeos.economics.domain.account import ResourceAccount, ResourceAccountType
from aeos.economics.domain.budget import Budget
from aeos.economics.domain.settlement import (
    CostAllocation,
    PricingRate,
    PricingVersion,
    UsageReport,
)
from aeos.economics.domain.transaction import EconomicTransaction
from aeos.economics.domain.reservation import Reservation
from aeos.governance.domain.approval import ApprovalDecision, ApprovalRequest
from aeos.governance.domain.authorization import ApprovalRule
from aeos.governance.domain.decision import GovernanceDecision
from aeos.governance.domain.permission import PermissionCapability, PermissionGrant
from aeos.infrastructure.persistence import schema
from aeos.infrastructure.persistence.types import (
    id_value,
    quantity_from_values,
    quantity_values,
    trace_from_values,
    trace_values,
    version_columns,
    version_ref,
)
from aeos.infrastructure.persistence.uow import SqlAlchemyUnitOfWork
from aeos.workflows.domain.attempt import NodeAttempt
from aeos.workflows.domain.definition import WorkflowDefinition
from aeos.workflows.domain.lease import ExecutionLease
from aeos.workflows.domain.node_run import NodeRun
from aeos.workflows.domain.run import WorkflowRun
from aeos.workflows.domain.wait import WaitCondition, WaitKind, WaitState
from aeos.runtime.inbox import InboxDisposition, InboxEvent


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

    def list_cost_allocations(self, budget_id: BudgetId) -> tuple[CostAllocation, ...]:
        table = schema.cost_allocations
        rows = self._session.execute(
            select(table)
            .where(table.c.budget_id == id_value(budget_id))
            .order_by(table.c.id)
        ).mappings()
        return tuple(_allocation(row) for row in rows)

    def get_attempt(self, attempt_id: NodeAttemptId) -> NodeAttempt | None:
        table = schema.node_attempts
        self._session.execute(
            select(table.c.id)
            .where(table.c.id == id_value(attempt_id))
            .with_for_update()
        )
        return self._uow.node_attempts.get(attempt_id)

    def get_reservation(self, reservation_id: ReservationId) -> Reservation | None:
        return self._uow.reservations.get(reservation_id)

    def get_pricing_version(
        self, pricing_version_id: PricingVersionId
    ) -> PricingVersion | None:
        table = schema.pricing_versions
        row = (
            self._session.execute(
                select(table).where(table.c.id == id_value(pricing_version_id))
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        rates_table = schema.pricing_rates
        rates = self._session.execute(
            select(rates_table)
            .where(rates_table.c.pricing_version_id == row["id"])
            .order_by(rates_table.c.usage_unit)
        ).mappings()
        return PricingVersion(
            PricingVersionId(row["id"]),
            OrganizationId(row["organization_id"]),
            version_ref(row["version_subject"], row["version"]),
            ResourceId(row["resource_id"]),
            ResourceUnit(row["resource_unit"]),
            tuple(
                PricingRate(ResourceUnit(r["usage_unit"]), Decimal(r["price_per_unit"]))
                for r in rates
            ),
            row["effective_from"],
            row["effective_until"],
        )

    def add_pricing_version(self, pricing: PricingVersion) -> None:
        subject, version = version_columns(pricing.version_ref)
        self._session.execute(
            schema.pricing_versions.insert().values(
                id=id_value(pricing.pricing_version_id),
                organization_id=id_value(pricing.organization_id),
                version_subject=subject,
                version=version,
                resource_id=id_value(pricing.resource_id),
                resource_unit=pricing.resource_unit.value,
                effective_from=pricing.effective_from,
                effective_until=pricing.effective_until,
            )
        )
        for rate in pricing.rates:
            self._session.execute(
                schema.pricing_rates.insert().values(
                    pricing_version_id=id_value(pricing.pricing_version_id),
                    usage_unit=rate.usage_unit.value,
                    price_per_unit=rate.price_per_unit,
                )
            )

    def get_resource_account(
        self,
        organization_id: OrganizationId,
        resource_id: ResourceId,
        account_type: ResourceAccountType,
    ) -> ResourceAccount | None:
        table = schema.resource_accounts
        ids = self._ids(
            select(table.c.id)
            .where(table.c.organization_id == id_value(organization_id))
            .where(table.c.resource_id == id_value(resource_id))
            .where(table.c.account_type == account_type.value)
            .order_by(table.c.id)
            .limit(1)
        )
        return (
            self._uow.resource_accounts.get(ResourceAccountId(ids[0])) if ids else None
        )

    def get_usage_report(self, usage_report_id: UsageReportId) -> UsageReport | None:
        table = schema.usage_reports
        row = (
            self._session.execute(
                select(table).where(table.c.id == id_value(usage_report_id))
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        items_table = schema.usage_items
        items = self._session.execute(
            select(items_table)
            .where(items_table.c.usage_report_id == row["id"])
            .order_by(items_table.c.ordinal)
        ).mappings()
        return UsageReport(
            UsageReportId(row["id"]),
            OrganizationId(row["organization_id"]),
            NodeAttemptId(row["node_attempt_id"]),
            tuple(quantity_from_values(i["quantity"], i["unit"]) for i in items),
            row["reported_at"],
            trace_from_values(row),
            row["provider_reference"],
        )

    def list_approval_rules(
        self, organization_id: OrganizationId, capability: PermissionCapability
    ) -> tuple[ApprovalRule, ...]:
        table = schema.approval_rules
        rows = self._session.execute(
            select(table)
            .where(table.c.organization_id == id_value(organization_id))
            .where(table.c.capability == capability.value)
            .order_by(table.c.required_role_id)
        ).mappings()
        return tuple(
            ApprovalRule(
                organization_id,
                capability,
                RoleId(row["required_role_id"]),
                version_ref(row["policy_subject"], row["policy_version"]),
                row["approval_ttl"],
            )
            for row in rows
        )

    def get_approval_request(
        self, request_id: ApprovalRequestId
    ) -> ApprovalRequest | None:
        return self._uow.approval_requests.get(request_id)

    def get_approval_decision(
        self, decision_id: ApprovalDecisionId
    ) -> ApprovalDecision | None:
        return self._uow.approval_decisions.get(decision_id)

    def get_inbox_event(self, event_id: str) -> InboxEvent | None:
        table = schema.inbox_events
        row = (
            self._session.execute(select(table).where(table.c.event_id == event_id))
            .mappings()
            .first()
        )
        if row is None:
            return None
        return InboxEvent(
            row["event_id"],
            row["correlation_key"],
            row["received_at"],
            InboxDisposition(row["disposition"]),
        )

    def get_wait_by_correlation(self, correlation_key: str) -> WaitCondition | None:
        table = schema.wait_conditions
        row = (
            self._session.execute(
                select(table)
                .where(table.c.correlation_key == correlation_key)
                .with_for_update()
            )
            .mappings()
            .first()
        )
        return None if row is None else _wait(row)

    def list_due_waits(self, at: datetime) -> tuple[WaitCondition, ...]:
        table = schema.wait_conditions
        rows = self._session.execute(
            select(table)
            .where(table.c.state == WaitState.ACTIVE.value)
            .where(table.c.deadline.is_not(None))
            .where(table.c.deadline <= at)
            .order_by(table.c.deadline, table.c.id)
            .with_for_update(skip_locked=True)
        ).mappings()
        return tuple(_wait(row) for row in rows)

    # writes ----------------------------------------------------------------
    def add_approval_request(self, request: ApprovalRequest) -> None:
        self._uow.approval_requests.add(request)

    def save_approval_request(self, request: ApprovalRequest) -> None:
        table = schema.approval_requests
        result = self._session.execute(
            update(table)
            .where(table.c.id == id_value(request.approval_request_id))
            .values(state=request.state.value)
        )
        if int(getattr(result, "rowcount", -1)) != 1:
            raise KeyError(request.approval_request_id)

    def add_approval_decision(self, decision: ApprovalDecision) -> None:
        self._uow.approval_decisions.add(decision)

    def add_approval_rule(self, rule: ApprovalRule) -> None:
        subject, version = version_columns(rule.policy_version)
        self._session.execute(
            schema.approval_rules.insert().values(
                organization_id=id_value(rule.organization_id),
                capability=rule.capability.value,
                required_role_id=id_value(rule.required_role_id),
                policy_subject=subject,
                policy_version=version,
                approval_ttl=rule.approval_ttl,
            )
        )

    def add_wait_condition(self, wait: WaitCondition) -> None:
        self._session.execute(
            schema.wait_conditions.insert().values(
                id=id_value(wait.wait_condition_id),
                workflow_run_id=id_value(wait.workflow_run_id),
                node_run_id=id_value(wait.node_run_id),
                kind=wait.kind.value,
                correlation_key=wait.correlation_key,
                created_at=wait.created_at,
                deadline=wait.deadline,
                state=wait.state.value,
                closed_at=wait.closed_at,
                resolution=wait.resolution,
            )
        )

    def save_wait_condition(self, wait: WaitCondition) -> None:
        table = schema.wait_conditions
        result = self._session.execute(
            update(table)
            .where(table.c.id == id_value(wait.wait_condition_id))
            .values(
                state=wait.state.value,
                closed_at=wait.closed_at,
                resolution=wait.resolution,
            )
        )
        if int(getattr(result, "rowcount", -1)) != 1:
            raise KeyError(wait.wait_condition_id)

    def add_inbox_event(self, event: InboxEvent) -> None:
        self._session.execute(
            schema.inbox_events.insert().values(
                event_id=event.event_id,
                correlation_key=event.correlation_key,
                received_at=event.received_at,
                disposition=event.disposition.value,
            )
        )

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

    def save_attempt(self, attempt: NodeAttempt) -> None:
        self._uow.node_attempts.save(attempt)

    def save_lease(self, lease: ExecutionLease) -> None:
        table = schema.execution_leases
        result = self._session.execute(
            update(table)
            .where(table.c.id == id_value(lease.execution_lease_id))
            .values(expires_at=lease.expires_at, released_at=lease.released_at)
        )
        if int(getattr(result, "rowcount", -1)) != 1:
            raise KeyError(lease.execution_lease_id)

    def save_reservation(self, reservation: Reservation) -> None:
        table = schema.reservations
        result = self._session.execute(
            update(table)
            .where(table.c.id == id_value(reservation.reservation_id))
            .values(state=reservation.state.value, resolved_at=reservation.resolved_at)
        )
        if int(getattr(result, "rowcount", -1)) != 1:
            raise KeyError(reservation.reservation_id)

    def add_usage_report(self, report: UsageReport) -> None:
        self._session.execute(
            schema.usage_reports.insert().values(
                id=id_value(report.usage_report_id),
                organization_id=id_value(report.organization_id),
                node_attempt_id=id_value(report.node_attempt_id),
                reported_at=report.reported_at,
                provider_reference=report.provider_reference,
                **trace_values(report.trace),
            )
        )
        for ordinal, item in enumerate(report.items):
            amount, unit = quantity_values(item)
            self._session.execute(
                schema.usage_items.insert().values(
                    usage_report_id=id_value(report.usage_report_id),
                    ordinal=ordinal,
                    quantity=amount,
                    unit=unit,
                )
            )

    def add_cost_allocation(self, allocation: CostAllocation) -> None:
        amount, unit = quantity_values(allocation.amount)
        self._session.execute(
            schema.cost_allocations.insert().values(
                id=id_value(allocation.cost_allocation_id),
                organization_id=id_value(allocation.organization_id),
                usage_report_id=id_value(allocation.usage_report_id),
                pricing_version_id=id_value(allocation.pricing_version_id),
                reservation_id=id_value(allocation.reservation_id),
                budget_id=id_value(allocation.budget_id),
                resource_id=id_value(allocation.resource_id),
                amount=amount,
                unit=unit,
                economic_transaction_id=(
                    None
                    if allocation.economic_transaction_id is None
                    else id_value(allocation.economic_transaction_id)
                ),
                allocated_at=allocation.allocated_at,
            )
        )

    def add_transaction(self, transaction: EconomicTransaction) -> None:
        self._uow.economic_transactions.append(transaction)

    def commit(self) -> None:
        self._uow.commit()


def _allocation(row: Any) -> CostAllocation:
    from aeos.core import BudgetId

    return CostAllocation(
        CostAllocationId(row["id"]),
        OrganizationId(row["organization_id"]),
        UsageReportId(row["usage_report_id"]),
        PricingVersionId(row["pricing_version_id"]),
        ReservationId(row["reservation_id"]),
        BudgetId(row["budget_id"]),
        ResourceId(row["resource_id"]),
        quantity_from_values(row["amount"], row["unit"]),
        None
        if row["economic_transaction_id"] is None
        else EconomicTransactionId(row["economic_transaction_id"]),
        row["allocated_at"],
    )


def _wait(row: Any) -> WaitCondition:
    return WaitCondition(
        WaitConditionId(row["id"]),
        WorkflowRunId(row["workflow_run_id"]),
        NodeRunId(row["node_run_id"]),
        WaitKind(row["kind"]),
        row["correlation_key"],
        row["created_at"],
        row["deadline"],
        WaitState(row["state"]),
        row["closed_at"],
        row["resolution"],
    )
