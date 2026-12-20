"""RUN-003: a node waits for human approval and resumes without repeating work."""

from datetime import timedelta

import pytest

from aeos.core import (
    ActorKind,
    ActorRef,
    ApprovalDecisionId,
    ApprovalRequestId,
    GovernanceDecisionId,
    NodeRunId,
    OrganizationId,
    RoleId,
    VersionRef,
    WaitConditionId,
)
from aeos.governance.domain.approval import (
    ApprovalDecisionResult,
    ApprovalRequestState,
)
from aeos.governance.domain.authorization import ApprovalRule, authorize_capability
from aeos.governance.domain.decision import GovernanceDecisionResult
from aeos.infrastructure.runtime import InMemoryAttemptStore, InMemoryRuntimeState
from aeos.runtime import (
    ApprovalHandled,
    ApprovalOutcome,
    AttemptStartOutcome,
    DecideApproval,
    InboxDisposition,
    InboxEvent,
    InvalidInboxEvent,
    ResumeError,
    decide_approval,
    expire_waits,
)
from aeos.workflows import (
    InvalidWaitCondition,
    NodeRunStatus,
    WaitCondition,
    WaitKind,
    WaitState,
    WorkflowRunStatus,
)

from runtime_fixtures import (
    AGENT,
    CAP,
    CONSTITUTION,
    ORG,
    RUN,
    T0,
    FixedClock,
    command,
    grant,
    run,
    state,
    trace,
)

APPROVER_ROLE = RoleId("role-approver")
APPROVER = ActorRef(OrganizationId("human-1"), ActorKind.HUMAN)
RULE_POLICY = VersionRef("approval-policy", "1")
REQUEST = ApprovalRequestId("nr-a:approval")
TTL = timedelta(hours=1)


def rule() -> ApprovalRule:
    return ApprovalRule(ORG, CAP, APPROVER_ROLE, RULE_POLICY, TTL)


def guarded_state() -> InMemoryRuntimeState:
    s = state()
    s.approval_rules.append(rule())
    return s


def decide(
    s: InMemoryRuntimeState,
    *,
    event: str = "evt-1",
    result: ApprovalDecisionResult = ApprovalDecisionResult.APPROVE,
    roles: tuple[RoleId, ...] = (APPROVER_ROLE,),
    minutes: int = 10,
    request: ApprovalRequestId = REQUEST,
) -> ApprovalHandled:
    return decide_approval(
        lambda: InMemoryAttemptStore(s),
        FixedClock(T0 + timedelta(minutes=minutes)),
        DecideApproval(
            event_id=event,
            approval_request_id=request,
            decided_by=APPROVER,
            decision=result,
            reason="looks right",
            trace=trace(f"decide-{event}", APPROVER),
            decider_roles=roles,
        ),
    )


def parked() -> InMemoryRuntimeState:
    s = guarded_state()
    started = run(s, command())
    assert started.outcome is AttemptStartOutcome.AWAITING_APPROVAL
    return s


# -- authorization ------------------------------------------------------------
def test_matching_rule_turns_allow_into_require_approval() -> None:
    decision = authorize_capability(
        decision_id=GovernanceDecisionId("d-1"),
        organization_id=ORG,
        actor=AGENT,
        capability=CAP,
        grants=(grant(),),
        constitution_version=CONSTITUTION,
        at=T0,
        trace=trace(),
        approval_rules=(rule(),),
    )
    assert decision.result is GovernanceDecisionResult.REQUIRE_APPROVAL
    assert RULE_POLICY in decision.policy_versions
    assert "role-approver" in decision.reason


def test_recorded_approval_allows() -> None:
    decision = authorize_capability(
        decision_id=GovernanceDecisionId("d-1"),
        organization_id=ORG,
        actor=AGENT,
        capability=CAP,
        grants=(grant(),),
        constitution_version=CONSTITUTION,
        at=T0,
        trace=trace(),
        approval_rules=(rule(),),
        approval=ApprovalDecisionId("ad-1"),
    )
    assert decision.result is GovernanceDecisionResult.ALLOW
    assert "ad-1" in decision.reason


def test_rule_without_grant_still_denies() -> None:
    decision = authorize_capability(
        decision_id=GovernanceDecisionId("d-1"),
        organization_id=ORG,
        actor=AGENT,
        capability=CAP,
        grants=(),
        constitution_version=CONSTITUTION,
        at=T0,
        trace=trace(),
        approval_rules=(rule(),),
    )
    assert decision.result is GovernanceDecisionResult.DENY
    assert decision.policy_versions == ()


