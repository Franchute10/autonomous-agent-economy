"""Durable inbox record for external events and callbacks (AEOS-RUN-003).

Every event that may resume work is recorded once by its ``event_id`` before it
is acted on. A duplicate, late or unmatched event is still retained and
classified; it never causes a second execution.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from aeos.core import DomainError, UtcTimestamp, normalize_utc


class InvalidInboxEvent(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("invalid_inbox_event", message)


class InboxDisposition(StrEnum):
    APPLIED = "applied"
    IGNORED_LATE = "ignored_late"
    IGNORED_UNMATCHED = "ignored_unmatched"
    REJECTED_UNAUTHORIZED = "rejected_unauthorized"


@dataclass(frozen=True, slots=True)
class InboxEvent:
    event_id: str
    correlation_key: str
    received_at: UtcTimestamp
    disposition: InboxDisposition

    def __post_init__(self) -> None:
        for name in ("event_id", "correlation_key"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise InvalidInboxEvent(f"{name} must not be blank")
        if not isinstance(self.received_at, datetime):
            raise InvalidInboxEvent("received_at must be a datetime")
        if not isinstance(self.disposition, InboxDisposition):
            raise InvalidInboxEvent("disposition must be an InboxDisposition")
        object.__setattr__(self, "received_at", normalize_utc(self.received_at))
