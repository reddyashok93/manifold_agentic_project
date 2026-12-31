import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated

import psycopg
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from psycopg.rows import dict_row
from pydantic import ValidationError

from .context import build_context
from .contracts import (
    AccessDenied,
    Approval,
    Candidate,
    Conflict,
    Draft,
    Forgotten,
    State,
    fingerprint,
)
from .store import MemoryRepository


class RunState(State, total=False):
    messages: Annotated[list, add_messages]
    turn: int


@dataclass
class Context:
    repo: MemoryRepository
    settings: object


def assemble(state: RunState, runtime: Runtime[Context]):
    ctx = runtime.context
    pack = build_context(ctx.repo, ctx.settings, history=state.get("messages", [])[:-1])
    return {
        "manifest": pack.manifest,
        "turn": state.get("turn", 0) + 1,
        "status": "context_ready",
        "error": None,
    }


def model_draft(state: RunState, runtime: Runtime[Context]):
    ctx = runtime.context
    # Persisted sources may have changed since assembly.
    pack = build_context(ctx.repo, ctx.settings, history=state.get("messages", [])[:-1])
    ctx.repo.record_context(state["thread_id"], pack.manifest)
    if ctx.settings.model_provider == "fake":
        fake = RunnableLambda(
            lambda _: Draft(
                summary=(
                    "Review the suspected duplicate charge for SAP-8841."
                    if pack.style == "concise"
                    else "Please verify the suspected duplicate renewal charge against SAP invoice SAP-8841 and prepare a billing review. Required approvals remain in force."
                ),
                citations=pack.citations[:2],
            )
        )
        draft = fake.invoke(pack.messages)
    elif ctx.settings.model_provider == "openai":
        from langchain.chat_models import init_chat_model

        model = init_chat_model(
            ctx.settings.model_name,
            model_provider="openai",
            max_retries=0,
            timeout=15,
            max_tokens=ctx.settings.output_allowance,
        )
        result = model.with_structured_output(Draft, include_raw=True).invoke(
            pack.messages
        )
        if result.get("parsing_error") is not None or not isinstance(
            result.get("parsed"), Draft
        ):
            raise ValueError("Live model did not return a valid draft")
        draft = result["parsed"]
        usage = result["raw"].usage_metadata or {}
        pack.manifest["provider_usage"] = {
            k: usage[k]
            for k in ["input_tokens", "output_tokens", "total_tokens"]
            if k in usage
        }
    else:
        raise ValueError("Provider must be fake or openai")
    if not set(draft.citations) <= set(pack.citations):
        raise ValueError("Model cited evidence outside selected context")
    ctx.repo.record_episode(state["thread_id"], state["turn"])
    return {
        "draft": draft.model_dump(),
        "manifest": pack.manifest,
        "status": "awaiting_memory_approval" if state.get("candidate") else "drafted",
        "messages": [
            AIMessage(
                content=draft.summary, id=f"{state['thread_id']}:answer:{state['turn']}"
            )
        ],
    }


def review_memory(state: RunState, runtime: Runtime[Context]):
    answer = interrupt(
        {
            "question": "Approve this response-style preference for future cases?",
            "candidate": state["candidate"],
            "digest": state["candidate_digest"],
        }
    )
    repo = runtime.context.repo
    try:
        approval = Approval.model_validate(answer)
    except ValidationError:
        return {"status": "rejected", "error": "INVALID_APPROVAL"}
    if not repo.principal.can_write:
        raise AccessDenied("Current actor cannot approve memory")
    if (
        approval.digest != state["candidate_digest"]
        or fingerprint(state["candidate"]) != approval.digest
    ):
        return {"status": "rejected", "error": "CHANGED_CANDIDATE"}
    if time.time() >= state["approval_expires_at"]:
        return {"status": "rejected", "error": "APPROVAL_EXPIRED"}
    return {
        "status": "approved" if approval.approved else "rejected",
        "approved_by": repo.principal.actor,
    }


def commit_memory(state: RunState, runtime: Runtime[Context]):
    repo = runtime.context.repo
    if state.get("approved_by") != repo.principal.actor or not repo.principal.can_write:
        raise AccessDenied("A current authorized approver is required")
    if (
        fingerprint(state["candidate"]) != state["candidate_digest"]
        or time.time() >= state["approval_expires_at"]
    ):
        return {"status": "rejected", "error": "APPROVAL_INVALID"}
    try:
        receipt = repo.put(
            Candidate.model_validate(state["candidate"]),
            f"thread:{state['thread_id']}:preference",
        )
    except Conflict:
        return {"status": "conflict", "error": "STALE_MEMORY_REVISION"}
    except Forgotten:
        return {"status": "rejected", "error": "DELETION_BARRIER"}
    return {"status": "completed", "memory_receipt": receipt}


