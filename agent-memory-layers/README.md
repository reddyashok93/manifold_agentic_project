# Agent memory layers

Postgres on `127.0.0.1:55442` stores four memory types used by [memory_live.py](memory_live.py).

## Reference docs

Single guide (concepts, architecture diagrams, trade-offs, implementation map):

- [docs/memory-layers-guide.md](docs/memory-layers-guide.md)
- [docs/memory-layers-guide.pdf](docs/memory-layers-guide.pdf)

```bash
open docs/memory-layers-guide.pdf
```

## Code map

Open [memory_live.py](memory_live.py). Section banners mark each type:

| # | Memory type | Functions | Table | Real LLM? |
|---|---|---|---|---|
| 1 | Semantic preference | `save_preference`, `recall`, `propose`, `approve` | `app.memory_items` | Consumed in `draft_live` |
| 2 | Episodic outcomes | `episode_record`, `episodes`, `list_episodes` | `app.episodes` | Consumed in `draft_live` |
| 3 | Procedural playbook | `procedure_save`, `procedure_recall`, `BILLING_REVIEW_STEPS` | `app.procedures` | Consumed in `draft_live` |
| 4 | Conversation summary | `chat_seed`, `compact_turns`, `summarize_with_llm`, `persist_summary` | `app.conversation_summaries` | Written by `summarize_with_llm` |
| 5 | Context + draft | `assemble_context`, `show_context`, `draft_live` | (reads all above) | `draft_live` calls the model |

### Where the real LLM call happens

1. **`summarize_with_llm`** — turns prior chat turns into `summary_text`, then `persist_summary` stores it in Postgres so another process can load it.
2. **`draft_live`** — builds the full memory context with `assemble_context` (no model yet), then invokes the model to draft a billing review.

Writes for semantic, episodic, and procedural memory stay in application code. The model reads those layers; it does not invent approvals or permissions.

Fixture path (no API key): `summarize` uses `compact_turns`. Live path: `summarize-live` and `draft-live` require `OPENAI_API_KEY`.

## Start the database

```bash
docker compose up -d --wait
```

Fresh volumes load [schema.sql](schema.sql) automatically. For an existing volume:

```bash
docker compose exec -T db psql -U memory_lab -d memory_lab < schema_memory_layers.sql
```

```bash
docker compose exec -T db psql -U memory_lab -d memory_lab -c '\dt app.*'
```

Copy [`.env.example`](.env.example) to `.env`. Set `MEMORY_LAB_ACCOUNT`. For live LLM commands also set `OPENAI_API_KEY` (and optionally `MEMORY_LAB_MODEL`).

## Run through the layers

```bash
# 1) Semantic preference
python memory_live.py init-checkpoint
python memory_live.py propose concise
python memory_live.py approve <thread_id>
python memory_live.py stored
python memory_live.py context SF-1042

# 2) Episodic
python memory_live.py episode-record SF-1042 review_drafted
python memory_live.py episodes

# 3) Procedural
python memory_live.py procedure-save billing_review
python memory_live.py procedure-recall

# 4) Conversation summary — fixture (no API key)
python memory_live.py chat-seed thread-1
python memory_live.py summarize thread-1
python memory_live.py summary-show thread-1

# 4b) Conversation summary — live LLM write to shared storage
python memory_live.py summarize-live thread-1
python memory_live.py summary-show thread-1

# 5) Assemble layers, then live LLM consumption
python memory_live.py context SF-1042 thread-1
python memory_live.py draft-live SF-1042 thread-1
```

What to verify:

- Semantic preference survives across cases for the same account.
- An episode is a past event, not a grant of current permission.
- A procedure is process guidance, not a secret and not an approval.
- A conversation summary is durable shared state: `summarize-live` writes via the model, then any new process reads the same Postgres row.
- `draft_live` is where the model uses those layers; storage and policy stay outside the model.
