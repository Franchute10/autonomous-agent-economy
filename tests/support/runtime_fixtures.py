"""Shared runtime fixtures for RUN-002/ECO-004 unit tests."""

from datetime import datetime, timedelta, timezone

from aeos.core import (
    ActorKind,
    ActorRef,
    BudgetId,
    CorrelationId,
    EdgeDefinitionId,
    IdempotencyKey,
    NodeDefinitionId,
    NodeRunId,
    OrganizationId,
    PermissionGrantId,
    ResourceId,
    ResourceQuantity,
    TraceContext,
    VersionRef,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.economics.domain.budget import Budget, BudgetLimit
from aeos.governance.domain.permission import (
    PermissionCapability,
    PermissionGrant,
    PermissionScope,
)
from aeos.infrastructure.runtime import InMemoryAttemptStore, InMemoryRuntimeState
from aeos.runtime import AttemptStart, StartNodeAttempt, start_node_attempt
from aeos.workflows import (
    EdgeDefinition,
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


def run(
    s: InMemoryRuntimeState, cmd: StartNodeAttempt, at: datetime | None = None
) -> AttemptStart:
    return start_node_attempt(
        lambda: InMemoryAttemptStore(s),
        FixedClock(at or T0 + timedelta(minutes=1)),
        cmd,
    )
