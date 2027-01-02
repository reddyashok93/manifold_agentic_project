# Agent memory layers

Postgres on `127.0.0.1:55442` stores four memory types used by [`memory_live.py`](../memory_live.py). This guide covers concepts, architecture diagrams, trade-offs, and the code map in one place.

Commands and setup: [../README.md](../README.md).

---

# Memory guide

Agent memory is durable application state that later turns or processes can reuse. It is not the same as the model’s temporary context window, and it is not the same as a LangGraph checkpoint of one workflow thread.

## Four questions before storing anything

1. **What claim is stored?** A preference, a past event, a playbook, or a derived summary.
2. **Who may write it?** Application code, an approved human action, or a model under policy.
3. **Who may read it?** Same tenant and account, or a broader scope.
4. **What authority does it carry?** Presentation preference, past event, process guidance, or untrusted derived text.

If those answers are unclear, do not store the value as “memory.” Keep it as a temporary message.

## Memory types in this project

| Type | Meaning | Example here | Authority label in context |
|---|---|---|---|
| Semantic | Stable fact or preference about the subject | `response_style = concise` | `presentation_preference_only` |
| Episodic | Something that happened in a past run | `review_drafted` for `SF-1042` | `past_event_not_current_permission` |
| Procedural | How work should be done | Billing review steps | `process_guidance_only` |
| Conversation summary | Compact history of prior turns | Durable summary for `thread-1` | `untrusted_derived_data` |

## What memory is not

| Mechanism | Role | Where it lives here |
|---|---|---|
| Prompt / tool messages | Current request evidence | Built in `build_messages` |
| LangGraph checkpoint | Resume one interrupted workflow | `PostgresSaver` tables from `init-checkpoint` |
| Shared memory tables | Cross-process durable recall | `app.memory_items`, `app.episodes`, `app.procedures`, `app.conversation_summaries` |

A checkpoint lets you resume approval of one preference proposal. Shared memory tables let a later process, or a different case for the same account, recall approved preferences, episodes, procedures, and summaries.

## Working memory versus durable memory

```text
Current invoke
  └── messages in RAM / model window     <- working context (assemble_context)
Persistent store
  └── Postgres app.* tables              <- durable memory (shared across processes)
Workflow resume store
  └── LangGraph checkpoints              <- thread progress, not preference catalog
```

`show_context` and `draft_live` assemble working context from durable rows. They do not treat the model as the system of record.

## Trust rules in this code

- Semantic preference is written only after approval (`propose` → interrupt → `approve` → `save_preference`).
- Episodes and procedures are written by application commands, not by free-form model text.
- Conversation summaries may be written by a fixture compressor or by `summarize_with_llm`, then stored as derived data.
- When memory is injected into context, each payload carries an `authority` field so the draft step cannot confuse preference, past event, playbook, and summary.

## Suggested run order

1. Show raw case evidence with no memory (`raw`, `evidence`).
2. Save a semantic preference and reopen context on another case.
3. Record an episode and inspect it as a past outcome, not permission.
4. Save a procedure and inspect it as guidance only.
5. Seed turns, summarize into Postgres, start a new process, re-read the same summary row.
6. Run `draft-live` only after the layers are visible in `context`.

---

# Architecture

This project runs one Postgres database and one Python CLI. There is no separate memory microservice.

## Container view

![Container view: CLI, Postgres, optional ChatOpenAI](visuals/diagrams/diagram-1.png)

*CLI → `memory_live.py` → Postgres (`memory_lab`); optional ChatOpenAI for summarize and draft.*

Compose file: [../compose.yaml](../compose.yaml). Schema: [../schema.sql](../schema.sql).

## Data model

![Data model: memory tables scoped by tenant and account](visuals/diagrams/diagram-2.png)

*Five `app.*` tables. Primary keys are scoped by `tenant_id` + `account_id` so recall is never global across accounts.*

## Runtime flows

### Semantic preference write

![Semantic preference write with interrupt and approve](visuals/diagrams/diagram-3.png)

*`propose` → interrupt → `approve` → `save_preference` into `app.memory_items`.*

### Conversation summary write

![Conversation summary write via LLM](visuals/diagrams/diagram-4.png)

*`chat-seed` → turns → `summarize_with_llm` → `persist_summary`. The fixture path replaces the LLM step with `compact_turns`.*

### Context assembly and draft

![Context assembly then optional draft](visuals/diagrams/diagram-5.png)

Important split:

- `assemble_context` is pure application assembly. No model call.
- `draft_live` is the consumption call. The model receives already-labeled memory.

## Process boundaries

| Concern | Owner | Not owned by |
|---|---|---|
| Identity (`TENANT`, `MEMORY_LAB_ACCOUNT`) | Environment / CLI | Model tool args |
| Preference approval | LangGraph interrupt + manager resume | Model free text |
| Episode / procedure writes | Explicit CLI commands | Unvalidated model output |
| Summary generation | Fixture or `summarize_with_llm` | Silent prompt stuffing |
| Draft generation | `draft_live` | Storage layer |

## Deployment shape in this project

One Compose service (`db`), local Python process, optional OpenAI call. A production deployment would typically add authenticated principals, RLS or equivalent scoping, retention jobs, and audited write paths. Those are outside the scope of this reference implementation.

---

# Trade-offs

This implementation favors inspectable shared storage over a full production memory platform.

## Design choices

