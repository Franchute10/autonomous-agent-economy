"""Provider-free executor port for one node attempt (AEOS-RUN-001).

The runtime hands an executor exactly one numbered attempt and receives a
normalized result. Executors never change workflow state, never read the
clock on behalf of the domain and never decide retries: those belong to the
runtime transaction introduced by RUN-002. Real model and tool adapters will
implement the same shape later (MODEL-001, TOOL-001).
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from aeos.core import (
    ContentHash,
    DomainError,
    NodeAttemptId,
    NodeDefinitionId,
    NodeRunId,
    WorkflowRunId,
    hash_bytes,
)


class InvalidExecutionContract(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("invalid_execution_contract", message)


class ExecutionOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ExecutionRequest:
    """Everything an executor may see about the attempt it must run."""

    workflow_run_id: WorkflowRunId
    node_run_id: NodeRunId
    node_definition_id: NodeDefinitionId
    node_attempt_id: NodeAttemptId
    attempt_number: int
    payload: bytes = b""

    def __post_init__(self) -> None:
        if not isinstance(self.workflow_run_id, WorkflowRunId):
            raise InvalidExecutionContract("workflow_run_id must be a WorkflowRunId")
        if not isinstance(self.node_run_id, NodeRunId):
            raise InvalidExecutionContract("node_run_id must be a NodeRunId")
        if not isinstance(self.node_definition_id, NodeDefinitionId):
            raise InvalidExecutionContract(
                "node_definition_id must be a NodeDefinitionId"
            )
        if not isinstance(self.node_attempt_id, NodeAttemptId):
            raise InvalidExecutionContract("node_attempt_id must be a NodeAttemptId")
        if (
            isinstance(self.attempt_number, bool)
            or not isinstance(self.attempt_number, int)
            or self.attempt_number < 1
        ):
            raise InvalidExecutionContract("attempt_number must be an int >= 1")
        if not isinstance(self.payload, bytes):
            raise InvalidExecutionContract("payload must be bytes")

    @property
    def payload_hash(self) -> ContentHash:
        return hash_bytes(self.payload)


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Normalized outcome of one attempt; output is hashed for provenance."""

    node_attempt_id: NodeAttemptId
    outcome: ExecutionOutcome
    output: bytes = b""
    error_code: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.node_attempt_id, NodeAttemptId):
            raise InvalidExecutionContract("node_attempt_id must be a NodeAttemptId")
        if not isinstance(self.outcome, ExecutionOutcome):
            raise InvalidExecutionContract("outcome must be an ExecutionOutcome")
        if not isinstance(self.output, bytes):
            raise InvalidExecutionContract("output must be bytes")
        if self.outcome is ExecutionOutcome.FAILED:
            if not isinstance(self.error_code, str) or not self.error_code.strip():
                raise InvalidExecutionContract("a failed result requires error_code")
            object.__setattr__(self, "error_code", self.error_code.strip())
        elif self.error_code is not None:
            raise InvalidExecutionContract("a successful result has no error_code")

    @property
    def output_hash(self) -> ContentHash:
        return hash_bytes(self.output)


class CodeExecutor(Protocol):
    """Runs one node attempt and returns its normalized result."""

    def execute(self, request: ExecutionRequest) -> ExecutionResult: ...
