from datetime import datetime, timezone

import pytest

from aeos.core import (
    EdgeDefinitionId,
    NodeDefinitionId,
    NodeRunId,
    OrganizationId,
    VersionRef,
    WorkflowDefinitionId,
    WorkflowRunId,
)
from aeos.workflows import (
    EdgeDefinition,
    InvalidReadinessInput,
    NodeDefinition,
    NodeKind,
    NodeRun,
    NodeRunStatus,
    ReadinessVerdict,
    WorkflowDefinition,
    evaluate_readiness,
)

T0 = datetime(2026, 1, 1, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)
T2 = datetime(2026, 1, 1, 2, tzinfo=timezone.utc)


def nid(name: str) -> NodeDefinitionId:
    return NodeDefinitionId(name)


def definition(
    nodes: list[str],
    edges: list[tuple[str, str]],
    entries: list[str],
    end: set[str] | None = None,
) -> WorkflowDefinition:
    end = end or set()
    return WorkflowDefinition(
        WorkflowDefinitionId("wd-1"),
        OrganizationId("org-1"),
        VersionRef("workflow", "1"),
        "readiness",
        tuple(
            NodeDefinition(nid(n), n, NodeKind.END if n in end else NodeKind.ACTION)
            for n in nodes
        ),
        tuple(
            EdgeDefinition(EdgeDefinitionId(f"e-{s}-{t}"), nid(s), nid(t))
            for s, t in edges
        ),
        tuple(nid(e) for e in entries),
    )


def run(node: str, status: NodeRunStatus, workflow_run: str = "wr-1") -> NodeRun:
    started = None if status in {NodeRunStatus.PENDING} else T1
    finished = (
        T2
        if status
        in {NodeRunStatus.SUCCEEDED, NodeRunStatus.FAILED, NodeRunStatus.CANCELLED}
        else None
    )
    if status is NodeRunStatus.CANCELLED:
        started = None
    return NodeRun(
        NodeRunId(f"nr-{node}"),
        WorkflowRunId(workflow_run),
        nid(node),
        status,
        T0,
        started,
        finished,
    )


P, R, S, F, C = (
    NodeRunStatus.PENDING,
    NodeRunStatus.RUNNING,
    NodeRunStatus.SUCCEEDED,
    NodeRunStatus.FAILED,
    NodeRunStatus.CANCELLED,
)

DIAMOND = definition(
    ["a", "b", "c", "d"],
    [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")],
    ["a"],
    end={"d"},
)


def ids(*names: str) -> tuple[NodeDefinitionId, ...]:
    return tuple(nid(n) for n in names)


def test_fresh_run_only_entry_nodes_are_ready() -> None:
    report = evaluate_readiness(DIAMOND, [run(n, P) for n in "abcd"])
    assert report.ready == ids("a")
    assert report.waiting_on_dependencies == ids("b", "c", "d")
    assert report.verdict is ReadinessVerdict.ADVANCEABLE
    assert report.workflow_run_id == WorkflowRunId("wr-1")


def test_successor_becomes_ready_only_after_all_predecessors_succeed() -> None:
    report = evaluate_readiness(
        DIAMOND, [run("a", S), run("b", S), run("c", R), run("d", P)]
    )
    assert report.ready == ()
    assert report.running == ids("c")
    assert report.waiting_on_dependencies == ids("d")

    report = evaluate_readiness(
        DIAMOND, [run("a", S), run("b", S), run("c", S), run("d", P)]
    )
    assert report.ready == ids("d")


def test_parallel_branches_are_ready_together_in_definition_order() -> None:
    report = evaluate_readiness(
        DIAMOND, [run("d", P), run("c", P), run("b", P), run("a", S)]
    )
    assert report.ready == ids("b", "c")


def test_failure_blocks_transitive_descendants_and_fails_once_idle() -> None:
    chain = definition(["a", "b", "c"], [("a", "b"), ("b", "c")], ["a"])
    report = evaluate_readiness(chain, [run("a", F), run("b", P), run("c", P)])
    assert report.blocked == ids("b", "c")
    assert report.ready == ()
    assert report.failed == ids("a")
    assert report.verdict is ReadinessVerdict.FAILED
    assert report.is_terminal


def test_cancelled_predecessor_blocks_like_failure() -> None:
    report = evaluate_readiness(
        DIAMOND, [run("a", S), run("b", C), run("c", S), run("d", P)]
    )
    assert report.blocked == ids("d")
    assert report.verdict is ReadinessVerdict.FAILED


def test_failure_on_one_branch_keeps_other_branch_advanceable() -> None:
    report = evaluate_readiness(
        DIAMOND, [run("a", S), run("b", F), run("c", P), run("d", P)]
    )
    assert report.ready == ids("c")
    assert report.blocked == ids("d")
    assert report.verdict is ReadinessVerdict.ADVANCEABLE


def test_all_succeeded_is_completed() -> None:
    report = evaluate_readiness(DIAMOND, [run(n, S) for n in "abcd"])
    assert report.verdict is ReadinessVerdict.COMPLETED
    assert report.succeeded == ids("a", "b", "c", "d")
    assert report.is_terminal


def test_unenterable_cycle_is_stalled_not_guessed() -> None:
    cyclic = definition(["a", "b", "c"], [("a", "b"), ("b", "c"), ("c", "b")], ["a"])
    report = evaluate_readiness(cyclic, [run("a", S), run("b", P), run("c", P)])
    assert report.ready == ()
    assert report.verdict is ReadinessVerdict.STALLED
    assert not report.is_terminal


def test_evaluation_is_deterministic_and_order_independent() -> None:
    runs = [run("a", S), run("b", P), run("c", P), run("d", P)]
    first = evaluate_readiness(DIAMOND, runs)
    assert first == evaluate_readiness(DIAMOND, list(reversed(runs)))
    assert first == evaluate_readiness(DIAMOND, tuple(runs))


@pytest.mark.parametrize(
    "runs, message",
    [
        ([], "one NodeRun per node"),
        ([run("a", P), run("b", P), run("c", P)], "exactly the nodes"),
        ([run(n, P) for n in "abcd"] + [run("a", P)], "more than one"),
        ([run(n, P) for n in "abc"] + [run("d", P, "wr-2")], "one WorkflowRun"),
        ([run(n, P) for n in "abcd"] + [run("z", P)], "exactly the nodes"),
    ],
)
def test_inconsistent_inputs_are_rejected(runs: list[NodeRun], message: str) -> None:
    with pytest.raises(InvalidReadinessInput, match=message):
        evaluate_readiness(DIAMOND, runs)


def test_rejects_non_definition_and_non_node_run_values() -> None:
    with pytest.raises(InvalidReadinessInput):
        evaluate_readiness("wd", [run("a", P)])  # type: ignore[arg-type]
    with pytest.raises(InvalidReadinessInput):
        evaluate_readiness(DIAMOND, ["nr"])  # type: ignore[list-item]


def test_workflow_domain_stays_free_of_runtime_and_infrastructure() -> None:
    import ast
    from pathlib import Path

    package = Path(__file__).parents[3] / "src" / "aeos" / "workflows" / "domain"
    forbidden = ("aeos.runtime", "aeos.infrastructure", "sqlalchemy")
    for path in package.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), path
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith(forbidden) for a in node.names), path
