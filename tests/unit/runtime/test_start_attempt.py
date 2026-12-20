"""RUN-002: governance -> reservation -> attempt + lease in one unit of work."""

from datetime import datetime, timedelta, timezone

import pytest

from aeos.core import (
    ActorKind,
    ActorRef,
    BudgetId,
    CorrelationId,
    EdgeDefinitionId,
    ExecutionLeaseId,
    GovernanceDecisionId,
    IdempotencyKey,
    NodeAttemptId,
    NodeDefinitionId,
    NodeRunId,
    OrganizationId,
    PermissionGrantId,
    ReservationId,
    ResourceId,
    ResourceQuantity,
    RoleId,
    TraceContext,
    VersionRef,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.economics.domain.availability import available_quantity, reserve
from aeos.economics.domain.budget import Budget, BudgetLimit
from aeos.economics.domain.errors import InsufficientBudget
from aeos.governance.domain.authorization import authorize_capability
from aeos.governance.domain.decision import GovernanceDecisionResult
from aeos.governance.domain.permission import (
    PermissionCapability,
    PermissionGrant,
    PermissionScope,
)
from aeos.infrastructure.runtime import InMemoryAttemptStore, InMemoryRuntimeState
from aeos.runtime import (
    AttemptStartError,
    AttemptStartOutcome,
    StartNodeAttempt,
    start_node_attempt,
)
from aeos.workflows import (
    EdgeDefinition,
    ExecutionLease,
    InvalidExecutionLease,
    NodeAttemptStatus,
    NodeDefinition,
    NodeKind,
    NodeRun,
    NodeRunStatus,
    WorkflowDefinition,
    WorkflowRun,
    WorkflowRunStatus,
)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
ORG = OrganizationId("org-1")
AGENT = ActorRef(OrganizationId("agent-1"), ActorKind.AGENT)
CAP = PermissionCapability("node.execute")
CONSTITUTION = VersionRef("constitution", "1")
BUDGET = BudgetId("budget-1")
CREDITS = ResourceId("credits")
RUN = WorkflowRunId("wr-1")


def trace(key: str = "idem-1", actor: ActorRef = AGENT) -> TraceContext:
    return TraceContext(actor, CorrelationId("corr-1"), IdempotencyKey(key))


def grant(grantee: object = AGENT, **kw: object) -> PermissionGrant:
    values: dict[str, object] = dict(
        permission_grant_id=PermissionGrantId("g-1"),
        organization_id=ORG,
        grantee=grantee,
        capability=CAP,
        scope=PermissionScope(),
        policy_version=VersionRef("policy", "1"),
        constitution_version=CONSTITUTION,
        valid_from=T0,
        valid_until=T0 + timedelta(days=1),
        created_at=T0,
        trace=trace(),
    )
    values.update(kw)
    return PermissionGrant(**values)  # type: ignore[arg-type]


def budget(limit: str = "10") -> Budget:
    return Budget(
        BUDGET,
        ORG,
        "pilot",
        (
            BudgetLimit(
                CREDITS,
                ResourceQuantity(limit, "credit"),
                T0,
                T0 + timedelta(days=30),
            ),
        ),
        T0,
        T0 + timedelta(days=30),
        trace(),
    )


def nid(name: str) -> NodeDefinitionId:
    return NodeDefinitionId(name)


DEFINITION = WorkflowDefinition(
    WorkflowDefinitionId("wd-1"),
    ORG,
    VersionRef("workflow", "1"),
    "two-step",
    (
        NodeDefinition(nid("a"), "a", NodeKind.ACTION),
        NodeDefinition(nid("b"), "b", NodeKind.END),
    ),
    (EdgeDefinition(EdgeDefinitionId("e1"), nid("a"), nid("b")),),
    (nid("a"),),
)


class FixedClock:
    def __init__(self, now: datetime) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current


def state(
    limit: str = "10", grants: tuple[PermissionGrant, ...] | None = None
) -> InMemoryRuntimeState:
    s = InMemoryRuntimeState()
    s.definitions[DEFINITION.workflow_definition_id] = DEFINITION
    s.runs[RUN] = WorkflowRun(
        RUN, ORG, DEFINITION.workflow_definition_id, WorkflowRunStatus.PENDING, T0
    )
    for name in "ab":
        s.node_runs[NodeRunId(f"nr-{name}")] = NodeRun(
            NodeRunId(f"nr-{name}"), RUN, nid(name), NodeRunStatus.PENDING, T0
        )
    s.grants.extend(grants if grants is not None else (grant(),))
    s.budgets[BUDGET] = budget(limit)
    return s


def command(node: str = "a", key: str = "idem-1", qty: str = "4") -> StartNodeAttempt:
    return StartNodeAttempt(
        node_run_id=NodeRunId(f"nr-{node}"),
        actor=AGENT,
        capability=CAP,
        constitution_version=CONSTITUTION,
        budget_id=BUDGET,
        resource_id=CREDITS,
        estimated_quantity=ResourceQuantity(qty, "credit"),
        lease_owner="worker-1",
        lease_ttl=timedelta(minutes=5),
        trace=trace(key),
    )


def run(s: InMemoryRuntimeState, cmd: StartNodeAttempt, at: datetime | None = None):  # type: ignore[no-untyped-def]
    return start_node_attempt(
        lambda: InMemoryAttemptStore(s),
        FixedClock(at or T0 + timedelta(minutes=1)),
        cmd,
    )


# --- ExecutionLease ---------------------------------------------------------


def lease(**kw: object) -> ExecutionLease:
    values: dict[str, object] = dict(
        execution_lease_id=ExecutionLeaseId("l-1"),
        node_attempt_id=NodeAttemptId("na-1"),
        owner="worker-1",
        acquired_at=T0,
        expires_at=T0 + timedelta(minutes=5),
    )
    values.update(kw)
    return ExecutionLease(**values)  # type: ignore[arg-type]


def test_lease_is_active_until_expiry_and_renewable_only_by_owner() -> None:
    current = lease()
    assert current.is_active_at(T0 + timedelta(minutes=4))
    assert current.is_expired_at(T0 + timedelta(minutes=5))
    renewed = current.renew(
        "worker-1", T0 + timedelta(minutes=1), T0 + timedelta(minutes=9)
    )
    assert renewed.is_active_at(T0 + timedelta(minutes=8))
    with pytest.raises(InvalidExecutionLease):
        current.renew("worker-2", T0 + timedelta(minutes=1), T0 + timedelta(minutes=9))
    with pytest.raises(InvalidExecutionLease):
        current.renew("worker-1", T0 + timedelta(minutes=6), T0 + timedelta(minutes=9))


def test_released_lease_is_inactive_and_cannot_be_released_twice() -> None:
    released = lease().release("worker-1", T0 + timedelta(minutes=1))
    assert not released.is_active_at(T0 + timedelta(minutes=2))
    assert not released.is_expired_at(T0 + timedelta(minutes=10))
    with pytest.raises(InvalidExecutionLease):
        released.release("worker-1", T0 + timedelta(minutes=2))


@pytest.mark.parametrize(
    "kw",
    [
        {"owner": " "},
        {"expires_at": T0},
        {"acquired_at": datetime(2026, 1, 1)},
        {"released_at": T0 - timedelta(seconds=1)},
    ],
)
def test_invalid_leases_are_rejected(kw: dict[str, object]) -> None:
    with pytest.raises(InvalidExecutionLease):
        lease(**kw)


# --- authorization ------------------------------------------------------------


def decide(grants: list[PermissionGrant], **kw: object):  # type: ignore[no-untyped-def]
    values: dict[str, object] = dict(
        decision_id=GovernanceDecisionId("d-1"),
        organization_id=ORG,
        actor=AGENT,
        capability=CAP,
        grants=grants,
        constitution_version=CONSTITUTION,
        at=T0 + timedelta(hours=1),
        trace=trace(),
    )
    values.update(kw)
    return authorize_capability(**values)  # type: ignore[arg-type]


def test_direct_grant_allows_and_records_policy_version() -> None:
    decision = decide([grant()])
    assert decision.result is GovernanceDecisionResult.ALLOW
    assert decision.policy_versions == (VersionRef("policy", "1"),)
    assert "g-1" in decision.reason


def test_role_grant_allows_only_when_actor_holds_the_role() -> None:
    role_grant = grant(grantee=RoleId("seller"))
    assert decide([role_grant]).result is GovernanceDecisionResult.DENY
    allowed = decide([role_grant], actor_roles=(RoleId("seller"),))
    assert allowed.result is GovernanceDecisionResult.ALLOW


@pytest.mark.parametrize(
    "bad",
    [
        grant(capability=PermissionCapability("other")),
        grant(organization_id=OrganizationId("org-2")),
        grant(valid_until=T0 + timedelta(minutes=30)),
        grant(grantee=ActorRef(OrganizationId("agent-2"), ActorKind.AGENT)),
    ],
)
def test_non_matching_grants_deny(bad: PermissionGrant) -> None:
    decision = decide([bad])
    assert decision.result is GovernanceDecisionResult.DENY
    assert decision.policy_versions == ()


# --- availability ---------------------------------------------------------------


def test_reservations_consume_availability_until_released() -> None:
    first = reserve(
        reservation_id=ReservationId("r-1"),
        budget=budget(),
        resource_id=CREDITS,
        quantity=ResourceQuantity("6", "credit"),
        existing=(),
        at=T0,
        trace=trace(),
        expires_at=T0 + timedelta(hours=1),
    )
    left = available_quantity(
        budget(),
        CREDITS,
        (first,),
        T0,
        ResourceQuantity("1", "credit"),
        T0 + timedelta(hours=1),
    )
    assert left == ResourceQuantity("4", "credit")
    with pytest.raises(InsufficientBudget):
        reserve(
            reservation_id=ReservationId("r-2"),
            budget=budget(),
            resource_id=CREDITS,
            quantity=ResourceQuantity("5", "credit"),
            existing=(first,),
            at=T0,
            trace=trace(),
            expires_at=T0 + timedelta(hours=1),
        )
    released = first.released(T0 + timedelta(minutes=1))
    again = available_quantity(
        budget(),
        CREDITS,
        (released,),
        T0 + timedelta(minutes=2),
        ResourceQuantity("1", "credit"),
        T0 + timedelta(hours=1),
    )
    assert again == ResourceQuantity("10", "credit")


# --- start_node_attempt -----------------------------------------------------------


def test_ready_node_starts_atomically_with_reservation_and_lease() -> None:
    s = state()
    result = run(s, command())
    assert result.outcome is AttemptStartOutcome.STARTED
    assert result.attempt is not None and result.lease is not None
    assert result.attempt.attempt_number == 1
    assert result.attempt.status is NodeAttemptStatus.RUNNING
    assert result.lease.node_attempt_id == result.attempt.node_attempt_id
    assert result.reservation is not None
    assert result.reservation.expires_at == result.lease.expires_at
    assert s.runs[RUN].status is WorkflowRunStatus.RUNNING
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.RUNNING
    assert len(s.attempts) == len(s.leases) == len(s.reservations) == 1
    assert len(s.decisions) == 1
    assert s.commits == 1


def test_replayed_command_returns_original_attempt_without_new_writes() -> None:
    s = state()
    first = run(s, command())
    again = run(s, command())
    assert again.outcome is AttemptStartOutcome.ALREADY_STARTED
    assert again.attempt == first.attempt
    assert again.lease == first.lease
    assert len(s.attempts) == 1 and s.commits == 1


def test_node_with_unmet_dependencies_is_not_ready_and_writes_nothing() -> None:
    s = state()
    result = run(s, command("b"))
    assert result.outcome is AttemptStartOutcome.NOT_READY
    assert s.commits == 0 and not s.decisions


def test_second_start_while_lease_active_is_rejected() -> None:
    s = state()
    run(s, command())
    result = run(s, command(key="idem-2"))
    assert result.outcome is AttemptStartOutcome.ALREADY_RUNNING
    assert len(s.attempts) == 1


def test_expired_lease_requires_recovery_instead_of_new_attempt() -> None:
    s = state()
    run(s, command())
    later = T0 + timedelta(minutes=30)
    result = run(s, command(key="idem-2"), at=later)
    assert result.outcome is AttemptStartOutcome.RECOVERY_REQUIRED
    assert len(s.attempts) == 1


def test_failed_attempt_allows_retry_with_next_number() -> None:
    s = state(limit="10")
    first = run(s, command())
    assert first.attempt is not None and first.lease is not None
    attempt_id = first.attempt.node_attempt_id
    s.attempts[attempt_id] = first.attempt.fail(T0 + timedelta(minutes=2))
    lease_id = first.lease.execution_lease_id
    s.leases[lease_id] = first.lease.release("worker-1", T0 + timedelta(minutes=2))
    reservation_id = ReservationId(f"{attempt_id.value}:reservation")
    s.reservations[reservation_id] = s.reservations[reservation_id].released(
        T0 + timedelta(minutes=2)
    )
    retry = run(s, command(key="idem-2"), at=T0 + timedelta(minutes=3))
    assert retry.outcome is AttemptStartOutcome.STARTED
    assert retry.attempt is not None and retry.attempt.attempt_number == 2


def test_denied_actor_gets_durable_decision_and_no_attempt() -> None:
    s = state(grants=())
    result = run(s, command())
    assert result.outcome is AttemptStartOutcome.DENIED
    assert result.governance_decision is not None
    assert result.governance_decision.result is GovernanceDecisionResult.DENY
    assert len(s.decisions) == 1
    assert not s.attempts and not s.reservations and not s.leases
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.PENDING


def test_exhausted_budget_blocks_start_but_keeps_decision() -> None:
    s = state(limit="3")
    result = run(s, command(qty="4"))
    assert result.outcome is AttemptStartOutcome.BUDGET_EXHAUSTED
    assert len(s.decisions) == 1
    assert not s.attempts and not s.reservations
    assert s.runs[RUN].status is WorkflowRunStatus.PENDING


def test_concurrent_reservations_cannot_overspend_shared_budget() -> None:
    s = state(limit="5")
    s.node_runs[NodeRunId("nr-b")] = NodeRun(
        NodeRunId("nr-b"), RUN, nid("b"), NodeRunStatus.PENDING, T0
    )
    s.runs[RUN] = WorkflowRun(
        RUN, ORG, DEFINITION.workflow_definition_id, WorkflowRunStatus.PENDING, T0
    )
    assert run(s, command(qty="4")).outcome is AttemptStartOutcome.STARTED
    # node b becomes ready only when a succeeds; simulate that
    node_a = s.node_runs[NodeRunId("nr-a")]
    s.node_runs[NodeRunId("nr-a")] = node_a.succeed(T0 + timedelta(minutes=2))
    result = run(s, command("b", key="idem-b", qty="2"), at=T0 + timedelta(minutes=2))
    assert result.outcome is AttemptStartOutcome.BUDGET_EXHAUSTED


def test_command_rejects_mismatched_trace_actor_and_bad_values() -> None:
    other = ActorRef(OrganizationId("agent-2"), ActorKind.AGENT)
    with pytest.raises(AttemptStartError):
        StartNodeAttempt(
            NodeRunId("nr-a"),
            AGENT,
            CAP,
            CONSTITUTION,
            BUDGET,
            CREDITS,
            ResourceQuantity("1", "credit"),
            "w",
            timedelta(minutes=1),
            trace(actor=other),
        )
    with pytest.raises(AttemptStartError):
        command(qty="0")
    with pytest.raises(AttemptStartError):
        run(state(), command("zzz"))