def test_rule_for_other_capability_is_ignored() -> None:
    other = ApprovalRule(ORG, type(CAP)("other.cap"), APPROVER_ROLE, RULE_POLICY, TTL)
    decision = authorize_capability(
        decision_id=GovernanceDecisionId("d-1"),
        organization_id=ORG,
        actor=AGENT,
        capability=CAP,
        grants=(grant(),),
        constitution_version=CONSTITUTION,
        at=T0,
        trace=trace(),
        approval_rules=(other,),
    )
    assert decision.result is GovernanceDecisionResult.ALLOW


# -- park ---------------------------------------------------------------------
def test_start_parks_node_and_workflow_without_reserving() -> None:
    s = guarded_state()
    started = run(s, command())
    assert started.outcome is AttemptStartOutcome.AWAITING_APPROVAL
    assert started.attempt is None and started.reservation is None
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.WAITING
    assert s.runs[RUN].status is WorkflowRunStatus.WAITING
    assert s.runs[RUN].started_at is not None
    assert s.reservations == {} and s.attempts == {}
    request = s.approval_requests[REQUEST]
    assert request.state is ApprovalRequestState.PENDING
    assert request.required_role_id == APPROVER_ROLE
    assert request.expires_at == T0 + timedelta(minutes=1) + TTL
    wait = s.waits[WaitConditionId("nr-a:wait")]
    assert wait.state is WaitState.ACTIVE
    assert wait.kind is WaitKind.APPROVAL
    assert wait.deadline == request.expires_at
    (decision,) = s.decisions.values()
    assert decision.result is GovernanceDecisionResult.REQUIRE_APPROVAL


def test_waiting_node_is_not_started_again() -> None:
    s = parked()
    commits = s.commits
    again = run(s, command(key="idem-2"))
    assert again.outcome is AttemptStartOutcome.NOT_READY
    assert s.commits == commits
    assert len(s.decisions) == 1


# -- approve ------------------------------------------------------------------
def test_approval_resumes_and_next_start_runs_under_allow() -> None:
    s = parked()
    handled = decide(s)
    assert handled.outcome is ApprovalOutcome.RESUMED
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.PENDING
    assert s.runs[RUN].status is WorkflowRunStatus.RUNNING
    assert s.approval_requests[REQUEST].state is ApprovalRequestState.DECIDED
    assert s.waits[WaitConditionId("nr-a:wait")].state is WaitState.SATISFIED
    assert s.inbox["evt-1"].disposition is InboxDisposition.APPLIED

    started = run(s, command(key="idem-2"), T0 + timedelta(minutes=11))
    assert started.outcome is AttemptStartOutcome.STARTED
    assert started.governance_decision is not None
    assert started.governance_decision.result is GovernanceDecisionResult.ALLOW
    assert RULE_POLICY in started.governance_decision.policy_versions
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.RUNNING


def test_duplicate_callback_changes_nothing() -> None:
    s = parked()
    decide(s)
    commits = s.commits
    again = decide(s, minutes=12)
    assert again.outcome is ApprovalOutcome.DUPLICATE
    assert s.commits == commits
    assert len(s.approval_decisions) == 1


def test_second_distinct_callback_is_late() -> None:
    s = parked()
    decide(s)
    late = decide(s, event="evt-2", result=ApprovalDecisionResult.DENY)
    assert late.outcome is ApprovalOutcome.LATE
    assert s.inbox["evt-2"].disposition is InboxDisposition.IGNORED_LATE
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.PENDING


def test_decider_without_required_role_is_rejected() -> None:
    s = parked()
    rejected = decide(s, roles=(RoleId("role-other"),))
    assert rejected.outcome is ApprovalOutcome.UNAUTHORIZED
    assert s.inbox["evt-1"].disposition is InboxDisposition.REJECTED_UNAUTHORIZED
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.WAITING
    assert s.approval_decisions == {}
    # the same event id cannot be replayed with a better role
    assert decide(s).outcome is ApprovalOutcome.DUPLICATE
    assert decide(s, event="evt-2").outcome is ApprovalOutcome.RESUMED


def test_unknown_request_is_unmatched() -> None:
    s = parked()
    unmatched = decide(s, request=ApprovalRequestId("nr-z:approval"))
    assert unmatched.outcome is ApprovalOutcome.UNMATCHED
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.WAITING


# -- deny and timeout ---------------------------------------------------------
def test_denial_cancels_node_and_fails_workflow() -> None:
    s = parked()
    denied = decide(s, result=ApprovalDecisionResult.DENY)
    assert denied.outcome is ApprovalOutcome.DENIED
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.CANCELLED
    assert s.runs[RUN].status is WorkflowRunStatus.FAILED
    assert s.waits[WaitConditionId("nr-a:wait")].state is WaitState.CANCELLED
    assert s.reservations == {}


