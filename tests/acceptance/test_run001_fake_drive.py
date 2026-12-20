"""RUN-001 acceptance: readiness + fake executor drive a workflow in memory.

The loop below is test scaffolding, not a runtime service. It proves the two
RUN-001 pieces compose deterministically before RUN-002 adds the governed,
transactional attempt/lease step.
"""

from datetime import datetime, timedelta, timezone

from aeos.core import (
    EdgeDefinitionId,
    NodeAttemptId,
    NodeDefinitionId,
    NodeRunId,
    OrganizationId,
    VersionRef,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.infrastructure.executors import FakeCodeExecutor
from aeos.runtime import ExecutionOutcome, ExecutionRequest
from aeos.workflows import (
    EdgeDefinition,
    NodeDefinition,
    NodeKind,
    NodeRun,
    NodeRunStatus,
    ReadinessVerdict,
    WorkflowDefinition,
    evaluate_readiness,
)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def nid(name: str) -> NodeDefinitionId:
    return NodeDefinitionId(name)


DEFINITION = WorkflowDefinition(
    WorkflowDefinitionId("wd-commercial"),
    OrganizationId("org-1"),
    VersionRef("workflow", "1"),
    "commercial-diagnosis",
    (
        NodeDefinition(nid("intake"), "intake", NodeKind.ACTION),
        NodeDefinition(nid("audit"), "audit", NodeKind.ACTION),
        NodeDefinition(nid("research"), "research", NodeKind.ACTION),
        NodeDefinition(nid("report"), "report", NodeKind.END),
    ),
    (
        EdgeDefinition(EdgeDefinitionId("e1"), nid("intake"), nid("audit")),
        EdgeDefinition(EdgeDefinitionId("e2"), nid("intake"), nid("research")),
        EdgeDefinition(EdgeDefinitionId("e3"), nid("audit"), nid("report")),
        EdgeDefinition(EdgeDefinitionId("e4"), nid("research"), nid("report")),
    ),
    (nid("intake"),),
)


def drive(
    executor: FakeCodeExecutor, max_attempts: int = 2
) -> tuple[ReadinessVerdict, list[tuple[str, int, str]]]:
    run_id = WorkflowRunId("wr-1")
    runs = {
        node.node_definition_id: NodeRun(
            NodeRunId(f"nr-{node.node_definition_id.value}"),
            run_id,
            node.node_definition_id,
            NodeRunStatus.PENDING,
            T0,
        )
        for node in DEFINITION.nodes
    }
    log: list[tuple[str, int, str]] = []
    tick = 0
    while True:
        report = evaluate_readiness(DEFINITION, runs.values())
        if report.verdict is not ReadinessVerdict.ADVANCEABLE:
            return report.verdict, log
        for node_id in report.ready:
            tick += 1
            node_run = runs[node_id].start(T0 + timedelta(seconds=tick))
            outcome = ExecutionOutcome.FAILED
            for attempt in range(1, max_attempts + 1):
                result = executor.execute(
                    ExecutionRequest(
                        run_id,
                        node_run.node_run_id,
                        node_id,
                        NodeAttemptId(f"na-{node_id.value}-{attempt}"),
                        attempt,
                        node_id.value.encode(),
                    )
                )
                log.append((node_id.value, attempt, result.output_hash.canonical))
                outcome = result.outcome
                if outcome is ExecutionOutcome.SUCCEEDED:
                    break
            tick += 1
            at = T0 + timedelta(seconds=tick)
            runs[node_id] = (
                node_run.succeed(at)
                if outcome is ExecutionOutcome.SUCCEEDED
                else node_run.fail(at)
            )


def test_workflow_completes_with_one_retry_and_replays_identically() -> None:
    failures = {(nid("audit"), 1): "transient"}
    verdict, log = drive(FakeCodeExecutor(failures))
    replay_verdict, replay_log = drive(FakeCodeExecutor(failures))

    assert verdict is ReadinessVerdict.COMPLETED
    assert [(n, a) for n, a, _ in log] == [
        ("intake", 1),
        ("audit", 1),
        ("audit", 2),
        ("research", 1),
        ("report", 1),
    ]
    assert (replay_verdict, replay_log) == (verdict, log)


def test_exhausted_retries_fail_the_run_and_block_the_join() -> None:
    failures = {(nid("research"), 1): "x", (nid("research"), 2): "x"}
    executor = FakeCodeExecutor(failures)
    verdict, log = drive(executor)

    assert verdict is ReadinessVerdict.FAILED
    assert "report" not in {node for node, _, _ in log}
    assert executor.execution_count == 4