def build_graph(saver):
    b = StateGraph(RunState, context_schema=Context)
    for name, node in [
        ("assemble", assemble),
        ("draft", model_draft),
        ("review", review_memory),
        ("commit", commit_memory),
    ]:
        b.add_node(name, node)
    b.add_edge(START, "assemble")
    b.add_edge("assemble", "draft")
    b.add_conditional_edges(
        "draft",
        lambda s: "review" if s.get("candidate") else "end",
        {"review": "review", "end": END},
    )
    b.add_conditional_edges(
        "review",
        lambda s: "commit" if s["status"] == "approved" else "end",
        {"commit": "commit", "end": END},
    )
    b.add_edge("commit", END)
    return b.compile(checkpointer=saver)


@contextmanager
def session(settings, principal, thread_id):
    repo = MemoryRepository(settings, principal)
    repo.authorize_thread(thread_id)
    with psycopg.connect(settings.dsn(), autocommit=True) as guard:
        guard.execute(
            "SELECT pg_advisory_lock_shared(hashtextextended(%s,0))",
            (f"subject-run:{principal.tenant}:{principal.subject}",),
        )
        locked = guard.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,0))",
            (f"thread:{principal.tenant}:{thread_id}",),
        ).fetchone()[0]
        if not locked:
            raise Conflict("Another worker currently owns this thread")
        try:
            with psycopg.connect(
                settings.dsn("graph"),
                autocommit=True,
                prepare_threshold=0,
                row_factory=dict_row,
                options="-c search_path=langgraph,public",
            ) as conn:
                saver = PostgresSaver(conn)
                yield (
                    build_graph(saver),
                    Context(repo, settings),
                    {"configurable": {"thread_id": thread_id}, "recursion_limit": 20},
                )
        finally:
            guard.execute(
                "SELECT pg_advisory_unlock(hashtextextended(%s,0))",
                (f"thread:{principal.tenant}:{thread_id}",),
            )


def start(settings, principal, *, style=None):
    repo = MemoryRepository(settings, principal)
    thread_id = str(uuid.uuid4())
    repo.create_thread(thread_id)
    candidate = (
        Candidate(
            value={"style": style},
            expected_revision=repo.current_revision(),
            source_ref="customer-confirmation:synthetic",
        )
        if style
        else None
    )
    if candidate:
        from .db import scoped

        with scoped(settings, principal) as c:
            if c.execute("SELECT 1 FROM app.memory_tombstones").fetchone():
                raise Forgotten("Memory deletion barrier is active")
    state = {
        "schema_version": 1,
        "thread_id": thread_id,
        "subject_id": principal.subject,
        "case_id": "SF-1042",
        "status": "new",
        "turn": 0,
        "candidate": candidate.model_dump() if candidate else None,
        "candidate_digest": fingerprint(candidate.model_dump()) if candidate else "",
        "approval_expires_at": time.time() + 900,
        "messages": [
            HumanMessage(
                content="Review the synthetic renewal billing case.",
                id=f"{thread_id}:request:1",
            )
        ],
    }
    with session(settings, principal, thread_id) as (graph, ctx, config):
        if candidate:
            from .db import scoped

            with scoped(settings, principal) as c:
                if c.execute("SELECT 1 FROM app.memory_tombstones").fetchone():
                    raise Forgotten("Memory deletion barrier is active")
        result = graph.invoke(state, config=config, context=ctx, durability="sync")
    return thread_id, result


def resume(settings, principal, thread_id, approved=True):
    with session(settings, principal, thread_id) as (graph, ctx, config):
        state = graph.get_state(config)
        if not any(t.interrupts for t in state.tasks):
            raise ValueError("No pending approval")
        return graph.invoke(
            Command(
                resume={
                    "approved": approved,
                    "digest": state.values["candidate_digest"],
                }
            ),
            config=config,
            context=ctx,
            durability="sync",
        )


def followup(settings, principal, thread_id):
    with session(settings, principal, thread_id) as (graph, ctx, config):
        state = graph.get_state(config)
        if state.next:
            raise ValueError("Finish the pending workflow before a new turn")
        return graph.invoke(
            {
                "candidate": None,
                "messages": [
                    HumanMessage(
                        content="Continue the same synthetic case; what needs review?",
                        id=str(uuid.uuid4()),
                    )
                ],
            },
            config=config,
            context=ctx,
            durability="sync",
        )


def forget_subject(settings, principal):
    # Coordinate with active runs before deleting their checkpoints.
    with psycopg.connect(settings.dsn(), autocommit=True) as guard:
        guard.execute("SET statement_timeout='10s'")
        guard.execute(
            "SELECT pg_advisory_lock(hashtextextended(%s,0))",
            (f"subject-run:{principal.tenant}:{principal.subject}",),
        )
        try:
            repo = MemoryRepository(settings, principal)
            threads = repo.forget()
            with psycopg.connect(
                settings.dsn("graph"),
                autocommit=True,
                prepare_threshold=0,
                row_factory=dict_row,
                options="-c search_path=langgraph,public",
            ) as conn:
                saver = PostgresSaver(conn)
                for thread_id in threads:
                    saver.delete_thread(thread_id)
            repo.delete_thread_records()
            return {
                "threads_purged": len(threads),
                "active_memories": len(repo.recall()),
                "deletion_barrier": True,
            }
        finally:
            guard.execute(
                "SELECT pg_advisory_unlock(hashtextextended(%s,0))",
                (f"subject-run:{principal.tenant}:{principal.subject}",),
            )
