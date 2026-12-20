"""Usage, pricing and settlement (AEOS-ECO-004).

Executors report raw usage, never price. A ``PricingVersion`` in force at the
moment of execution turns that usage into an amount of the budget's resource.
Settlement then, in one step:

* closes the reservation (``COMMITTED``), which returns its unused headroom to
  the budget: availability counts only *active* reservations plus settled
  ``CostAllocation`` amounts (see ``availability``);
* records an immutable ``CostAllocation`` linking usage, pricing version,
  reservation and amount;
* produces a balanced ``CONSUME`` transaction moving the amount from the
  resource's ``AVAILABLE`` account to its ``CONSUMED`` account.

v0.1 simplification (documented in docs/domain/economics.md): reservations are
tracked as ``Reservation`` records rather than RESERVE/RELEASE ledger postings,
so the ledger records actual consumption only. Cost above the reservation is
refused; overrun policy needs an explicit governance decision later.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from aeos.core import (
    BudgetId,
    ReservationId,
    CostAllocationId,
    EconomicTransactionId,
    NodeAttemptId,
    OrganizationId,
    PricingVersionId,
    ResourceId,
    ResourceQuantity,
    ResourceUnit,
    TraceContext,
    UsageReportId,
    UtcTimestamp,
    VersionRef,
    normalize_utc,
)
from aeos.economics.domain.account import ResourceAccount, ResourceAccountType
from aeos.economics.domain.errors import (
    InvalidPricingVersion,
    InvalidUsageReport,
    SettlementError,
    UnpricedUsage,
)
from aeos.economics.domain.posting import LedgerPosting
from aeos.economics.domain.reservation import Reservation, ReservationState
from aeos.economics.domain.transaction import (
    EconomicTransaction,
    EconomicTransactionType,
)


@dataclass(frozen=True, slots=True)
class UsageReport:
    """Raw usage of one node attempt, e.g. tokens, seconds or requests."""

    usage_report_id: UsageReportId
    organization_id: OrganizationId
    node_attempt_id: NodeAttemptId
    items: tuple[ResourceQuantity, ...]
    reported_at: UtcTimestamp
    trace: TraceContext
    provider_reference: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.usage_report_id, UsageReportId):
            raise InvalidUsageReport("usage_report_id must be a UsageReportId")
        if not isinstance(self.organization_id, OrganizationId):
            raise InvalidUsageReport("organization_id must be an OrganizationId")
        if not isinstance(self.node_attempt_id, NodeAttemptId):
            raise InvalidUsageReport("node_attempt_id must be a NodeAttemptId")
        if not isinstance(self.items, tuple) or any(
            not isinstance(item, ResourceQuantity) for item in self.items
        ):
            raise InvalidUsageReport("items must be a tuple of ResourceQuantity")
        if any(item.quantity < 0 for item in self.items):
            raise InvalidUsageReport("usage quantities must not be negative")
        units = [item.unit for item in self.items]
        if len(set(units)) != len(units):
            raise InvalidUsageReport("each usage unit may appear once")
        if not isinstance(self.trace, TraceContext):
            raise InvalidUsageReport("trace must be a TraceContext")
        if self.provider_reference is not None and (
            not isinstance(self.provider_reference, str)
            or not self.provider_reference.strip()
        ):
            raise InvalidUsageReport("provider_reference must be non-blank or None")
        object.__setattr__(self, "reported_at", normalize_utc(self.reported_at))


@dataclass(frozen=True, slots=True)
class PricingRate:
    """Price of one usage unit, expressed in the pricing resource's unit."""

    usage_unit: ResourceUnit
    price_per_unit: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.usage_unit, ResourceUnit):
            raise InvalidPricingVersion("usage_unit must be a ResourceUnit")
        if not isinstance(self.price_per_unit, Decimal) or not (
            self.price_per_unit.is_finite() and self.price_per_unit >= 0
        ):
            raise InvalidPricingVersion("price_per_unit must be a finite Decimal >= 0")


