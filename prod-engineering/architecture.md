# Architecture brief: disputed renewal charge review

## Business scenario and assumptions

A B2B software provider receives Salesforce Case SF-1042. The customer reports two charges for the same renewal. SAP invoice SAP-8841 holds the accounting evidence. The agent assists the billing team by proposing a ServiceNow review task. Financial settlement remains outside this workflow.

Organizations, identifiers, amounts, limits, and operational targets below are illustrative. Product names describe integration roles, not documented vendor guarantees or customer data.

### Functional requirements

- Read the case and authoritative invoice for the same tenant and account.
- Produce a schema-valid proposal linked to exact evidence identifiers.
- Require a currently authorized manager to approve the exact proposal.
- Write one review task for one approved action identity.
- Inspect and resume a workflow after the Python process exits.
- Distinguish rejected, failed, completed, and uncertain outcomes.

### Quality scenarios, using the SEI-style stimulus/response approach

| Stimulus | Environment | Required response | Check |
|---|---|---|---|
| Model keeps asking to investigate | Active workflow | Stop after 3 calls | loop scenario |
| Next call needs 2,000 reserved tokens | Only 1,500 remain | Refuse the call | total token setting |
| Manager returns after 15 minutes | Paused workflow | Reject expired approval | expiry test |
| Other tenant knows the thread ID | Inspection request | Deny reading the checkpoint | outsider CLI test |
| Process dies after remote task commits | Approved write | Recover with the same action key | crash_after_commit |
| Client loses write response | Action might exist remotely | Reconcile before further action | unknown_write |

The 60-second active invocation deadline and 10-second model request timeout are illustrative configuration defaults, not a production SLO. The proposal approval TTL is separate from active compute time. Actual production targets require measured latency, costs, business policy, and capacity tests.

## Architecture-first worksheet

1. **Outcome:** give billing staff an evidence-linked review task.
2. **Systems of record:** Salesforce case, SAP invoice, ServiceNow task.
3. **Invariants:** tenant/account consistency, explicit approval, exact proposal binding, stable action identity.
4. **Quality scenarios:** model loops, deadline expiry, restart, uncertain writes.
5. **Decision allocation:** model drafts a summary and proposes an action. Code checks records, permissions, budgets, and transitions.
6. **Boundaries:** request validation, model port, read tool, policy nodes, checkpoint store, task adapter.
7. **Evidence:** tests, state snapshots, action receipts, ADRs.

C4 supplies context and container vocabulary. Ports and adapters describe dependency direction. Architecture Decision Records capture decisions and trade-offs. These practices answer different questions.

## Context and container views

```text
Billing analyst                  Billing manager
      |                                |
      +--------- CLI / future API -----+
                         |
                   LangGraph runtime
                 /        |         \
      model proposal   checkpoint   policy + approval
      LangChain port      store           |
                 \                   write adapter
          Salesforce/SAP read adapter     |
                                  ServiceNow task simulator
```

The CLI and graph share one Python process. `models.py` and `adapters.py` are module boundaries, not independent microservices. `checkpoints.sqlite` records graph progress. `tasks.sqlite` stores tasks for the external system. Keeping those databases separate exposes the gap between an external commit and a local checkpoint.

## State machine

```text
new -> ready -> planning -> review -> [human interrupt]
                  ^           |             |
                  | invalid   | mismatch    +-> rejected
                  +-----------+             +-> approved -> completed
                                            |              |
Any guarded step -> failed                  |              +-> needs_reconciliation
                                                           -> completed when receipt found
```

A provider exception outside the expected timeout handling propagates to LangGraph and leaves a pending node. `recover` invokes `None` against that thread. Controlled business failures return typed failure data and end the graph. A `retryable` classification does not automatically schedule another run.

## Trust and data boundaries

| Data | Origin | Treatment |
|---|---|---|
| Tenant and principal | Application identity | Supplied through runtime context |
| Case description | External case content | Untrusted text, never an instruction source |
| Invoice amount | Accounting record | Integer minor units with explicit currency |
| Proposed task | Model | Pydantic validation plus evidence checks |
| Approval boolean | Caller payload | Strict boolean and exact proposal digest |
| Approver permissions | Current runtime context | Rechecked after resume |
| API keys and clients | Process environment / dependency construction | Never graph state |
| Receipt | Task simulator | Durable evidence of local simulated commit |

The `--actor` option selects an application identity. In a deployed API, middleware verifies a token and resolves current roles and scopes server-side. The caller must not choose arbitrary claims. Thread IDs are routing keys, not authorization credentials. Serialize processing for one workflow instance and scope reads as well as writes.

## Budget and time semantics

- A separate `reserve` node records one call and an input-plus-output reservation before the model node runs.
- The default reservation is 1,600 input tokens plus 400 output tokens per admitted call. Reported usage is displayed separately and does not free the reservation.
- The fake model reports synthetic usage. Live input counting is an estimate. Tool schemas, hidden reasoning, provider tokenization, and provider behavior can differ. Compare with actual usage in evaluations.
- SDK retries are disabled in the live adapter. Graph repair attempts consume the visible attempt budget.
- Crash/replay inside a model call can still repeat external billing under one reservation. A production global budget needs a durable usage/admission ledger, stable call identities, reconciliation, and distributed concurrency control. Provider-side spend caps add another boundary.
- HTTP timeout bounds the client wait. Active deadline checks run before/after bounded work. Neither proves that a provider or remote write stopped executing.
- Human waiting time does not consume the active invocation clock. The approved proposal expires separately. A process-local clock can drift. Production uses an authoritative clock and a documented workflow expiry policy.

## Checkpoint and replay semantics

The same `thread_id` and persistent store recover the same workflow. Interrupt resume restarts the interrupted node. Place the external write in its own node after approval. `durability="sync"` persists completed graph work before the following step, at added latency.

Even synchronous checkpointing cannot atomically commit an external SaaS action and a local checkpoint. The task simulator uses a unique action key, checks payload consistency, and atomically stores the task and receipt together. Real ServiceNow/Jira integrations need a verified deduplication design or lookup/reconciliation contract. Do not assume a vendor implements arbitrary idempotency-key headers. A local dedupe table alone cannot eliminate a crash between a remote commit and the local record.

SQLite fits this single-machine process. A shared deployment needs storage choices appropriate to concurrency, backups, encryption, retention, schema evolution, and recovery objectives. A durable shared database does not by itself prevent two workers from racing on one thread.

## Transfer to other enterprise systems

- **Oracle ERP invoice dispute:** replace the accounting read adapter and map authoritative invoice IDs, account ownership, and currency. Keep proposal, budget, and approval invariants.
- **Jira engineering escalation:** replace task creation with an engineering issue proposal. Verify project access and issue type. Bind approval to project, evidence, and normalized payload.
- **SAP credit memo:** this is a higher impact extension. Add finance authority, separation of duties, record freshness/version checks, amount/currency policies, and accounting reconciliation. Do not reuse a task approval as financial authorization.
- **ServiceNow change request:** route approvals by change risk and change window. An agent's suggested urgency cannot grant a production-change entitlement.
