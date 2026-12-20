# Workflow Definition Domain

## RUN-003 waiting for human approval

`NodeRunStatus.WAITING` and `WorkflowRunStatus.WAITING` mean "persisted,
nothing running, resumable". Allowed transitions: node PENDING -> WAITING ->
PENDING | CANCELLED; workflow RUNNING -> WAITING -> RUNNING | FAILED |
CANCELLED. `evaluate_readiness` lists waiting nodes in
`waiting_on_condition` and returns the WAITING verdict when nothing is ready
or running but a node waits.

Flow (all in `aeos.runtime`):

1. An `ApprovalRule(organization, capability, required_role, policy, ttl)`
   turns an ALLOW into REQUIRE_APPROVAL. `start_node_attempt` then writes, in
   one unit of work, the decision, an `ApprovalRequest` (`<node_run>:approval`,
   expires after the rule's ttl) and an ACTIVE `WaitCondition`
   (`<node_run>:wait`, correlation `approval:<request>`), and parks the node.
   No budget is reserved and no attempt exists while waiting.
2. `decide_approval(DecideApproval(event_id, ...))` records the callback in
   the inbox first. A repeated `event_id` returns DUPLICATE and writes
   nothing; an unknown request is UNMATCHED; a decider without the required
   role is UNAUTHORIZED; a callback after the wait closed or its deadline is
   LATE. Only the first valid callback is APPLIED: APPROVE satisfies the wait
   and returns the node to PENDING (the workflow to RUNNING); DENY cancels the
   node and fails the workflow when nothing else can advance.
3. The next `start_node_attempt` finds the recorded approval, governance
   allows, and the attempt starts normally (reservation, attempt, lease).
4. `expire_waits(clock)` times out overdue waits, expires the request,
   cancels the node and re-evaluates the workflow.

PostgreSQL serializes competing callbacks with `SELECT ... FOR UPDATE` on the
wait row; `inbox_events.event_id` is the primary key, so a callback is stored
at most once.

## RUN-002 governed attempt start

`aeos.runtime.start_node_attempt(store_factory, clock, StartNodeAttempt)` runs
steps 1–6 of the mandatory pre-execution sequence as one unit of work:
eligibility (readiness for a `PENDING` node; retry only after a failed or
cancelled last attempt for a `RUNNING` node), governance
(`aeos.governance.domain.authorization.authorize_capability`, which returns a
durable `GovernanceDecision`, `ALLOW` or `DENY`), economics
(`aeos.economics.domain.availability.reserve`, which counts active and
committed reservations against the budget limit) and workflows (start the
workflow/node runs, create attempt N as `RUNNING` and its `ExecutionLease`).

Outcomes: `STARTED`, `ALREADY_STARTED` (same idempotency key replayed),
`NOT_READY`, `ALREADY_RUNNING` (active lease), `RECOVERY_REQUIRED` (running
attempt without an active lease, left to RUN-005), `DENIED` and
`BUDGET_EXHAUSTED`. A denial or exhausted budget still commits the governance
decision and nothing else. Attempt, lease and reservation identities derive
from the node run and attempt number, so retries of the same command cannot
duplicate work.

Adapters: `InMemoryAttemptStore` (tests/simulation) and
`SqlAlchemyAttemptStore` (PostgreSQL), which locks the node run and the budget
row with `SELECT … FOR UPDATE` and relies on the unique
`(node_run_id, attempt_number)` and `execution_leases.node_attempt_id`
constraints. Migration `0002_execution_leases` adds the lease table.
`REQUIRE_APPROVAL`/WAIT (RUN-003), settlement (ECO-004) and recovery of
expired leases (RUN-005) remain out of scope.

## RUN-001 readiness evaluation and fake executor

`evaluate_readiness(definition, node_runs)` is a pure domain function in
`aeos.workflows.domain.readiness`. Given the frozen `WorkflowDefinition` and
exactly one `NodeRun` per node of a single `WorkflowRun`, it returns an
immutable `ReadinessReport` that lists, in definition node order, the nodes
that are `ready`, `running`, `waiting_on_dependencies`, `blocked`,
`succeeded` and `failed`, plus a `ReadinessVerdict`:

| Verdict | Meaning |
| --- | --- |
| `ADVANCEABLE` | at least one node is ready or running |
| `COMPLETED` | every node succeeded |
| `FAILED` | nothing ready or running and at least one node failed/was cancelled |
| `STALLED` | pending nodes remain, none can start and nothing failed (e.g. a cycle) |

A `PENDING` node is ready when every predecessor `SUCCEEDED`; entry nodes
without incoming edges are ready immediately. A `PENDING` node with a failed or
cancelled predecessor, direct or transitive, is blocked. Loops have no
iteration identities yet, so an unenterable cycle is reported as `STALLED`.
Missing, duplicate, foreign or mixed-run `NodeRun` inputs raise
`InvalidReadinessInput`. The function reads no clock, performs no I/O and
mutates nothing.

`aeos.runtime` defines the provider-free executor port: `ExecutionRequest`
(one numbered attempt plus an opaque `bytes` payload), `ExecutionResult`
(`SUCCEEDED`/`FAILED`, output bytes and their SHA-256, mandatory `error_code`
on failure) and the `CodeExecutor` protocol.
`aeos.infrastructure.executors.FakeCodeExecutor` implements it
deterministically: output depends only on the request, failures are scripted
per `(node_definition_id, attempt_number)`, and repeating an attempt identity
returns the first result without executing again (reusing it with a different
request is rejected).

Still deferred to later tasks: the governed attempt/lease transaction and
budget reservation (RUN-002), cost settlement (ECO-004), WAIT/RESUME
(RUN-003), outbox/external actions (RUN-004), crash recovery (RUN-005) and real
model/tool executors (MODEL-001, TOOL-001). The acceptance test in
`tests/acceptance/test_run001_fake_drive.py` drives a workflow in memory as
test scaffolding only; it is not a runtime service.

## WF-002 execution state

WF-001 definitions and WF-002 execution state are deliberately separate:
`WorkflowDefinition` is an immutable, versioned static graph, while
`WorkflowRun` is one logical execution instance identified by a
`WorkflowDefinitionId`. `NodeDefinition` is a static node description;
`NodeRun` is that node's logical occurrence inside a `WorkflowRun`; and
`NodeAttempt` is one concrete execution attempt of a `NodeRun`. One `NodeRun`
may therefore have zero or more separately stored `NodeAttempt` records over
its lifetime. These models contain references, not embedded definitions,
graphs, attempts, payloads, or execution callbacks.

The status sets and permitted transitions are:

| Model | Statuses | Permitted transitions |
| --- | --- | --- |
| `WorkflowRun` | `PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED` | `PENDING → RUNNING/CANCELLED`; `RUNNING → SUCCEEDED/FAILED/CANCELLED` |
| `NodeRun` | `PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED` | `PENDING → RUNNING/CANCELLED`; `RUNNING → SUCCEEDED/FAILED/CANCELLED` |
| `NodeAttempt` | `PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED` | `PENDING → RUNNING/CANCELLED`; `RUNNING → SUCCEEDED/FAILED/CANCELLED` |

Terminal states cannot be reopened. WF-002 does not model readiness or
readiness evaluation. WF-002 does not implement `WAITING` or `PAUSED`
behavior. WAIT/RESUME comes later.

All three entities are frozen immutable snapshots. Lifecycle methods return a
new snapshot and never mutate the original. `created_at` is required;
`started_at` is populated when the entity enters `RUNNING`; and `finished_at`
is populated on a terminal transition. Timestamps are timezone-aware and
normalized through the Shared Kernel UTC helper; naive timestamps are
rejected. The ordering is `created_at ≤ started_at ≤ finished_at` wherever
the values exist. Cancellation before start is valid and records
`finished_at` while leaving `started_at` unset.

`NodeAttempt.attempt_number` is an exact Python `int`, must be at least 1,
rejects `bool`, and is immutable. Global uniqueness of
`(NodeRunId, attempt_number)` is **not yet** enforced; it belongs to future
persistence/application coordination.

There is no automatic orchestration in WF-002: creating a `WorkflowRun` does
not create `NodeRun` records, creating a `NodeRun` does not create attempts,
attempt state does not propagate to its node, node state does not propagate to
its workflow, and a failed attempt does not create a retry. A conceptual
lifecycle is `WorkflowRun: PENDING → RUNNING → SUCCEEDED`,
`NodeRun: PENDING → RUNNING → SUCCEEDED`, and
`NodeAttempt: PENDING → RUNNING → FAILED`, followed later by a separately
created `NodeAttempt #2`; automatic creation is not implemented.

Readiness evaluation, executors, retries and retry policy, WAIT/RESUME, leases,
scheduling, concurrency, persistence, recovery, governance gates, budget
reservations, model/tool calls, and Artifact/Audit integration are explicitly
deferred. The domain remains independent of runtime and infrastructure.

WF-001 contains only immutable workflow structure. `WorkflowDefinition` is an
exactly versioned graph owned by one `OrganizationId`; it is not a
`WorkflowRun`. Likewise, `NodeDefinition` is static structure, not a
`NodeRun` or `NodeAttempt`.

Nodes and edges are tuples and the entry-node collection is a tuple. A changed
graph is a new workflow definition/version. `NodeDefinition` has an identity,
name, approved descriptive `NodeKind`, and optional description. It contains
no executable implementation and no arbitrary configuration or JSON payload.
`EdgeDefinition` contains only an identity and unconditional source/target
node IDs; it has no executable condition.

The minimal node categories are `ACTION`, `DECISION`, and `END`. `ACTION`
describes future work without selecting an agent, model, tool, provider, or
implementation. `DECISION` is only a structural branching classification;
WF-001 contains no decision expressions or routing rules. `END` is an
explicit semantic end marker with no runtime behavior. An `END` node may not
be the source of an edge, but ordinary `ACTION` or `DECISION` nodes may still
be structural terminals.

Entries are explicit, one or more are supported, and an entry may have an
incoming edge. Terminal nodes are derived as nodes with no outgoing edges;
zero terminal nodes are allowed. A structural terminal is not runtime success
or completion.

Workflows are not required to be DAGs: multi-node cycles are allowed, while a
direct self-edge is rejected. Runtime loop bounds are not implemented here.
Every node must be reachable from an explicit entry, so disconnected nodes and
disconnected cycles are rejected.

WF-001 rejects duplicate node IDs, duplicate edge IDs, duplicate structural
source-to-target pairs, and missing edge references. It does not implement
`WorkflowRun`, `NodeRun`, `NodeAttempt`, WAIT/RESUME behavior, retries, leases,
scheduling, runtime execution, persistence, governance/economics execution,
models/tools, or automatic audit/artifact emission.

## Examples

- Single node: `A`, entry `A`, no edges; valid and structurally terminal.
- Linear: `A → B → C`, entry `A`; `C` is terminal.
- Cyclic: `A → B`, `B → A`, entry `A`; valid with no terminal nodes.
- Disconnected: entry `A`, `A → B`, plus `C → D → C`; invalid because `C` and
  `D` are unreachable.
