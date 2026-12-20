"""Deterministic capability authorization over grant facts (AEOS-RUN-002).

The evaluator answers one question: may this actor exercise this exact
capability in this organization at this instant? It returns a durable
``GovernanceDecision``; it never reads the clock or storage. Grants may name the
actor directly or one of the role/role-assignment identities the caller has
already resolved for that actor. Policy-driven ``REQUIRE_APPROVAL`` arrives with
WAIT/RESUME (RUN-003); v0.1 here yields only ``ALLOW`` or ``DENY``.
"""

from collections.abc import Iterable
from datetime import datetime

from aeos.core import (
    ActorRef,
    GovernanceDecisionId,
    OrganizationId,
    RoleAssignmentId,
    RoleId,
    TraceContext,
    VersionRef,
    normalize_utc,
)
from aeos.governance.domain.decision import (
    GovernanceDecision,
    GovernanceDecisionResult,
)
from aeos.governance.domain.permission import PermissionCapability, PermissionGrant


def authorize_capability(
    *,
    decision_id: GovernanceDecisionId,
    organization_id: OrganizationId,
    actor: ActorRef,
    capability: PermissionCapability,
    grants: Iterable[PermissionGrant],
    constitution_version: VersionRef,
    at: datetime,
    trace: TraceContext,
    actor_roles: Iterable[RoleId | RoleAssignmentId] = (),
) -> GovernanceDecision:
    if not isinstance(actor, ActorRef):
        raise ValueError("actor must be an ActorRef")
    if not isinstance(capability, PermissionCapability):
        raise ValueError("capability must be a PermissionCapability")
    point = normalize_utc(at)
    identities: set[object] = {actor, *actor_roles}
    matching = sorted(
        (
            grant
            for grant in grants
            if grant.organization_id == organization_id
            and grant.capability == capability
            and grant.grantee in identities
            and grant.is_effective_at(point)
        ),
        key=lambda grant: grant.permission_grant_id.value,
    )
    if matching:
        result = GovernanceDecisionResult.ALLOW
        reason = f"capability {capability.value} granted by " + ", ".join(
            grant.permission_grant_id.value for grant in matching
        )
    else:
        result = GovernanceDecisionResult.DENY
        reason = f"no effective grant for capability {capability.value}"
    policies = tuple(dict.fromkeys(grant.policy_version for grant in matching))
    return GovernanceDecision(
        governance_decision_id=decision_id,
        organization_id=organization_id,
        result=result,
        reason=reason,
        constitution_version=constitution_version,
        policy_versions=policies,
        trace=trace,
        decided_at=point,
        evaluated_actor=actor,
    )
