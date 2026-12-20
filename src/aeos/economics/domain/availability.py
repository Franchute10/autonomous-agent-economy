"""Budget availability and reservation creation (AEOS-RUN-002).

Available quantity = matching limit - every reservation on the same budget and
resource that is still ``ACTIVE`` at the instant or already ``COMMITTED``.
Committed reservations stay counted until settlement (ECO-004) replaces them
with ledger facts. Pure: no clock, no storage.
"""

from collections.abc import Iterable
from datetime import datetime

from aeos.core import (
    ReservationId,
    ResourceId,
    ResourceQuantity,
    TraceContext,
    normalize_utc,
)
from aeos.economics.domain.budget import Budget
from aeos.economics.domain.errors import InsufficientBudget
from aeos.economics.domain.reservation import Reservation, ReservationState


def available_quantity(
    budget: Budget,
    resource_id: ResourceId,
    reservations: Iterable[Reservation],
    at: datetime,
    probe: ResourceQuantity,
    until: datetime | None = None,
) -> ResourceQuantity:
    """Remaining quantity of the limit covering ``probe`` from ``at`` to ``until``."""
    point = normalize_utc(at)
    limit = budget.limit_for(resource_id, probe, point, until)
    used = ResourceQuantity(0, limit.quantity.unit)
    for reservation in reservations:
        if (
            reservation.budget_id != budget.budget_id
            or reservation.resource_id != resource_id
        ):
            continue
        if reservation.state is ReservationState.COMMITTED or reservation.is_active_at(
            point
        ):
            used = used + reservation.quantity
    return limit.quantity - used


def reserve(
    *,
    reservation_id: ReservationId,
    budget: Budget,
    resource_id: ResourceId,
    quantity: ResourceQuantity,
    existing: Iterable[Reservation],
    at: datetime,
    trace: TraceContext,
    expires_at: datetime | None = None,
) -> Reservation:
    """Create an ACTIVE reservation or raise ``InsufficientBudget``."""
    point = normalize_utc(at)
    reservation = Reservation(
        reservation_id,
        budget.budget_id,
        budget.organization_id,
        resource_id,
        quantity,
        point,
        expires_at,
        trace,
    )
    reservation.validate_against(budget)
    remaining = available_quantity(
        budget, resource_id, existing, point, quantity, reservation.expires_at
    )
    if quantity > remaining:
        raise InsufficientBudget(
            f"requested {quantity.quantity} {quantity.unit} but only "
            f"{remaining.quantity} {remaining.unit} remain"
        )
    return reservation
