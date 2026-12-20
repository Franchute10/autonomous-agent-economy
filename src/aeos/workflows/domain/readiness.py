"""Deterministic readiness evaluation for one workflow run (AEOS-RUN-001).

Readiness is a pure function of the frozen ``WorkflowDefinition`` and the
current ``NodeRun`` snapshots of a single ``WorkflowRun``. It performs no I/O,
reads no clock, creates no attempts or leases and mutates nothing: the runtime
decides what to do with the report in a later, transactional step (RUN-002).

Rules (v0.1 graph semantics, all edges are unconditional dependencies):

* a ``PENDING`` node whose every predecessor ``SUCCEEDED`` is *ready*; entry
  nodes without incoming edges are therefore ready immediately (definition
  validation guarantees every other node has at least one predecessor);
* a ``PENDING`` node with any ``FAILED`` or ``CANCELLED`` predecessor, direct or
  transitive, is *blocked* and can never become ready under v0.1 semantics;
* loops have no iteration identities yet, so a cycle that no node can enter
  is reported as ``STALLED`` instead of being guessed through;
* every list in the report follows definition node order, so equal inputs
  always yield equal reports.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from aeos.core import NodeDefinitionId, WorkflowRunId
from aeos.workflows.domain.definition import WorkflowDefinition
from aeos.workflows.domain.errors import InvalidReadinessInput
from aeos.workflows.domain.node_run import NodeRun, NodeRunStatus


class ReadinessVerdict(StrEnum):
    """What the runtime may conclude about the workflow run as a whole."""

    ADVANCEABLE = "advanceable"
    """At least one node is ready or running."""

    COMPLETED = "completed"
    """Every node succeeded."""

    FAILED = "failed"
    """Nothing is ready or running and at least one node failed or was cancelled."""

    WAITING = "waiting"
    """Nothing is ready or running and at least one node awaits a condition."""

    STALLED = "stalled"
    """Pending nodes remain, none can start and nothing failed (e.g. a cycle)."""


_FAILURE = frozenset({NodeRunStatus.FAILED, NodeRunStatus.CANCELLED})


@dataclass(frozen=True, slots=True)
class ReadinessReport:
    """Immutable, ordered classification of every node in one workflow run."""

    workflow_run_id: WorkflowRunId
    ready: tuple[NodeDefinitionId, ...]
    running: tuple[NodeDefinitionId, ...]
    waiting_on_condition: tuple[NodeDefinitionId, ...]
    waiting_on_dependencies: tuple[NodeDefinitionId, ...]
    blocked: tuple[NodeDefinitionId, ...]
    succeeded: tuple[NodeDefinitionId, ...]
    failed: tuple[NodeDefinitionId, ...]
    verdict: ReadinessVerdict

    @property
    def is_terminal(self) -> bool:
        return self.verdict in {ReadinessVerdict.COMPLETED, ReadinessVerdict.FAILED}


def evaluate_readiness(
    definition: WorkflowDefinition, node_runs: Iterable[NodeRun]
) -> ReadinessReport:
    """Classify every node of one run; raise on inconsistent inputs."""
    if not isinstance(definition, WorkflowDefinition):
        raise InvalidReadinessInput("definition must be a WorkflowDefinition")
    runs = tuple(node_runs)
    if not runs:
        raise InvalidReadinessInput("node_runs must contain one NodeRun per node")
    if any(not isinstance(run, NodeRun) for run in runs):
        raise InvalidReadinessInput("node_runs must contain NodeRun values")
    run_ids = {run.workflow_run_id for run in runs}
    if len(run_ids) != 1:
        raise InvalidReadinessInput("node_runs must belong to one WorkflowRun")
    (workflow_run_id,) = run_ids

    node_ids = tuple(node.node_definition_id for node in definition.nodes)
    by_node: dict[NodeDefinitionId, NodeRunStatus] = {}
    for run in runs:
        if run.node_definition_id in by_node:
            raise InvalidReadinessInput("a node has more than one NodeRun")
        by_node[run.node_definition_id] = run.status
    if set(by_node) != set(node_ids):
        raise InvalidReadinessInput(
            "node_runs must cover exactly the nodes of the definition"
        )

    predecessors = {
        node_id: tuple(
            edge.source_node_id for edge in definition.incoming_edges(node_id)
        )
        for node_id in node_ids
    }
    blocked = _blocked_nodes(node_ids, predecessors, by_node)

    ready: list[NodeDefinitionId] = []
    waiting: list[NodeDefinitionId] = []
    for node_id in node_ids:
        if by_node[node_id] is not NodeRunStatus.PENDING or node_id in blocked:
            continue
        if all(by_node[p] is NodeRunStatus.SUCCEEDED for p in predecessors[node_id]):
            ready.append(node_id)
        else:
            waiting.append(node_id)

    def having(status: NodeRunStatus) -> tuple[NodeDefinitionId, ...]:
        return tuple(n for n in node_ids if by_node[n] is status)

    running = having(NodeRunStatus.RUNNING)
    on_condition = having(NodeRunStatus.WAITING)
    succeeded = having(NodeRunStatus.SUCCEEDED)
    failed = tuple(n for n in node_ids if by_node[n] in _FAILURE)

    if len(succeeded) == len(node_ids):
        verdict = ReadinessVerdict.COMPLETED
    elif ready or running:
        verdict = ReadinessVerdict.ADVANCEABLE
    elif on_condition:
        verdict = ReadinessVerdict.WAITING
    elif failed:
        verdict = ReadinessVerdict.FAILED
    else:
        verdict = ReadinessVerdict.STALLED

    return ReadinessReport(
        workflow_run_id=workflow_run_id,
        ready=tuple(ready),
        running=running,
        waiting_on_condition=on_condition,
        waiting_on_dependencies=tuple(waiting),
        blocked=tuple(n for n in node_ids if n in blocked),
        succeeded=succeeded,
        failed=failed,
        verdict=verdict,
    )


def _blocked_nodes(
    node_ids: tuple[NodeDefinitionId, ...],
    predecessors: dict[NodeDefinitionId, tuple[NodeDefinitionId, ...]],
    status: dict[NodeDefinitionId, NodeRunStatus],
) -> frozenset[NodeDefinitionId]:
    """Pending nodes that depend, directly or transitively, on a failure."""
    blocked: set[NodeDefinitionId] = set()
    changed = True
    while changed:
        changed = False
        for node_id in node_ids:
            if node_id in blocked or status[node_id] is not NodeRunStatus.PENDING:
                continue
            if any(
                status[p] in _FAILURE or p in blocked for p in predecessors[node_id]
            ):
                blocked.add(node_id)
                changed = True
    return frozenset(blocked)
