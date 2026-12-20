"""Governed attempt start: governance -> reservation -> attempt + lease.

Implements steps 1-6 of the mandatory pre-execution sequence (architecture
section 15) as ONE unit of work:

1. validate the command;
2. resolve the node run, its workflow run and frozen definition;
3. check eligibility: a PENDING node must be ready (``evaluate_readiness``),
   a RUNNING node may retry only after its last attempt ended unsuccessfully;
4. governance: ``authorize_capability`` -> durable ``GovernanceDecision``;
5. economics: reserve the estimated maximum on the named budget;
6. workflows: start workflow/node runs as needed and create the numbered
   ``NodeAttempt`` (RUNNING) plus its ``ExecutionLease``.

When an ``ApprovalRule`` covers the capability and no approval has been
decided yet (RUN-003), step 4 yields REQUIRE_APPROVAL: the same unit of work
records an ``ApprovalRequest`` plus an ACTIVE ``WaitCondition`` and parks the
node (and, when nothing else can advance, the workflow) as WAITING. No budget
is reserved while waiting. Executing the adapter, outbox (RUN-004) and recovery of expired leases (RUN-005) are out of scope. All
identities are derived from the node run and attempt number, so a replayed
command (same idempotency key) returns the original attempt instead of
creating a second one.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from aeos.core import (
    ActorRef,
    ApprovalDecisionId,
    ApprovalRequestId,
    BudgetId,
    DomainError,
    ExecutionLeaseId,
    GovernanceDecisionId,
    NodeAttemptId,
    NodeRunId,
    ReservationId,
    ResourceId,
    ResourceQuantity,
    RoleAssignmentId,
    RoleId,
    TraceContext,
    VersionRef,
    WaitConditionId,
)
from aeos.economics.domain.availability import reserve
from aeos.economics.domain.errors import BudgetLimitMismatch, InsufficientBudget
from aeos.economics.domain.reservation import Reservation
from aeos.governance.domain.approval import (
    ApprovalDecisionResult,
    ApprovalRequest,
    ApprovalRequestState,
)
from aeos.governance.domain.authorization import ApprovalRule, authorize_capability
from aeos.governance.domain.decision import (
    GovernanceDecision,
    GovernanceDecisionResult,
)
from aeos.governance.domain.permission import PermissionCapability
from aeos.runtime.ports import AttemptStartStore, Clock
from aeos.workflows.domain.attempt import NodeAttempt, NodeAttemptStatus
from aeos.workflows.domain.lease import ExecutionLease
from aeos.workflows.domain.node_run import NodeRun, NodeRunStatus
from aeos.workflows.domain.readiness import ReadinessVerdict, evaluate_readiness
from aeos.workflows.domain.run import WorkflowRun, WorkflowRunStatus
from aeos.workflows.domain.wait import WaitCondition, WaitKind


class AttemptStartError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("attempt_start_error", message)


class AttemptStartOutcome(StrEnum):
    STARTED = "started"
    ALREADY_STARTED = "already_started"
    NOT_READY = "not_ready"
    ALREADY_RUNNING = "already_running"
    RECOVERY_REQUIRED = "recovery_required"
    DENIED = "denied"
    BUDGET_EXHAUSTED = "budget_exhausted"
    AWAITING_APPROVAL = "awaiting_approval"


@dataclass(frozen=True, slots=True)
class StartNodeAttempt:
    node_run_id: NodeRunId
    actor: ActorRef
    capability: PermissionCapability
    constitution_version: VersionRef
    budget_id: BudgetId
    resource_id: ResourceId
    estimated_quantity: ResourceQuantity
    lease_owner: str
    lease_ttl: timedelta
    trace: TraceContext
    actor_roles: tuple[RoleId | RoleAssignmentId, ...] = field(default=())

    def __post_init__(self) -> None:
        if not isinstance(self.node_run_id, NodeRunId):
            raise AttemptStartError("node_run_id must be a NodeRunId")
        if not isinstance(self.actor, ActorRef):
            raise AttemptStartError("actor must be an ActorRef")
        if not isinstance(self.capability, PermissionCapability):
            raise AttemptStartError("capability must be a PermissionCapability")
        if not isinstance(self.estimated_quantity, ResourceQuantity) or (
            self.estimated_quantity.quantity <= 0
        ):
            raise AttemptStartError("estimated_quantity must be positive")
        if not isinstance(self.lease_owner, str) or not self.lease_owner.strip():
            raise AttemptStartError("lease_owner must not be blank")
        if not isinstance(self.lease_ttl, timedelta) or self.lease_ttl <= timedelta(0):
            raise AttemptStartError("lease_ttl must be a positive timedelta")
        if not isinstance(self.trace, TraceContext):
            raise AttemptStartError("trace must be a TraceContext")
        if self.trace.actor != self.actor:
            raise AttemptStartError("trace actor must be the requesting actor")


@dataclass(frozen=True, slots=True)
class AttemptStart:
    outcome: AttemptStartOutcome
    reason: str
    governance_decision: GovernanceDecision | None = None
    attempt: NodeAttempt | None = None
    lease: ExecutionLease | None = None
    reservation: Reservation | None = None
    approval_request: ApprovalRequest | None = None
    wait: WaitCondition | None = None


def approval_request_id_for(node_run_id: NodeRunId) -> ApprovalRequestId:
    return ApprovalRequestId(f"{node_run_id.value}:approval")


def approval_decision_id_for(request_id: ApprovalRequestId) -> ApprovalDecisionId:
    return ApprovalDecisionId(f"{request_id.value}:decision")


def wait_condition_id_for(node_run_id: NodeRunId) -> WaitConditionId:
    return WaitConditionId(f"{node_run_id.value}:wait")


def approval_correlation_key(request_id: ApprovalRequestId) -> str:
    return f"approval:{request_id.value}"


def start_node_attempt(
    store_factory: Callable[[], AttemptStartStore],
    clock: Clock,
    command: StartNodeAttempt,
) -> AttemptStart:
    if not isinstance(command, StartNodeAttempt):
        raise AttemptStartError("command must be a StartNodeAttempt")
    with store_factory() as store:
        now = clock.now()
        node_run = store.get_node_run(command.node_run_id)
        if node_run is None:
            raise AttemptStartError("node run does not exist")
        run = store.get_workflow_run(node_run.workflow_run_id)
        if run is None:
            raise AttemptStartError("workflow run does not exist")
        definition = store.get_workflow_definition(run.workflow_definition_id)
        if definition is None:
            raise AttemptStartError("workflow definition does not exist")
        attempts = sorted(
            store.list_attempts(node_run.node_run_id),
            key=lambda attempt: attempt.attempt_number,
        )

        for attempt in attempts:
            if (
                attempt.trace_context is not None
                and attempt.trace_context.idempotency_key
                == command.trace.idempotency_key
            ):
                return AttemptStart(
                    AttemptStartOutcome.ALREADY_STARTED,
                    "idempotency key already produced this attempt",
                    attempt=attempt,
                    lease=store.get_lease_for_attempt(attempt.node_attempt_id),
                )

        if run.status is WorkflowRunStatus.WAITING:
            return AttemptStart(
                AttemptStartOutcome.NOT_READY, "workflow run awaits a condition"
            )
        if run.status not in {WorkflowRunStatus.PENDING, WorkflowRunStatus.RUNNING}:
            return AttemptStart(AttemptStartOutcome.NOT_READY, "workflow run ended")
        if node_run.status is NodeRunStatus.WAITING:
            return AttemptStart(
                AttemptStartOutcome.NOT_READY, "node run awaits a condition"
            )
        if node_run.status is NodeRunStatus.PENDING:
            report = evaluate_readiness(
                definition, store.list_node_runs(run.workflow_run_id)
            )
            if node_run.node_definition_id not in report.ready:
                return AttemptStart(
                    AttemptStartOutcome.NOT_READY, "dependencies not satisfied"
                )
        elif node_run.status is NodeRunStatus.RUNNING:
            if not attempts:
                return AttemptStart(
                    AttemptStartOutcome.RECOVERY_REQUIRED,
                    "node run is RUNNING without any attempt",
                )
            last = attempts[-1]
            if last.status in {NodeAttemptStatus.RUNNING, NodeAttemptStatus.PENDING}:
                lease = store.get_lease_for_attempt(last.node_attempt_id)
                if lease is not None and lease.is_active_at(now):
                    return AttemptStart(
                        AttemptStartOutcome.ALREADY_RUNNING,
                        "an active lease owns the current attempt",
                        attempt=last,
                        lease=lease,
                    )
                return AttemptStart(
                    AttemptStartOutcome.RECOVERY_REQUIRED,
                    "current attempt has no active lease",
                    attempt=last,
                    lease=lease,
                )
            if last.status is NodeAttemptStatus.SUCCEEDED:
                return AttemptStart(
                    AttemptStartOutcome.NOT_READY,
                    "last attempt succeeded; node awaits completion",
                )
        else:
            return AttemptStart(AttemptStartOutcome.NOT_READY, "node run ended")

        number = attempts[-1].attempt_number + 1 if attempts else 1
        stem = f"{node_run.node_run_id.value}:attempt:{number}"
        rules = store.list_approval_rules(run.organization_id, command.capability)
        request_id = approval_request_id_for(node_run.node_run_id)
        request = store.get_approval_request(request_id) if rules else None
        approval: ApprovalDecisionId | None = None
        if request is not None and request.state is ApprovalRequestState.DECIDED:
            recorded = store.get_approval_decision(approval_decision_id_for(request_id))
            if (
                recorded is not None
                and recorded.decision is ApprovalDecisionResult.APPROVE
            ):
                approval = recorded.approval_decision_id
        decision = authorize_capability(
            decision_id=GovernanceDecisionId(
                f"{stem}:decision:{command.trace.idempotency_key.value}"
            ),
            organization_id=run.organization_id,
            actor=command.actor,
            capability=command.capability,
            grants=store.list_permission_grants(
                run.organization_id, command.capability
            ),
            constitution_version=command.constitution_version,
            at=now,
            trace=command.trace,
            actor_roles=command.actor_roles,
            approval_rules=rules,
            approval=approval,
        )
        if decision.result is GovernanceDecisionResult.REQUIRE_APPROVAL:
            if request is not None:
                return AttemptStart(
                    AttemptStartOutcome.AWAITING_APPROVAL,
                    f"approval request is {request.state.value}",
                    approval_request=request,
                )
            store.add_governance_decision(decision)
            return _park_for_approval(
                store, command, now, run, node_run, decision, rules
            )
        store.add_governance_decision(decision)
        if decision.result is not GovernanceDecisionResult.ALLOW:
            store.commit()
            return AttemptStart(
                AttemptStartOutcome.DENIED,
                decision.reason,
                governance_decision=decision,
            )

        budget = store.get_budget(command.budget_id)
        if budget is None or budget.organization_id != run.organization_id:
            raise AttemptStartError("budget does not exist for this organization")
        expires = now + command.lease_ttl
        try:
            reservation = reserve(
                reservation_id=ReservationId(f"{stem}:reservation"),
                budget=budget,
                resource_id=command.resource_id,
                quantity=command.estimated_quantity,
                existing=store.list_reservations(budget.budget_id),
                allocations=store.list_cost_allocations(budget.budget_id),
                at=now,
                trace=command.trace,
                expires_at=expires,
            )
        except (InsufficientBudget, BudgetLimitMismatch) as exc:
            store.commit()
            return AttemptStart(
                AttemptStartOutcome.BUDGET_EXHAUSTED,
                exc.message,
                governance_decision=decision,
            )

        if run.status is WorkflowRunStatus.PENDING:
            store.save_workflow_run(run.start(now))
        if node_run.status is NodeRunStatus.PENDING:
            store.save_node_run(node_run.start(now))
        attempt = NodeAttempt(
            NodeAttemptId(stem),
            node_run.node_run_id,
            number,
            NodeAttemptStatus.RUNNING,
            now,
            now,
            None,
            command.trace,
        )
        lease = ExecutionLease(
            ExecutionLeaseId(f"{stem}:lease"),
            attempt.node_attempt_id,
            command.lease_owner,
            now,
            expires,
        )
        store.add_reservation(reservation)
        store.add_attempt(attempt)
        store.add_lease(lease)
        store.commit()
        return AttemptStart(
            AttemptStartOutcome.STARTED,
            "attempt started under lease",
            governance_decision=decision,
            attempt=attempt,
            lease=lease,
            reservation=reservation,
        )


def _park_for_approval(
    store: AttemptStartStore,
    command: StartNodeAttempt,
    now: datetime,
    run: WorkflowRun,
    node_run: NodeRun,
    decision: GovernanceDecision,
    rules: tuple[ApprovalRule, ...],
) -> AttemptStart:
    rule = min(rules, key=lambda r: (r.approval_ttl, r.required_role_id.value))
    request_id = approval_request_id_for(node_run.node_run_id)
    expires = now + rule.approval_ttl
    request = ApprovalRequest(
        approval_request_id=request_id,
        organization_id=run.organization_id,
        requester=command.actor,
        capability=command.capability,
        reason=f"node {node_run.node_definition_id.value} requires approval",
        requested_at=now,
        expires_at=expires,
        constitution_version=command.constitution_version,
        policy_versions=decision.policy_versions,
        governance_decision_id=decision.governance_decision_id,
        required_role_id=rule.required_role_id,
        trace=command.trace,
    )
    wait = WaitCondition(
        wait_condition_id_for(node_run.node_run_id),
        run.workflow_run_id,
        node_run.node_run_id,
        WaitKind.APPROVAL,
        approval_correlation_key(request_id),
        now,
        expires,
    )
    if run.status is WorkflowRunStatus.PENDING:
        run = run.start(now)
    waiting = node_run.wait(now)
    store.save_node_run(waiting)
    others = [
        n
        for n in store.list_node_runs(run.workflow_run_id)
        if n.node_run_id != waiting.node_run_id
    ]
    definition = store.get_workflow_definition(run.workflow_definition_id)
    assert definition is not None
    report = evaluate_readiness(definition, (*others, waiting))
    if report.verdict is ReadinessVerdict.WAITING:
        run = run.wait(now)
    store.save_workflow_run(run)
    store.add_approval_request(request)
    store.add_wait_condition(wait)
    store.commit()
    return AttemptStart(
        AttemptStartOutcome.AWAITING_APPROVAL,
        decision.reason,
        governance_decision=decision,
        approval_request=request,
        wait=wait,
    )
