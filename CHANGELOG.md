# Changelog

## Unreleased

### Added
- AEOS-ECO-004: usage reports, pricing versions, settlement into the
  balanced ledger and `complete_node_attempt`; migration
  `0003_usage_pricing_settlement`.
- AEOS-RUN-002: governed attempt start (authorization, budget reservation,
  attempt + execution lease in one transaction), in-memory and PostgreSQL
  stores, migration `0002_execution_leases`.
- AEOS-RUN-001: deterministic workflow readiness evaluator, provider-free
  executor port (`aeos.runtime`) and scripted `FakeCodeExecutor`.
- Initial repository foundation.
