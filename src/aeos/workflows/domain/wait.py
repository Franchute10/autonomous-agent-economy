"""Durable resume predicate for a waiting node (AEOS-RUN-003).

While a ``WaitCondition`` is ACTIVE no process needs to stay alive: the node
and workflow are persisted as WAITING. The condition is closed exactly once,
either SATISFIED by a matching inbox event (identified by ``correlation_key``)
or TIMED_OUT when the deadline passes, or CANCELLED by an authorized action.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from aeos.core import (
    NodeRunId,
    UtcTimestamp,
    WaitConditionId,
    WorkflowRunId,
    normalize_utc,
)
from aeos.workflows.domain.errors import InvalidWaitCondition


class WaitKind(StrEnum):
    APPROVAL = "approval"


class WaitState(StrEnum):
    ACTIVE = "active"
    SATISFIED = "satisfied"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class WaitCondition:
    wait_condition_id: WaitConditionId
    workflow_run_id: WorkflowRunId
    node_run_id: NodeRunId
    kind: WaitKind
    correlation_key: str
    created_at: UtcTimestamp
    deadline: UtcTimestamp | None
    state: WaitState = WaitState.ACTIVE
    closed_at: UtcTimestamp | None = None
    resolution: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.wait_condition_id, WaitConditionId):
            raise InvalidWaitCondition("wait_condition_id must be a WaitConditionId")
        if not isinstance(self.workflow_run_id, WorkflowRunId):
            raise InvalidWaitCondition("workflow_run_id must be a WorkflowRunId")
        if not isinstance(self.node_run_id, NodeRunId):
            raise InvalidWaitCondition("node_run_id must be a NodeRunId")
        if not isinstance(self.kind, WaitKind):
            raise InvalidWaitCondition("kind must be a WaitKind")
        if not isinstance(self.state, WaitState):
            raise InvalidWaitCondition("state must be a WaitState")
        if (
            not isinstance(self.correlation_key, str)
            or not self.correlation_key.strip()
        ):
            raise InvalidWaitCondition("correlation_key must not be blank")
        created = normalize_utc(self.created_at)
        deadline = None if self.deadline is None else normalize_utc(self.deadline)
        closed = None if self.closed_at is None else normalize_utc(self.closed_at)
        if deadline is not None and deadline <= created:
            raise InvalidWaitCondition("deadline must follow created_at")
        if (self.state is WaitState.ACTIVE) != (closed is None):
            raise InvalidWaitCondition("closed_at is set exactly when not ACTIVE")
        if closed is not None and closed < created:
            raise InvalidWaitCondition("closed_at must not precede created_at")
        object.__setattr__(self, "correlation_key", self.correlation_key.strip())
        object.__setattr__(self, "created_at", created)
        object.__setattr__(self, "deadline", deadline)
        object.__setattr__(self, "closed_at", closed)

    def is_due_at(self, at: datetime) -> bool:
        return (
            self.state is WaitState.ACTIVE
            and self.deadline is not None
            and normalize_utc(at) >= self.deadline
        )

    def _close(
        self, state: WaitState, at: datetime, resolution: str
    ) -> "WaitCondition":
        if self.state is not WaitState.ACTIVE:
            raise InvalidWaitCondition(f"wait is already {self.state.value}")
        if not resolution.strip():
            raise InvalidWaitCondition("resolution must not be blank")
        return replace(
            self, state=state, closed_at=normalize_utc(at), resolution=resolution
        )

    def satisfy(self, at: datetime, resolution: str) -> "WaitCondition":
        if self.deadline is not None and normalize_utc(at) >= self.deadline:
            raise InvalidWaitCondition("a wait past its deadline must time out")
        return self._close(WaitState.SATISFIED, at, resolution)

    def time_out(self, at: datetime) -> "WaitCondition":
        if not self.is_due_at(at):
            raise InvalidWaitCondition("wait is not due")
        return self._close(WaitState.TIMED_OUT, at, "deadline reached")

    def cancel(self, at: datetime, resolution: str) -> "WaitCondition":
        return self._close(WaitState.CANCELLED, at, resolution)
