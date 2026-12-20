"""ECO-004: usage -> price -> settlement, and attempt completion."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from aeos.core import (
    NodeAttemptId,
    NodeRunId,
    PricingVersionId,
    ResourceAccountId,
    ResourceQuantity,
    ResourceUnit,
    UsageReportId,
    VersionRef,
)
from aeos.economics.domain.account import ResourceAccount, ResourceAccountType
from aeos.economics.domain.availability import available_quantity
from aeos.economics.domain.errors import (
    InvalidPricingVersion,
    InvalidUsageReport,
    SettlementError,
    UnpricedUsage,
)
from aeos.economics.domain.reservation import Reservation, ReservationState
from aeos.economics.domain.settlement import (
    PricingRate,
    PricingVersion,
    UsageReport,
    settle,
)
from aeos.economics.domain.transaction import EconomicTransactionType
from aeos.infrastructure.executors import FakeCodeExecutor
from aeos.infrastructure.runtime import InMemoryAttemptStore, InMemoryRuntimeState
from aeos.runtime import (
    AttemptCompletion,
    AttemptStart,
    StartNodeAttempt,
    AttemptCompletionOutcome,
    AttemptStartOutcome,
    CompleteNodeAttempt,
    ExecutionOutcome,
    ExecutionRequest,
    complete_node_attempt,
    start_node_attempt,
)
from aeos.workflows import NodeAttemptStatus, NodeRunStatus, WorkflowRunStatus

from runtime_fixtures import (
    BUDGET,
    CREDITS,
    ORG,
    RUN,
    T0,
    FixedClock,
    command,
    state,
    trace,
)

PRICING = PricingVersionId("price-1")
TOKENS = ResourceUnit("token")


def pricing(**kw: object) -> PricingVersion:
    values: dict[str, object] = dict(
        pricing_version_id=PRICING,
        organization_id=ORG,
        version_ref=VersionRef("pricing", "1"),
        resource_id=CREDITS,
        resource_unit=ResourceUnit("credit"),
        rates=(PricingRate(TOKENS, Decimal("0.001")),),
        effective_from=T0,
    )
    values.update(kw)
    return PricingVersion(**values)  # type: ignore[arg-type]


AVAILABLE = ResourceAccount(
    ResourceAccountId("acc-avail"), ORG, CREDITS, ResourceAccountType.AVAILABLE
)
CONSUMED = ResourceAccount(
    ResourceAccountId("acc-consumed"), ORG, CREDITS, ResourceAccountType.CONSUMED
)


def full_state(limit: str = "10") -> InMemoryRuntimeState:
    s = state(limit)
    s.pricing_versions[PRICING] = pricing()
    s.accounts[AVAILABLE.resource_account_id] = AVAILABLE
    s.accounts[CONSUMED.resource_account_id] = CONSUMED
    return s


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def start(
    s: InMemoryRuntimeState, cmd: StartNodeAttempt, minute: int = 1
) -> AttemptStart:
    return start_node_attempt(
        lambda: InMemoryAttemptStore(s), FixedClock(at(minute)), cmd
    )


def finish(
    s: InMemoryRuntimeState,
    attempt_id: NodeAttemptId,
    outcome: ExecutionOutcome = ExecutionOutcome.SUCCEEDED,
    tokens: str = "2500",
    minute: int = 2,
    owner: str = "worker-1",
    final: bool = False,
) -> AttemptCompletion:
    return complete_node_attempt(
        lambda: InMemoryAttemptStore(s),
        FixedClock(at(minute)),
        CompleteNodeAttempt(
            attempt_id,
            owner,
            outcome,
            (ResourceQuantity(tokens, TOKENS),),
            PRICING,
            trace(f"done-{attempt_id.value}-{minute}"),
            final=final,
        ),
    )


# --- domain ----------------------------------------------------------------


def report(tokens: str = "2500", unit: ResourceUnit = TOKENS) -> UsageReport:
    return UsageReport(
        UsageReportId("u-1"),
        ORG,
        NodeAttemptId("na-1"),
        (ResourceQuantity(tokens, unit),),
        at(2),
        trace(),
    )


def test_pricing_converts_usage_and_refuses_unpriced_units() -> None:
    assert pricing().price(report()) == ResourceQuantity("2.5", "credit")
    with pytest.raises(UnpricedUsage):
        pricing().price(report(unit=ResourceUnit("second")))


@pytest.mark.parametrize(
    "kw",
    [
        {"rates": ()},
        {"rates": (PricingRate(TOKENS, Decimal(1)), PricingRate(TOKENS, Decimal(2)))},
        {"effective_until": T0},
    ],
)
def test_invalid_pricing_versions_are_rejected(kw: dict[str, object]) -> None:
    with pytest.raises(InvalidPricingVersion):
        pricing(**kw)


def test_negative_price_and_negative_or_duplicate_usage_are_rejected() -> None:
    with pytest.raises(InvalidPricingVersion):
        PricingRate(TOKENS, Decimal("-1"))
    with pytest.raises(InvalidUsageReport):
        report(tokens="-1")
    with pytest.raises(InvalidUsageReport):
        UsageReport(
            UsageReportId("u"),
            ORG,
            NodeAttemptId("na"),
            (ResourceQuantity(1, TOKENS), ResourceQuantity(2, TOKENS)),
            at(2),
            trace(),
        )


def _reservation() -> Reservation:
    s = full_state()
    result = start(s, command())
    assert result.reservation is not None
    return result.reservation


def test_settlement_consumes_actual_cost_and_returns_the_rest() -> None:
    reservation = _reservation()
    result = settle(
        reservation=reservation,
        report=report(),
        pricing=pricing(),
        available_account=AVAILABLE,
        consumed_account=CONSUMED,
        at=at(2),
        trace=trace(),
    )
    assert result.reservation.state is ReservationState.COMMITTED
    assert result.cost_allocation.amount == ResourceQuantity("2.5", "credit")
    assert result.released == ResourceQuantity("1.5", "credit")
    assert result.transaction is not None
    assert result.transaction.transaction_type is EconomicTransactionType.CONSUME
    assert sum(p.quantity.quantity for p in result.transaction.postings) == 0


def test_zero_cost_settles_without_ledger_transaction() -> None:
    result = settle(
        reservation=_reservation(),
        report=report(tokens="0"),
        pricing=pricing(),
        available_account=AVAILABLE,
        consumed_account=CONSUMED,
        at=at(2),
        trace=trace(),
    )
    assert result.transaction is None
    assert result.cost_allocation.amount.quantity == 0


@pytest.mark.parametrize(
    "kw, match",
    [
        ({"report": "overrun"}, "exceeds"),
        ({"available_account": CONSUMED}, "available"),
        ({"pricing": pricing(effective_from=at(10))}, "in force"),
        ({"pricing": pricing(resource_unit=ResourceUnit("usd"))}, "unit"),
    ],
)
def test_settlement_refusals(kw: dict[str, object], match: str) -> None:
    args: dict[str, object] = dict(
        reservation=_reservation(),
        report=report(),
        pricing=pricing(),
        available_account=AVAILABLE,
        consumed_account=CONSUMED,
        at=at(2),
        trace=trace(),
    )
    if kw.get("report") == "overrun":
        kw = {"report": report(tokens="4001")}
    args.update(kw)
    with pytest.raises(SettlementError, match=match):
        settle(**args)  # type: ignore[arg-type]


# --- service ---------------------------------------------------------------------


def test_full_workflow_runs_settles_and_completes() -> None:
    s = full_state()
    executor = FakeCodeExecutor()
    for node, minute in (("a", 1), ("b", 3)):
        started = start(s, command(node, key=f"start-{node}"), minute)
        assert started.outcome is AttemptStartOutcome.STARTED
        assert started.attempt is not None
        result = executor.execute(
            ExecutionRequest(
                RUN,
                started.attempt.node_run_id,
                s.node_runs[started.attempt.node_run_id].node_definition_id,
                started.attempt.node_attempt_id,
                started.attempt.attempt_number,
            )
        )
        done = finish(
            s, started.attempt.node_attempt_id, result.outcome, minute=minute + 1
        )
        assert done.outcome is AttemptCompletionOutcome.COMPLETED

    assert s.runs[RUN].status is WorkflowRunStatus.SUCCEEDED
    assert all(n.status is NodeRunStatus.SUCCEEDED for n in s.node_runs.values())
    assert all(r.state is ReservationState.COMMITTED for r in s.reservations.values())
    assert all(lease.released_at is not None for lease in s.leases.values())
    consumed = sum(
        p.quantity.quantity
        for t in s.transactions.values()
        for p in t.postings
        if p.resource_account_id == CONSUMED.resource_account_id
    )
    assert consumed == Decimal("5.0")
    left = available_quantity(
        s.budgets[BUDGET],
        CREDITS,
        s.reservations.values(),
        at(10),
        ResourceQuantity("1", "credit"),
        at(15),
        s.allocations.values(),
    )
    assert left == ResourceQuantity("5.0", "credit")


def test_failed_attempt_is_settled_and_node_can_retry() -> None:
    s = full_state()
    first = start(s, command())
    assert first.attempt is not None
    done = finish(
        s, first.attempt.node_attempt_id, ExecutionOutcome.FAILED, tokens="1000"
    )
    assert done.attempt is not None and done.attempt.status is NodeAttemptStatus.FAILED
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.RUNNING
    retry = start(s, command(key="retry"), minute=3)
    assert retry.outcome is AttemptStartOutcome.STARTED
    assert retry.attempt is not None and retry.attempt.attempt_number == 2


def test_final_failure_fails_node_and_workflow() -> None:
    s = full_state()
    first = start(s, command())
    assert first.attempt is not None
    finish(s, first.attempt.node_attempt_id, ExecutionOutcome.FAILED, final=True)
    assert s.node_runs[NodeRunId("nr-a")].status is NodeRunStatus.FAILED
    assert s.runs[RUN].status is WorkflowRunStatus.FAILED


def test_completion_is_idempotent() -> None:
    s = full_state()
    first = start(s, command())
    assert first.attempt is not None
    finish(s, first.attempt.node_attempt_id)
    commits = s.commits
    again = finish(s, first.attempt.node_attempt_id, minute=3)
    assert again.outcome is AttemptCompletionOutcome.ALREADY_COMPLETED
    assert s.commits == commits
    assert len(s.allocations) == 1


def test_wrong_owner_or_expired_lease_cannot_complete() -> None:
    s = full_state()
    first = start(s, command())
    assert first.attempt is not None
    attempt_id = first.attempt.node_attempt_id
    assert finish(s, attempt_id, owner="intruder").outcome is (
        AttemptCompletionOutcome.LEASE_LOST
    )
    assert finish(s, attempt_id, minute=30).outcome is (
        AttemptCompletionOutcome.LEASE_LOST
    )
    assert not s.allocations


def test_settled_cost_still_limits_future_reservations() -> None:
    s = full_state(limit="6")
    first = start(s, command(qty="4"))
    assert first.attempt is not None
    finish(s, first.attempt.node_attempt_id, tokens="4000")  # spends all 4
    blocked = start(s, command("b", key="b", qty="4"), minute=3)
    assert blocked.outcome is AttemptStartOutcome.BUDGET_EXHAUSTED
    ok = start(s, command("b", key="b2", qty="2"), minute=3)
    assert ok.outcome is AttemptStartOutcome.STARTED