def test_deadline_expires_request_and_fails_workflow() -> None:
    s = parked()
    store = lambda: InMemoryAttemptStore(s)  # noqa: E731
    assert expire_waits(store, FixedClock(T0 + timedelta(minutes=30))) == ()
    closed = expire_waits(store, FixedClock(T0 + timedelta(hours=2)))
    assert [w.state for w in closed] == [WaitState.TIMED_OUT]
    assert s.approval_requests[REQUEST].state is ApprovalRequestState.EXPIRED
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.CANCELLED
    assert s.runs[RUN].status is WorkflowRunStatus.FAILED
    assert expire_waits(store, FixedClock(T0 + timedelta(hours=3))) == ()
    late = decide(s, minutes=200)
    assert late.outcome is ApprovalOutcome.LATE


def test_callback_after_deadline_but_before_sweep_is_late() -> None:
    s = parked()
    late = decide(s, minutes=90)
    assert late.outcome is ApprovalOutcome.LATE
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.WAITING


def test_committed_request_is_not_mutated_by_a_discarded_decision() -> None:
    s = parked()
    original = s.approval_requests[REQUEST]

    class Exploding(InMemoryAttemptStore):
        def commit(self) -> None:
            raise RuntimeError("crash before commit")

    with pytest.raises(RuntimeError):
        decide_approval(
            lambda: Exploding(s),
            FixedClock(T0 + timedelta(minutes=10)),
            DecideApproval(
                event_id="evt-1",
                approval_request_id=REQUEST,
                decided_by=APPROVER,
                decision=ApprovalDecisionResult.APPROVE,
                reason="ok",
                trace=trace("decide", APPROVER),
                decider_roles=(APPROVER_ROLE,),
            ),
        )
    assert original.state is ApprovalRequestState.PENDING
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.WAITING
    assert s.inbox == {}


# -- contracts ----------------------------------------------------------------
def test_decide_command_requires_matching_trace_actor() -> None:
    with pytest.raises(ResumeError):
        DecideApproval(
            event_id="evt",
            approval_request_id=REQUEST,
            decided_by=APPROVER,
            decision=ApprovalDecisionResult.APPROVE,
            reason="ok",
            trace=trace(),
        )


def test_inbox_event_rejects_blank_ids() -> None:
    with pytest.raises(InvalidInboxEvent):
        InboxEvent(" ", "k", T0, InboxDisposition.APPLIED)


def test_wait_condition_closes_once_and_respects_deadline() -> None:
    wait = WaitCondition(
        WaitConditionId("w"),
        RUN,
        NodeRunId("nr-a"),
        WaitKind.APPROVAL,
        "approval:x",
        T0,
        T0 + TTL,
    )
    with pytest.raises(InvalidWaitCondition):
        wait.satisfy(T0 + TTL, "too late")
    with pytest.raises(InvalidWaitCondition):
        wait.time_out(T0 + timedelta(minutes=5))
    done = wait.satisfy(T0 + timedelta(minutes=5), "ok")
    with pytest.raises(InvalidWaitCondition):
        done.cancel(T0 + timedelta(minutes=6), "again")
    with pytest.raises(InvalidWaitCondition):
        WaitCondition(
            WaitConditionId("w"),
            RUN,
            NodeRunId("nr-a"),
            WaitKind.APPROVAL,
            "approval:x",
            T0,
            T0,
        )


def test_parking_one_branch_keeps_workflow_running_while_another_runs() -> None:
    from dataclasses import replace

    from aeos.core import PermissionGrantId, WorkflowDefinitionId
    from aeos.governance.domain.permission import PermissionCapability
    from aeos.workflows import NodeDefinition, NodeKind, NodeRun, WorkflowDefinition

    from runtime_fixtures import DEFINITION, nid

    other_cap = PermissionCapability("node.free")
    parallel = WorkflowDefinition(
        WorkflowDefinitionId("wd-1"),
        ORG,
        VersionRef("workflow", "2"),
        "parallel",
        (
            NodeDefinition(nid("a"), "a", NodeKind.ACTION),
            NodeDefinition(nid("b"), "b", NodeKind.END),
        ),
        (),
        (nid("a"), nid("b")),
    )
    s = guarded_state()
    s.definitions[DEFINITION.workflow_definition_id] = parallel
    s.grants.append(
        grant(permission_grant_id=PermissionGrantId("g-2"), capability=other_cap)
    )
    free = run(s, replace(command("b"), capability=other_cap))
    assert free.outcome is AttemptStartOutcome.STARTED
    held = run(s, command("a", key="idem-2"))
    assert held.outcome is AttemptStartOutcome.AWAITING_APPROVAL
    assert s.runs[RUN].status is WorkflowRunStatus.RUNNING
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.WAITING
    assert isinstance(s.node_runs[NodeRunId("nr-b")], NodeRun)
