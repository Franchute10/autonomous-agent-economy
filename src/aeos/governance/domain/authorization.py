"""Deterministic capability authorization over grant facts (AEOS-RUN-002).

The evaluator answers one question: may this actor exercise this exact
capability in this organization at this instant? It returns a durable
``GovernanceDecision``; it never reads the clock or storage. Grants may name the
actor directly or one of the role/role-assignment identities the caller has
already resolved for that actor.

An ``ApprovalRule`` (RUN-003) makes an otherwise granted capability yield
``REQUIRE_APPROVAL`` until the caller supplies the id of an approving
``ApprovalDecision``; without an effective grant the result is always ``DENY``.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from aeos.core import (
    ActorRef,
    ApprovalDecisionId,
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


@dataclass(frozen=True, slots=True)
class ApprovalRule:
    """Policy fact: this capability needs approval by a holder of a role."""

    organization_id: OrganizationId
    capability: PermissionCapability
    required_role_id: RoleId
    policy_version: VersionRef
    approval_ttl: timedelta

    def __post_init__(self) -> None:
        if not isinstance(self.organization_id, OrganizationId):
            raise ValueError("organization_id must be an OrganizationId")
        if not isinstance(self.capability, PermissionCapability):
            raise ValueError("capability must be a PermissionCapability")
        if not isinstance(self.required_role_id, RoleId):
            raise ValueError("required_role_id must be a RoleId")
        if not isinstance(self.policy_version, VersionRef):
            raise ValueError("policy_version must be a VersionRef")
        if not isinstance(
            self.approval_ttl, timedelta
        ) or self.approval_ttl <= timedelta(0):
            raise ValueError("approval_ttl must be a positive timedelta")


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
    approval_rules: Iterable[ApprovalRule] = (),
    approval: ApprovalDecisionId | None = None,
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
    rules = sorted(
        (
            rule
            for rule in approval_rules
            if rule.organization_id == organization_id and rule.capability == capability
        ),
        key=lambda rule: (rule.required_role_id.value, str(rule.policy_version)),
    )
    if matching:
        result = GovernanceDecisionResult.ALLOW
        reason = f"capability {capability.value} granted by " + ", ".join(
            grant.permission_grant_id.value for grant in matching
        )
        if rules and approval is None:
            result = GovernanceDecisionResult.REQUIRE_APPROVAL
            reason += "; approval required from role " + ", ".join(
                rule.required_role_id.value for rule in rules
            )
        elif rules and approval is not None:
            reason += f"; approved by {approval.value}"
    else:
        result = GovernanceDecisionResult.DENY
        reason = f"no effective grant for capability {capability.value}"
    policies = tuple(
        dict.fromkeys(
            [grant.policy_version for grant in matching]
            + ([rule.policy_version for rule in rules] if matching else [])
        )
    )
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
