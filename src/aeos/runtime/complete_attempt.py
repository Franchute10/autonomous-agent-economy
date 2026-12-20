"""Finish one attempt: settle cost, release the lease, advance state (ECO-004).

Post-execution steps 8-13 of architecture section 15, as one unit of work:
record raw usage, price it with the named ``PricingVersion``, settle the
attempt's reservation (actual cost to the ledger, unused headroom returned),
mark the attempt succeeded or failed, release the lease and advance the node
and workflow runs from a fresh readiness evaluation.

Only the current lease owner, while the lease is active, may complete an
attempt; anything else is ``LEASE_LOST`` and left to recovery (RUN-005).
Completing an attempt twice returns ``ALREADY_COMPLETED`` without writes.
A failed attempt keeps its node RUNNING so ``start_node_attempt`` can retry,
unless ``final`` is set, which fails the node.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from aeos.core import (
    DomainError,
    NodeAttemptId,
    PricingVersionId,
    ReservationId,
    ResourceQuantity,
    TraceContext,
    UsageReportId,
)
from aeos.economics.domain.account import ResourceAccountType
from aeos.economics.domain.settlement import Settlement, UsageReport, settle
from aeos.runtime.executor import ExecutionOutcome
from aeos.runtime.ports import AttemptCompletionStore, Clock
from aeos.workflows.domain.attempt import NodeAttempt, NodeAttemptStatus
from aeos.workflows.domain.node_run import NodeRun, NodeRunStatus
from aeos.workflows.domain.readiness import ReadinessVerdict, evaluate_readiness
from aeos.workflows.domain.run import WorkflowRun, WorkflowRunStatus


class AttemptCompletionError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("attempt_completion_error", message)


class AttemptCompletionOutcome(StrEnum):
    COMPLETED = "completed"
    ALREADY_COMPLETED = "already_completed"
    LEASE_LOST = "lease_lost"


@dataclass(frozen=True, slots=True)
class CompleteNodeAttempt:
    node_attempt_id: NodeAttemptId
    lease_owner: str
    outcome: ExecutionOutcome
    usage: tuple[ResourceQuantity, ...]
    pricing_version_id: PricingVersionId
    trace: TraceContext
    final: bool = False
    provider_reference: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.node_attempt_id, NodeAttemptId):
            raise AttemptCompletionError("node_attempt_id must be a NodeAttemptId")
        if not isinstance(self.outcome, ExecutionOutcome):
            raise AttemptCompletionError("outcome must be an ExecutionOutcome")
        if not isinstance(self.pricing_version_id, PricingVersionId):
            raise AttemptCompletionError(
                "pricing_version_id must be a PricingVersionId"
            )
        if not isinstance(self.trace, TraceContext):
            raise AttemptCompletionError("trace must be a TraceContext")
        if not isinstance(self.final, bool):
            raise AttemptCompletionError("final must be a bool")


@dataclass(frozen=True, slots=True)
class AttemptCompletion:
    outcome: AttemptCompletionOutcome
    reason: str
    attempt: NodeAttempt | None = None
    node_run: NodeRun | None = None
    workflow_run: WorkflowRun | None = None
    settlement: Settlement | None = None


def complete_node_attempt(
    store_factory: Callable[[], AttemptCompletionStore],
    clock: Clock,
    command: CompleteNodeAttempt,
) -> AttemptCompletion:
    if not isinstance(command, CompleteNodeAttempt):
        raise AttemptCompletionError("command must be a CompleteNodeAttempt")
    with store_factory() as store:
        now = clock.now()
        attempt = store.get_attempt(command.node_attempt_id)
        if attempt is None:
            raise AttemptCompletionError("attempt does not exist")
        usage_id = UsageReportId(f"{attempt.node_attempt_id.value}:usage")
        if attempt.status in {
            NodeAttemptStatus.SUCCEEDED,
            NodeAttemptStatus.FAILED,
            NodeAttemptStatus.CANCELLED,
        }:
            if store.get_usage_report(usage_id) is None:
                raise AttemptCompletionError("attempt ended without settlement")
            return AttemptCompletion(
                AttemptCompletionOutcome.ALREADY_COMPLETED,
                "attempt was already completed and settled",
                attempt=attempt,
            )
        if attempt.status is not NodeAttemptStatus.RUNNING:
            raise AttemptCompletionError("only a RUNNING attempt can be completed")

        lease = store.get_lease_for_attempt(attempt.node_attempt_id)
        if (
            lease is None
            or lease.owner != command.lease_owner
            or not lease.is_active_at(now)
        ):
            return AttemptCompletion(
                AttemptCompletionOutcome.LEASE_LOST,
                "caller does not hold an active lease; recovery must decide",
                attempt=attempt,
            )

        node_run = store.get_node_run(attempt.node_run_id)
        if node_run is None or node_run.status is not NodeRunStatus.RUNNING:
            raise AttemptCompletionError("attempt's node run is not RUNNING")
        run = store.get_workflow_run(node_run.workflow_run_id)
        if run is None:
            raise AttemptCompletionError("workflow run does not exist")
        definition = store.get_workflow_definition(run.workflow_definition_id)
        if definition is None:
            raise AttemptCompletionError("workflow definition does not exist")
        reservation = store.get_reservation(
            ReservationId(f"{attempt.node_attempt_id.value}:reservation")
        )
        if reservation is None:
            raise AttemptCompletionError("attempt has no reservation")
        pricing = store.get_pricing_version(command.pricing_version_id)
        if pricing is None:
            raise AttemptCompletionError("pricing version does not exist")
        available = store.get_resource_account(
            run.organization_id, reservation.resource_id, ResourceAccountType.AVAILABLE
        )
        consumed = store.get_resource_account(
            run.organization_id, reservation.resource_id, ResourceAccountType.CONSUMED
        )
        if available is None or consumed is None:
            raise AttemptCompletionError(
                "AVAILABLE and CONSUMED accounts are required for settlement"
            )

        report = UsageReport(
            usage_id,
            run.organization_id,
            attempt.node_attempt_id,
            command.usage,
            now,
            command.trace,
            command.provider_reference,
        )
        settlement = settle(
            reservation=reservation,
            report=report,
            pricing=pricing,
            available_account=available,
            consumed_account=consumed,
            at=now,
            trace=command.trace,
        )

        succeeded = command.outcome is ExecutionOutcome.SUCCEEDED
        finished = attempt.succeed(now) if succeeded else attempt.fail(now)
        new_node_run = node_run
        if succeeded:
            new_node_run = node_run.succeed(now)
        elif command.final:
            new_node_run = node_run.fail(now)

        new_run = run
        if new_node_run is not node_run:
            node_runs = tuple(
                new_node_run if n.node_run_id == node_run.node_run_id else n
                for n in store.list_node_runs(run.workflow_run_id)
            )
            verdict = evaluate_readiness(definition, node_runs).verdict
            if run.status is WorkflowRunStatus.RUNNING:
                if verdict is ReadinessVerdict.COMPLETED:
                    new_run = run.succeed(now)
                elif verdict is ReadinessVerdict.FAILED:
                    new_run = run.fail(now)
                elif verdict is ReadinessVerdict.WAITING:
                    new_run = run.wait(now)

        store.add_usage_report(report)
        if settlement.transaction is not None:
            store.add_transaction(settlement.transaction)
        store.add_cost_allocation(settlement.cost_allocation)
        store.save_reservation(settlement.reservation)
        store.save_attempt(finished)
        store.save_lease(lease.release(command.lease_owner, now))
        if new_node_run is not node_run:
            store.save_node_run(new_node_run)
        if new_run is not run:
            store.save_workflow_run(new_run)
        store.commit()
        return AttemptCompletion(
            AttemptCompletionOutcome.COMPLETED,
            "attempt settled and state advanced",
            attempt=finished,
            node_run=new_node_run,
            workflow_run=new_run,
            settlement=settlement,
        )
