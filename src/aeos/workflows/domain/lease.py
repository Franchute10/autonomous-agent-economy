"""Time-bounded claim on one node attempt (AEOS-RUN-002).

A lease prevents two workers from running the same attempt. It is acquired in
the same transaction that creates the attempt, can be renewed by its owner
while active and is released explicitly; an expired lease is a recovery signal
handled by RUN-005, never silently reused.
"""

from dataclasses import dataclass, replace
from datetime import datetime

from aeos.core import ExecutionLeaseId, NodeAttemptId, UtcTimestamp, normalize_utc
from aeos.workflows.domain.errors import InvalidExecutionLease


@dataclass(frozen=True, slots=True)
class ExecutionLease:
    execution_lease_id: ExecutionLeaseId
    node_attempt_id: NodeAttemptId
    owner: str
    acquired_at: UtcTimestamp
    expires_at: UtcTimestamp
    released_at: UtcTimestamp | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.execution_lease_id, ExecutionLeaseId):
            raise InvalidExecutionLease(
                "execution_lease_id must be an ExecutionLeaseId"
            )
        if not isinstance(self.node_attempt_id, NodeAttemptId):
            raise InvalidExecutionLease("node_attempt_id must be a NodeAttemptId")
        if not isinstance(self.owner, str) or not self.owner.strip():
            raise InvalidExecutionLease("owner must not be blank")
        for name in ("acquired_at", "expires_at"):
            if not isinstance(getattr(self, name), datetime):
                raise InvalidExecutionLease(f"{name} must be a datetime")
        if self.released_at is not None and not isinstance(self.released_at, datetime):
            raise InvalidExecutionLease("released_at must be a datetime or None")
        try:
            acquired = normalize_utc(self.acquired_at)
            expires = normalize_utc(self.expires_at)
            released = (
                None if self.released_at is None else normalize_utc(self.released_at)
            )
        except ValueError as exc:
            raise InvalidExecutionLease(str(exc)) from exc
        if expires <= acquired:
            raise InvalidExecutionLease("expires_at must be after acquired_at")
        if released is not None and released < acquired:
            raise InvalidExecutionLease("released_at must not precede acquired_at")
        object.__setattr__(self, "owner", self.owner.strip())
        object.__setattr__(self, "acquired_at", acquired)
        object.__setattr__(self, "expires_at", expires)
        object.__setattr__(self, "released_at", released)

    def is_active_at(self, at: datetime) -> bool:
        point = normalize_utc(at)
        return self.released_at is None and self.acquired_at <= point < self.expires_at

    def is_expired_at(self, at: datetime) -> bool:
        return self.released_at is None and normalize_utc(at) >= self.expires_at

    def renew(self, owner: str, at: datetime, until: datetime) -> "ExecutionLease":
        if owner != self.owner:
            raise InvalidExecutionLease("only the lease owner may renew it")
        if not self.is_active_at(at):
            raise InvalidExecutionLease("an inactive lease cannot be renewed")
        new_expiry = normalize_utc(until)
        if new_expiry <= self.expires_at:
            raise InvalidExecutionLease("renewal must extend expires_at")
        return replace(self, expires_at=new_expiry)

    def release(self, owner: str, at: datetime) -> "ExecutionLease":
        if owner != self.owner:
            raise InvalidExecutionLease("only the lease owner may release it")
        if self.released_at is not None:
            raise InvalidExecutionLease("lease is already released")
        return replace(self, released_at=normalize_utc(at))