| Decision | Choice here | Alternative not chosen | Why |
|---|---|---|---|
| Storage | One Postgres database | Vector DB, Redis, or files | One container; SQL is easy to inspect |
| Memory API | Explicit CLI commands | Autonomous agent tools that write memory | Keeps write authority outside the model |
| Semantic write | Human approval via interrupt | Auto-save model guesses | Preference becomes durable only after approval |
| Summary write | Fixture or optional live LLM | Always-on LLM summarizer | Works offline; live path is optional and marked |
| Context build | Deterministic `assemble_context` | Let the model choose what to remember each turn | Included layers are printable and testable |
| Scope key | `tenant_id` + `account_id` | Global user id only | Tenant isolation is visible in every query |
| Authority labels | JSON `authority` on injected messages | Unlabeled prose memory | Prevents treating summary or episode as permission |
| Checkpoints vs memory | Separate tables / roles | Stuff preferences into checkpoint state | Resume state is not a preference catalog |

## Trade-off details

### Shared Postgres versus in-process memory

**Benefit:** Another process can read the same summary or preference. That is why `summary-show` works after `summarize`.

**Cost:** Requires Compose, schema migration awareness, and careful expiry. Init scripts do not re-run on an existing volume.

### Explicit tables per memory type versus one generic `memories` table

**Benefit:** Constraints match the type (`response_style` values, episode outcomes, procedure key). `\d` on each table shows the contract.

**Cost:** Adding a fifth type needs schema and code changes. A generic JSON store would be more flexible and less safe.

### Model writes summary; application writes preference, episode, and procedure

**Benefit:** The only model-authored durable text is labeled `untrusted_derived_data`. High-impact preference and playbook writes stay in code.

**Cost:** Procedural and episodic examples are not “agent discovered.” They show storage and consumption, not autonomous memory formation.

### Fixture summarizer versus live summarizer

**Benefit:** Runs without API keys or spend.

**Cost:** Fixture compression is keyword-based and not a quality target. Live summarization needs credentials and can drift.

### Injecting memory into messages versus retrieval tools

**Benefit:** `context` prints exactly what the model would see.

**Cost:** No budgeted retrieval ranking. Everything recalled for the account is appended until omitted by later policy. Production systems need token budgets and ranking.

### LangGraph for preference approval only

**Benefit:** Reuses interrupt / resume for the preference write path.

**Cost:** Episodes, procedures, and summaries are not graph nodes. This is a memory architecture reference, not one unified agent graph for every write.

## Failure modes

| Failure | Behavior here | What it shows |
|---|---|---|
| Preference already exists | `save_preference` no-ops on conflict | Idempotent write behavior |
| Summary without turns | `summarize` exits with guidance | Derived memory needs source turns |
| Live LLM without key | Clear exit from `make_llm` | Live path is optional, not silent |
| Expired preference | `recall` ignores expired rows | TTL is part of the memory contract |
| Treating episode as permission | Authority label says otherwise | Past outcome ≠ current entitlement |

## When to change the design

- You need semantic retrieval over documents, not only a single preference key.
- Multiple writers need optimistic concurrency beyond the preference race example.
- Summaries must be cited back to turn ids with evaluation harnesses.
- Memory writes must be tool-mediated under policy for a broader agent runtime.

The package under `../memory/` covers more of those production concerns (RLS, events, knowledge retrieval). This folder is the compact reference implementation.

---

# Implementation map

Concept → table → functions → command.

## File map

| Path | Role |
|---|---|
| [../compose.yaml](../compose.yaml) | Postgres 17 on `127.0.0.1:55442` |
| [../schema.sql](../schema.sql) | Fresh-volume schema |
| [../schema_memory_layers.sql](../schema_memory_layers.sql) | Idempotent migration for existing volumes |
| [../memory_live.py](../memory_live.py) | CLI and memory logic |
| [../.env.example](../.env.example) | Account + optional live model settings |

## Concept to code

### 1. Semantic preference

| Piece | Location |
|---|---|
| Table | `app.memory_items` |
| Write | `save_preference` after `approve` |
| Read | `recall` |
| Commands | `propose`, `approve`, `stored`, `expire`, `race` |
| Injected as | `kind: approved_preference` inside `assemble_context` |

### 2. Episodic memory

| Piece | Location |
|---|---|
| Table | `app.episodes` |
| Write | `episode_record` |
| Read | `list_episodes` / `episodes` |
| Commands | `episode-record`, `episodes` |
| Injected as | `kind: past_workflow_outcome` |

### 3. Procedural memory

| Piece | Location |
|---|---|
| Playbook constant | `BILLING_REVIEW_STEPS` |
| Table | `app.procedures` |
| Write | `procedure_save` |
| Read | `recall_procedure` / `procedure_recall` |
| Commands | `procedure-save`, `procedure-recall` |
| Injected as | `kind: approved_procedure` |

### 4. Conversation summary

| Piece | Location |
|---|---|
| Source turns table | `app.conversation_turns` |
| Summary table | `app.conversation_summaries` |
| Seed | `chat_seed` |
| Fixture summarize | `compact_turns` via `summarize` |
| Live summarize | `summarize_with_llm` via `summarize-live` |
| Persist | `persist_summary` |
| Read | `recall_summary` / `summary_show` |
| Injected as | `kind: conversation_summary` |

### 5. Context assembly and LLM consumption

| Piece | Location |
|---|---|
| Assemble only | `assemble_context` |
| Print assembly | `show_context` |
| Live draft | `draft_live` → `make_llm` → `ChatOpenAI.invoke` |
| Shared LLM factory | `make_llm` |

## Real LLM call sites

Only these two functions call the model:

1. `summarize_with_llm` — write path for summary memory
2. `draft_live` — read/consume path for all assembled layers

Search `memory_live.py` for `REAL LLM CALL` to jump to both.

## How to walk the reference

1. Semantic: `propose` / `approve` / `context`
2. Episodic: `episode-record` / `context`
3. Procedural: `procedure-save` / `context`
4. Summary: `chat-seed` / `summarize` / `summary-show`
5. LLM boundary: `draft-live` when `OPENAI_API_KEY` is set
