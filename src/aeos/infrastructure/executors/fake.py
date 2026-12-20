"""Deterministic, scripted code executor for tests and simulation.

No network, clock, randomness or provider SDK. Output bytes are derived only
from the request, so two runs with equal inputs produce byte-identical
results. Failures are scripted per ``(node_definition_id, attempt_number)``.

Re-executing an attempt identity returns the first recorded result without
running again; ``execution_count`` exposes how many distinct executions really
happened, which later crash/duplicate tests (RUN-004/RUN-005) rely on.
"""

from collections.abc import Mapping

from aeos.core import NodeAttemptId, NodeDefinitionId
from aeos.runtime.executor import (
    ExecutionOutcome,
    ExecutionRequest,
    ExecutionResult,
    InvalidExecutionContract,
)


class FakeCodeExecutor:
    def __init__(
        self,
        failures: Mapping[tuple[NodeDefinitionId, int], str] | None = None,
    ) -> None:
        scripted = dict(failures or {})
        for (node_id, attempt), code in scripted.items():
            if not isinstance(node_id, NodeDefinitionId):
                raise InvalidExecutionContract(
                    "failure keys must start with a NodeDefinitionId"
                )
            if isinstance(attempt, bool) or not isinstance(attempt, int):
                raise InvalidExecutionContract("failure attempt must be an int")
            if not isinstance(code, str) or not code.strip():
                raise InvalidExecutionContract("failure error code must not be blank")
        self._failures = scripted
        self._results: dict[NodeAttemptId, ExecutionResult] = {}
        self._requests: dict[NodeAttemptId, ExecutionRequest] = {}
        self._order: list[NodeAttemptId] = []

    def execute(self, request: ExecutionRequest) -> ExecutionResult:
        if not isinstance(request, ExecutionRequest):
            raise InvalidExecutionContract("request must be an ExecutionRequest")
        previous = self._results.get(request.node_attempt_id)
        if previous is not None:
            if self._requests[request.node_attempt_id] != request:
                raise InvalidExecutionContract(
                    "an attempt identity was reused with a different request"
                )
            return previous

        key = (request.node_definition_id, request.attempt_number)
        error_code = self._failures.get(key)
        if error_code is None:
            result = ExecutionResult(
                node_attempt_id=request.node_attempt_id,
                outcome=ExecutionOutcome.SUCCEEDED,
                output=self._output(request),
            )
        else:
            result = ExecutionResult(
                node_attempt_id=request.node_attempt_id,
                outcome=ExecutionOutcome.FAILED,
                error_code=error_code,
            )
        self._results[request.node_attempt_id] = result
        self._requests[request.node_attempt_id] = request
        self._order.append(request.node_attempt_id)
        return result

    @property
    def execution_count(self) -> int:
        return len(self._order)

    @property
    def executed(self) -> tuple[ExecutionRequest, ...]:
        return tuple(self._requests[attempt_id] for attempt_id in self._order)

    @staticmethod
    def _output(request: ExecutionRequest) -> bytes:
        return (
            f"fake:{request.node_definition_id.value}:"
            f"{request.attempt_number}:{request.payload_hash.canonical}"
        ).encode("utf-8")
