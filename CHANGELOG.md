# Changelog

## Unreleased

### Fixed
- `governance_decision_policies` metadata now declares the composite
  primary key that migration 0001 already created (metadata-only fix).

### Added
- AEOS-RUN-003: WAIT/RESUME for human approval. `ApprovalRule` makes
  governance return REQUIRE_APPROVAL; `start_node_attempt` parks the node
  (and workflow) as WAITING with an `ApprovalRequest` and a durable
  `WaitCondition`; `decide_approval` applies each callback once through the
  inbox (duplicate, late, unmatched and unauthorized callbacks are recorded
  but never resume); `expire_waits` times out overdue waits. New WAITING
  statuses for node and workflow runs; migration `0004_approval_waits`.
- AEOS-ECO-004: usage reports, pricing versions, settlement into the
  balanced ledger and `complete_node_attempt`; migration
  `0003_usage_pricing_settlement`.
- AEOS-RUN-002: governed attempt start (authorization, budget reservation,
  attempt + execution lease in one transaction), in-memory and PostgreSQL
  stores, migration `0002_execution_leases`.
- AEOS-RUN-001: deterministic workflow readiness evaluator, provider-free
  executor port (`aeos.runtime`) and scripted `FakeCodeExecutor`.
- Initial repository foundation.
