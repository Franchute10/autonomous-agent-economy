import ast
from pathlib import Path

import pytest

from aeos.core import NodeAttemptId, NodeDefinitionId, NodeRunId, WorkflowRunId
from aeos.infrastructure.executors import FakeCodeExecutor
from aeos.runtime import (
    CodeExecutor,
    ExecutionOutcome,
    ExecutionRequest,
    ExecutionResult,
    InvalidExecutionContract,
)


def request(
    node: str = "nd-1", attempt: int = 1, payload: bytes = b"in", attempt_id: str = ""
) -> ExecutionRequest:
    return ExecutionRequest(
        WorkflowRunId("wr-1"),
        NodeRunId(f"nr-{node}"),
        NodeDefinitionId(node),
        NodeAttemptId(attempt_id or f"na-{node}-{attempt}"),
        attempt,
        payload,
    )


@pytest.mark.parametrize("attempt", [0, -1, True])
def test_request_rejects_invalid_attempt_number(attempt: int) -> None:
    with pytest.raises(InvalidExecutionContract):
        request(attempt=attempt)


def test_request_rejects_non_bytes_payload() -> None:
    with pytest.raises(InvalidExecutionContract):
        request(payload="text")  # type: ignore[arg-type]


def test_failed_result_requires_error_code_and_success_forbids_it() -> None:
    attempt_id = NodeAttemptId("na-1")
    with pytest.raises(InvalidExecutionContract):
        ExecutionResult(attempt_id, ExecutionOutcome.FAILED)
    with pytest.raises(InvalidExecutionContract):
        ExecutionResult(attempt_id, ExecutionOutcome.SUCCEEDED, error_code="x")
    failed = ExecutionResult(attempt_id, ExecutionOutcome.FAILED, error_code=" boom ")
    assert failed.error_code == "boom"


def test_fake_executor_satisfies_port_and_is_deterministic() -> None:
    first: CodeExecutor = FakeCodeExecutor()
    second: CodeExecutor = FakeCodeExecutor()
    a = first.execute(request())
    b = second.execute(request())
    assert a == b
    assert a.outcome is ExecutionOutcome.SUCCEEDED
    assert a.output_hash == b.output_hash


def test_output_depends_on_payload_and_attempt() -> None:
    executor = FakeCodeExecutor()
    base = executor.execute(request())
    other_payload = executor.execute(request(payload=b"x", attempt_id="na-p"))
    other_attempt = executor.execute(request(attempt=2))
    assert len({base.output, other_payload.output, other_attempt.output}) == 3


def test_scripted_failure_applies_only_to_that_attempt() -> None:
    executor = FakeCodeExecutor({(NodeDefinitionId("nd-1"), 1): "transient"})
    first = executor.execute(request(attempt=1))
    retry = executor.execute(request(attempt=2))
    assert first.outcome is ExecutionOutcome.FAILED
    assert first.error_code == "transient"
    assert retry.outcome is ExecutionOutcome.SUCCEEDED


def test_repeated_attempt_identity_does_not_execute_twice() -> None:
    executor = FakeCodeExecutor()
    first = executor.execute(request())
    again = executor.execute(request())
    assert again is first
    assert executor.execution_count == 1
    assert executor.executed == (request(),)


def test_reusing_attempt_identity_with_different_request_is_rejected() -> None:
    executor = FakeCodeExecutor()
    executor.execute(request())
    with pytest.raises(InvalidExecutionContract, match="reused"):
        executor.execute(request(payload=b"changed", attempt_id="na-nd-1-1"))


@pytest.mark.parametrize(
    "failures",
    [
        {("nd-1", 1): "x"},
        {(NodeDefinitionId("nd-1"), "1"): "x"},
        {(NodeDefinitionId("nd-1"), 1): " "},
    ],
)
def test_invalid_failure_scripts_are_rejected(failures: dict[object, str]) -> None:
    with pytest.raises(InvalidExecutionContract):
        FakeCodeExecutor(failures)  # type: ignore[arg-type]


def test_runtime_contracts_import_no_infrastructure_or_provider_sdk() -> None:
    package = Path(__file__).parents[3] / "src" / "aeos" / "runtime"
    forbidden = ("aeos.infrastructure", "sqlalchemy", "anthropic", "openai", "httpx")
    for path in package.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(forbidden), path
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith(forbidden) for a in node.names), path
