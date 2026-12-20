"""WAIT/RESUME for human approval (AEOS-RUN-003).

``start_node_attempt`` parks a node as WAITING when governance requires an
approval. This module closes that wait exactly once:

* ``decide_approval`` applies one approval callback. Every callback is first
  recorded in the durable inbox by its ``event_id``; a duplicate returns the
  original disposition and changes nothing, a late, unmatched or unauthorized
  callback is retained and classified but never resumes work. An APPROVE
  satisfies the wait and returns the node to PENDING so the scheduler can
  start it again (``start_node_attempt`` then finds the recorded approval and
  governance allows). A DENY cancels the node and re-evaluates the workflow.
* ``expire_waits`` times out every wait past its deadline: the approval
  request expires, the node is cancelled and the workflow re-evaluated.

Both run as one unit of work each and derive identities from the node run, so
a replay cannot create a second decision or resume twice.
"""

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from aeos.core import (
    ActorRef,
    ApprovalRequestId,
    DomainError,
    RoleId,
    TraceContext,
    VersionRef,
)
from aeos.governance.domain.approval import (
    ApprovalDecision,
    ApprovalDecisionResult,
    ApprovalRequest,
    ApprovalRequestState,
)
from aeos.runtime.inbox import InboxDisposition, InboxEvent
from aeos.runtime.ports import Clock, WaitResumeStore
from aeos.runtime.start_attempt import (
    approval_correlation_key,
    approval_decision_id_for,
    approval_request_id_for,
)
from aeos.workflows.domain.node_run import NodeRun
from aeos.workflows.domain.readiness import ReadinessVerdict, evaluate_readiness
from aeos.workflows.domain.run import WorkflowRun, WorkflowRunStatus
from aeos.workflows.domain.wait import WaitCondition, WaitState


class ResumeError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("resume_error", message)


class ApprovalOutcome(StrEnum):
    RESUMED = "resumed"
    DENIED = "denied"
    DUPLICATE = "duplicate"
    LATE = "late"
    UNMATCHED = "unmatched"
    UNAUTHORIZED = "unauthorized"


@dataclass(frozen=True, slots=True)
class DecideApproval:
    event_id: str
    approval_request_id: ApprovalRequestId
    decided_by: ActorRef
    decision: ApprovalDecisionResult
    reason: str
    trace: TraceContext
    decider_roles: tuple[RoleId, ...] = field(default=())
    constitution_version: VersionRef | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ResumeError("event_id must not be blank")
        if not isinstance(self.approval_request_id, ApprovalRequestId):
            raise ResumeError("approval_request_id must be an ApprovalRequestId")
        if not isinstance(self.decided_by, ActorRef):
            raise ResumeError("decided_by must be an ActorRef")
        if not isinstance(self.decision, ApprovalDecisionResult):
            raise ResumeError("decision must be an ApprovalDecisionResult")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ResumeError("reason must not be blank")
        if not isinstance(self.trace, TraceContext):
            raise ResumeError("trace must be a TraceContext")
        if self.trace.actor != self.decided_by:
            raise ResumeError("trace actor must be the deciding actor")


@dataclass(frozen=True, slots=True)
class ApprovalHandled:
    outcome: ApprovalOutcome
    reason: str
    inbox_event: InboxEvent
    approval_decision: ApprovalDecision | None = None
    wait: WaitCondition | None = None
    node_run: NodeRun | None = None
    workflow_run: WorkflowRun | None = None


_DISPOSITION_OUTCOME = {
    InboxDisposition.IGNORED_LATE: ApprovalOutcome.LATE,
    InboxDisposition.IGNORED_UNMATCHED: ApprovalOutcome.UNMATCHED,
    InboxDisposition.REJECTED_UNAUTHORIZED: ApprovalOutcome.UNAUTHORIZED,
}


