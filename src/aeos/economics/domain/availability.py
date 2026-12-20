"""Budget availability and reservation creation (AEOS-RUN-002).

Available quantity = matching limit - reservations on the same budget and
resource still ``ACTIVE`` at the instant - settled ``CostAllocation`` amounts
for that budget and resource (ECO-004). A settled reservation is ``COMMITTED``
and no longer counted: only its actual cost is. Pure: no clock, no storage.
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
from aeos.economics.domain.reservation import Reservation
from aeos.economics.domain.settlement import CostAllocation


def available_quantity(
    budget: Budget,
    resource_id: ResourceId,
    reservations: Iterable[Reservation],
    at: datetime,
    probe: ResourceQuantity,
    until: datetime | None = None,
    allocations: Iterable[CostAllocation] = (),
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
        if reservation.is_active_at(point):
            used = used + reservation.quantity
    for allocation in allocations:
        if (
            allocation.budget_id == budget.budget_id
            and allocation.resource_id == resource_id
        ):
            used = used + allocation.amount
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
    allocations: Iterable[CostAllocation] = (),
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
        budget,
        resource_id,
        existing,
        point,
        quantity,
        reservation.expires_at,
        allocations,
    )
    if quantity > remaining:
        raise InsufficientBudget(
            f"requested {quantity.quantity} {quantity.unit} but only "
            f"{remaining.quantity} {remaining.unit} remain"
        )
    return reservation