@dataclass(frozen=True, slots=True)
class PricingVersion:
    """Immutable, versioned price list for converting usage into one resource."""

    pricing_version_id: PricingVersionId
    organization_id: OrganizationId
    version_ref: VersionRef
    resource_id: ResourceId
    resource_unit: ResourceUnit
    rates: tuple[PricingRate, ...]
    effective_from: UtcTimestamp
    effective_until: UtcTimestamp | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.pricing_version_id, PricingVersionId):
            raise InvalidPricingVersion("pricing_version_id must be a PricingVersionId")
        if not isinstance(self.organization_id, OrganizationId):
            raise InvalidPricingVersion("organization_id must be an OrganizationId")
        if not isinstance(self.version_ref, VersionRef):
            raise InvalidPricingVersion("version_ref must be a VersionRef")
        if not isinstance(self.resource_id, ResourceId):
            raise InvalidPricingVersion("resource_id must be a ResourceId")
        if not isinstance(self.resource_unit, ResourceUnit):
            raise InvalidPricingVersion("resource_unit must be a ResourceUnit")
        if not isinstance(self.rates, tuple) or not self.rates:
            raise InvalidPricingVersion("rates must be a non-empty tuple")
        if any(not isinstance(rate, PricingRate) for rate in self.rates):
            raise InvalidPricingVersion("rates must contain PricingRate values")
        units = [rate.usage_unit for rate in self.rates]
        if len(set(units)) != len(units):
            raise InvalidPricingVersion("each usage unit may be priced once")
        start = normalize_utc(self.effective_from)
        end = (
            None
            if self.effective_until is None
            else normalize_utc(self.effective_until)
        )
        if end is not None and end <= start:
            raise InvalidPricingVersion("effective_until must follow effective_from")
        object.__setattr__(self, "effective_from", start)
        object.__setattr__(self, "effective_until", end)

    def is_effective_at(self, at: datetime) -> bool:
        point = normalize_utc(at)
        return point >= self.effective_from and (
            self.effective_until is None or point < self.effective_until
        )

    def price(self, report: UsageReport) -> ResourceQuantity:
        rates = {rate.usage_unit: rate.price_per_unit for rate in self.rates}
        total = Decimal(0)
        for item in report.items:
            rate = rates.get(item.unit)
            if rate is None:
                raise UnpricedUsage(item.unit.value)
            total += item.quantity * rate
        return ResourceQuantity(total, self.resource_unit)


@dataclass(frozen=True, slots=True)
class CostAllocation:
    """Settled amount of one usage report against one reservation."""

    cost_allocation_id: CostAllocationId
    organization_id: OrganizationId
    usage_report_id: UsageReportId
    pricing_version_id: PricingVersionId
    reservation_id: ReservationId
    budget_id: BudgetId
    resource_id: ResourceId
    amount: ResourceQuantity
    economic_transaction_id: EconomicTransactionId | None
    allocated_at: UtcTimestamp

    def __post_init__(self) -> None:
        if not isinstance(self.amount, ResourceQuantity) or self.amount.quantity < 0:
            raise SettlementError("amount must be a non-negative ResourceQuantity")
        object.__setattr__(self, "allocated_at", normalize_utc(self.allocated_at))


@dataclass(frozen=True, slots=True)
class Settlement:
    reservation: Reservation
    cost_allocation: CostAllocation
    transaction: EconomicTransaction | None
    released: ResourceQuantity


def settle(
    *,
    reservation: Reservation,
    report: UsageReport,
    pricing: PricingVersion,
    available_account: ResourceAccount,
    consumed_account: ResourceAccount,
    at: datetime,
    trace: TraceContext,
) -> Settlement:
    point = normalize_utc(at)
    if reservation.state is not ReservationState.ACTIVE:
        raise SettlementError("only an ACTIVE reservation can be settled")
    if report.organization_id != reservation.organization_id:
        raise SettlementError("usage and reservation organizations differ")
    if pricing.organization_id != reservation.organization_id:
        raise SettlementError("pricing and reservation organizations differ")
    if pricing.resource_id != reservation.resource_id:
        raise SettlementError("pricing resource differs from reserved resource")
    if pricing.resource_unit != reservation.quantity.unit:
        raise SettlementError("pricing unit differs from reserved unit")
    if not pricing.is_effective_at(report.reported_at):
        raise SettlementError("pricing version was not in force at usage time")
    for account, kind in (
        (available_account, ResourceAccountType.AVAILABLE),
        (consumed_account, ResourceAccountType.CONSUMED),
    ):
        if (
            account.account_type is not kind
            or account.resource_id != reservation.resource_id
            or account.organization_id != reservation.organization_id
        ):
            raise SettlementError(f"{kind.value} account does not match reservation")

    amount = pricing.price(report)
    if amount > reservation.quantity:
        raise SettlementError(
            f"cost {amount.quantity} exceeds reservation {reservation.quantity.quantity}"
        )
    stem = report.usage_report_id.value
    transaction = None
    if amount.quantity > 0:
        transaction = EconomicTransaction(
            EconomicTransactionId(f"{stem}:consume"),
            reservation.organization_id,
            EconomicTransactionType.CONSUME,
            point,
            report.reported_at,
            trace,
            (
                LedgerPosting(
                    reservation.resource_id,
                    available_account.resource_account_id,
                    -amount,
                ),
                LedgerPosting(
                    reservation.resource_id,
                    consumed_account.resource_account_id,
                    amount,
                ),
            ),
        )
    allocation = CostAllocation(
        CostAllocationId(f"{stem}:allocation"),
        reservation.organization_id,
        report.usage_report_id,
        pricing.pricing_version_id,
        reservation.reservation_id,
        reservation.budget_id,
        reservation.resource_id,
        amount,
        None if transaction is None else transaction.economic_transaction_id,
        point,
    )
    return Settlement(
        reservation=reservation.committed(point),
        cost_allocation=allocation,
        transaction=transaction,
        released=reservation.quantity - amount,
    )