def decide_approval(
    store_factory: Callable[[], WaitResumeStore],
    clock: Clock,
    command: DecideApproval,
) -> ApprovalHandled:
    if not isinstance(command, DecideApproval):
        raise ResumeError("command must be a DecideApproval")
    key = approval_correlation_key(command.approval_request_id)
    with store_factory() as store:
        now = clock.now()
        seen = store.get_inbox_event(command.event_id)
        if seen is not None:
            return ApprovalHandled(
                ApprovalOutcome.DUPLICATE,
                f"event already recorded as {seen.disposition.value}",
                seen,
            )

        def classify(disposition: InboxDisposition, reason: str) -> ApprovalHandled:
            event = InboxEvent(command.event_id, key, now, disposition)
            store.add_inbox_event(event)
            store.commit()
            return ApprovalHandled(_DISPOSITION_OUTCOME[disposition], reason, event)

        request = store.get_approval_request(command.approval_request_id)
        wait = store.get_wait_by_correlation(key)
        if request is None or wait is None:
            return classify(
                InboxDisposition.IGNORED_UNMATCHED, "no approval wait matches"
            )
        if (
            request.required_role_id is not None
            and request.required_role_id not in command.decider_roles
        ):
            return classify(
                InboxDisposition.REJECTED_UNAUTHORIZED,
                f"decider lacks role {request.required_role_id.value}",
            )
        if (
            wait.state is not WaitState.ACTIVE
            or request.state is not ApprovalRequestState.PENDING
            or (wait.deadline is not None and now >= wait.deadline)
        ):
            return classify(InboxDisposition.IGNORED_LATE, "approval wait is closed")

        decision = ApprovalDecision(
            approval_decision_id=approval_decision_id_for(request.approval_request_id),
            approval_request_id=request.approval_request_id,
            organization_id=request.organization_id,
            decision=command.decision,
            decided_by=command.decided_by,
            reason=command.reason,
            decided_at=now,
            constitution_version=command.constitution_version,
            policy_versions=request.policy_versions,
            trace=command.trace,
        )
        decided = _decide(request, decision)
        node_run, run = _load(store, wait)
        actor = command.decided_by.actor_id.value
        if command.decision is ApprovalDecisionResult.APPROVE:
            closed = wait.satisfy(now, f"approved by {actor}")
            new_node = node_run.resume(now)
            outcome = ApprovalOutcome.RESUMED
        else:
            closed = wait.cancel(now, f"denied by {actor}")
            new_node = node_run.cancel(now)
            outcome = ApprovalOutcome.DENIED
        new_run = _reconcile_run(store, run, new_node, now)

        event = InboxEvent(command.event_id, key, now, InboxDisposition.APPLIED)
        store.add_inbox_event(event)
        store.add_approval_decision(decision)
        store.save_approval_request(decided)
        store.save_wait_condition(closed)
        store.save_node_run(new_node)
        store.save_workflow_run(new_run)
        store.commit()
        return ApprovalHandled(
            outcome,
            closed.resolution or outcome.value,
            event,
            approval_decision=decision,
            wait=closed,
            node_run=new_node,
            workflow_run=new_run,
        )


def expire_waits(
    store_factory: Callable[[], WaitResumeStore], clock: Clock
) -> tuple[WaitCondition, ...]:
    """Time out every ACTIVE wait whose deadline has passed."""
    with store_factory() as store:
        now = clock.now()
        closed: list[WaitCondition] = []
        for wait in store.list_due_waits(now):
            if not wait.is_due_at(now):
                continue
            timed_out = wait.time_out(now)
            request = store.get_approval_request(
                approval_request_id_for(wait.node_run_id)
            )
            if request is not None and request.state is ApprovalRequestState.PENDING:
                expired = copy.copy(request)
                expired.expire(now)
                store.save_approval_request(expired)
            node_run, run = _load(store, wait)
            new_node = node_run.cancel(now)
            store.save_node_run(new_node)
            store.save_workflow_run(_reconcile_run(store, run, new_node, now))
            store.save_wait_condition(timed_out)
            closed.append(timed_out)
        if closed:
            store.commit()
        return tuple(closed)


def _decide(request: ApprovalRequest, decision: ApprovalDecision) -> ApprovalRequest:
    decided = copy.copy(request)
    decided.record_decision(decision)
    return decided


def _load(store: WaitResumeStore, wait: WaitCondition) -> tuple[NodeRun, WorkflowRun]:
    node_run = store.get_node_run(wait.node_run_id)
    run = store.get_workflow_run(wait.workflow_run_id)
    if node_run is None or run is None:
        raise ResumeError("wait refers to a missing node or workflow run")
    return node_run, run


def _reconcile_run(
    store: WaitResumeStore, run: WorkflowRun, changed: NodeRun, now: datetime
) -> WorkflowRun:
    definition = store.get_workflow_definition(run.workflow_definition_id)
    if definition is None:
        raise ResumeError("workflow definition does not exist")
    node_runs = tuple(
        changed if n.node_run_id == changed.node_run_id else n
        for n in store.list_node_runs(run.workflow_run_id)
    )
    verdict = evaluate_readiness(definition, node_runs).verdict
    if verdict is ReadinessVerdict.FAILED and run.status in {
        WorkflowRunStatus.RUNNING,
        WorkflowRunStatus.WAITING,
    }:
        return run.fail(now)
    if run.status is WorkflowRunStatus.WAITING and verdict in {
        ReadinessVerdict.ADVANCEABLE,
        ReadinessVerdict.COMPLETED,
    }:
        return run.resume(now)
    if run.status is WorkflowRunStatus.RUNNING and verdict is ReadinessVerdict.WAITING:
        return run.wait(now)
    return run
