# Changelog

## Unreleased

### Added
- AEOS-RUN-002: governed attempt start (authorization, budget reservation,
  attempt + execution lease in one transaction), in-memory and PostgreSQL
  stores, migration `0002_execution_leases`.
- AEOS-RUN-001: deterministic workflow readiness evaluator, provider-free
  executor port (`aeos.runtime`) and scripted `FakeCodeExecutor`.
- Initial repository foundation.
