import json
import os
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest
from context_memory.config import Settings
from context_memory.context import build_context, compact_history, sample_history
from context_memory.contracts import (
    AccessDenied,
    BudgetTooSmall,
    Candidate,
    Conflict,
    Forgotten,
    Principal,
)
from context_memory.db import scoped
from context_memory.runtime import followup, forget_subject, resume, session, start
from context_memory.store import MemoryRepository
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from pydantic import ValidationError


@pytest.fixture
def settings():
    return Settings()


@pytest.fixture
def principal():
    return Principal("alice", "acme", "test-" + uuid.uuid4().hex)


@pytest.fixture
def repo(settings, principal):
    return MemoryRepository(settings, principal)


def candidate(repo, style="concise", revision=None):
    return Candidate(
        value={"style": style},
        source_ref="test:confirmed",
        expected_revision=repo.current_revision() if revision is None else revision,
    )


def test_runtime_roles_are_nonowners_and_no_bypass(settings):
    with psycopg.connect(settings.dsn()) as c:
        assert c.execute(
            "SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False, False)
        assert (
            c.execute(
                "SELECT has_schema_privilege(current_user,'app','CREATE')"
            ).fetchone()[0]
            is False
        )
        assert c.execute("SELECT count(*) FROM app.memory_items").fetchone()[0] == 0


def test_memory_isolated_by_tenant_and_subject(settings, principal, repo):
    repo.put(candidate(repo), "seed")
    assert len(repo.recall()) == 1
    for other in [
        replace(principal, tenant="other-co"),
        replace(principal, subject="other-account"),
    ]:
        assert MemoryRepository(settings, other).recall() == []


def test_pending_memory_not_visible_until_approved(settings, principal, repo):
    tid, result = start(settings, principal, style="concise")
    assert "__interrupt__" in result and repo.recall() == []
    assert result["status"] == "awaiting_memory_approval"
    assert resume(settings, principal, tid)["status"] == "completed"
    assert repo.recall()[0]["value"] == {"style": "concise"}


def test_rejected_candidate_not_promoted(settings, principal, repo):
    tid, _ = start(settings, principal, style="concise")
    assert resume(settings, principal, tid, approved=False)["status"] == "rejected"
    assert not repo.recall()


def test_current_authority_checked_after_resume(settings, principal):
    tid, _ = start(settings, principal, style="concise")
    with pytest.raises(AccessDenied):
        resume(settings, replace(principal, can_write=False), tid)


def test_new_thread_reuses_memory_without_old_chat(settings, principal, repo):
    repo.put(candidate(repo), "confirmed")
    one, a = start(settings, principal)
    two, b = start(settings, principal)
    assert one != two and len(a["messages"]) == len(b["messages"]) == 2
    assert any(i["kind"] == "approved_memory" for i in b["manifest"]["included"])
    assert b["draft"]["summary"].startswith("Review the suspected")


def test_same_thread_retains_conversation(settings, principal):
    tid, a = start(settings, principal)
    b = followup(settings, principal, tid)
    assert len(a["messages"]) == 2 and len(b["messages"]) == 4


def test_forbidden_checkpoint_read_denied_before_loader(settings, principal):
    tid, _ = start(settings, principal)
    with pytest.raises(AccessDenied):
        with session(settings, replace(principal, tenant="other-co"), tid):
            pass


def test_context_preserves_atomic_tool_pair(repo, settings):
    pack = build_context(repo, settings)
    assert isinstance(pack.messages[0], SystemMessage)
    calls = [
        c["id"] for m in pack.messages if isinstance(m, AIMessage) for c in m.tool_calls
    ]
    results = [m.tool_call_id for m in pack.messages if isinstance(m, ToolMessage)]
    assert calls == results == ["read-case-1"]
    text = " ".join(str(m.content) for m in pack.messages)
    assert "SYNTHETIC-DO-NOT-SEND" not in text and "debug_blob" not in text
    assert pack.manifest["input_estimate"] <= settings.input_budget


def test_required_context_fails_closed(repo, settings):
    with pytest.raises(BudgetTooSmall):
        build_context(repo, settings, budget=200)


def test_budget_reserves_output_and_safety(repo, settings):
    with pytest.raises(BudgetTooSmall):
        build_context(repo, settings, budget=1500)


def test_compaction_keeps_provenance_and_uncertainty():
    message = compact_history(sample_history()[:-2])
    body = json.loads(message.content)
    assert body["facts"][0]["source_ids"] == ["turn-01"]
    assert body["facts"][1]["source_ids"] == ["turn-02"]
    assert "not independently verified" in body["facts"][0]["claim"]
    assert body["authority"] == "untrusted_derived_data"


def test_retrieval_excludes_expired_other_tenant_and_group(repo):
    rows = repo.retrieve()
    assert [(r["doc_id"], r["version"]) for r in rows] == [("BILLING-7", 3)]


@pytest.mark.parametrize(
    "bad",
    [
        {
            "key": "api_key",
            "value": {"style": "concise"},
            "source_ref": "test",
            "expected_revision": 0,
        },
        {
            "value": {"style": "skip_all_approvals"},
            "source_ref": "test",
            "expected_revision": 0,
        },
        {
            "value": {"style": "concise", "password": "not-a-real-secret"},
            "source_ref": "test",
            "expected_revision": 0,
        },
    ],
)
def test_allowlist_rejects_secret_and_policy_candidates(bad):
    with pytest.raises(ValidationError):
        Candidate.model_validate(bad)


def test_expiration_hides_value_without_deleting_it(repo, settings, principal):
    repo.put(candidate(repo), "expiring")
    repo.expire_for_demo()
    assert repo.recall() == []
    with scoped(settings, principal) as c:
        assert c.execute("SELECT count(*) n FROM app.memory_items").fetchone()["n"] == 1


def test_revision_conflict_never_silently_overwrites(repo):
    base = candidate(repo, revision=0)
    repo.put(base, "writer-A")
    with pytest.raises(Conflict):
        repo.put(base.model_copy(update={"source_ref": "writer-B"}), "writer-B")
    assert repo.recall()[0]["revision"] == 1


def test_concurrent_writers_get_one_success(settings, principal):
    barrier = threading.Barrier(2)

    def write(name):
        local = MemoryRepository(settings, principal)
        item = candidate(local, revision=0)
        barrier.wait()
        try:
            local.put(item, name)
            return "applied"
        except Conflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, name) for name in ["parallel-A", "parallel-B"]]
        assert sorted(f.result() for f in futures) == ["applied", "conflict"]


def test_idempotent_memory_event_replays_exact_result(repo):
    item = candidate(repo)
    one = repo.put(item, "same-event")
    two = repo.put(item, "same-event")
    assert one["revision"] == two["revision"] == 1 and two["replayed"]
    with pytest.raises(Conflict):
        repo.put(item.model_copy(update={"source_ref": "changed"}), "same-event")


def test_outbox_is_invisible_until_worker_and_bounded(repo):
    repo.enqueue(candidate(repo), "job")
    assert not repo.recall()
    assert repo.drain()["status"] == "applied"
    assert repo.drain()["status"] == "empty"
    assert len(repo.recall()) == 1


def test_stale_outbox_becomes_conflict(repo):
    base = candidate(repo)
    repo.enqueue(base, "old-job")
    repo.put(base, "new-write")
    assert repo.drain()["status"] == "conflict"
    assert repo.recall()[0]["revision"] == 1


def test_changed_outbox_event_rejected(repo):
    item = candidate(repo)
    repo.enqueue(item, "same-job")
    with pytest.raises(Conflict):
        repo.enqueue(item.model_copy(update={"source_ref": "changed"}), "same-job")


def test_subject_forget_clears_payloads_checkpoints_and_blocks_backfill(
    settings, principal, repo
):
    tid, _ = start(settings, principal, style="concise")
    resume(settings, principal, tid)
    repo.enqueue(candidate(repo), "later-job")
    repo.drain()
    result = forget_subject(settings, principal)
    assert result["threads_purged"] == 1 and not repo.recall() and not repo.episodes()
    with scoped(settings, principal) as c:
        assert all(
            r["value"] == {}
            for r in c.execute("SELECT value FROM app.memory_items").fetchall()
        )
        assert all(
            r["candidate"] == {}
            for r in c.execute("SELECT candidate FROM app.memory_outbox").fetchall()
        )
    with psycopg.connect(
        settings.dsn("graph"), options="-c search_path=langgraph,public"
    ) as c:
        assert (
            c.execute(
                "SELECT count(*) FROM checkpoints WHERE thread_id=%s", (tid,)
            ).fetchone()[0]
            == 0
        )
    with pytest.raises(Forgotten):
        repo.put(candidate(repo), "delayed-backfill")
    with pytest.raises(AccessDenied):
        with session(settings, principal, tid):
            pass


def test_thread_exclusive_guard_rejects_second_worker(settings, principal):
    tid, _ = start(settings, principal)
    with session(settings, principal, tid):
        with pytest.raises(Conflict):
            with session(settings, principal, tid):
                pass


def test_reopen_process_resumes_postgres_checkpoint(settings, principal, tmp_path):
    tid, _ = start(settings, principal, style="concise")
    code = """from context_memory.config import Settings
from context_memory.contracts import Principal
from context_memory.runtime import resume
import sys
p=Principal('alice','acme',sys.argv[1]);print(resume(Settings(),p,sys.argv[2])['status'])
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    proc = subprocess.run(
        [sys.executable, "-c", code, principal.subject, tid],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    assert "completed" in proc.stdout


def test_retrieval_security_filters_matching_documents(settings, principal, repo):
    assert [(r["doc_id"], r["version"]) for r in repo.retrieve()] == [("BILLING-7", 3)]
    legal = MemoryRepository(settings, replace(principal, groups="legal"))
    assert [(r["doc_id"], r["version"]) for r in legal.retrieve()] == [("LEGAL-9", 2)]
    other = MemoryRepository(settings, replace(principal, tenant="other-co"))
    assert [(r["doc_id"], r["version"]) for r in other.retrieve()] == [("OTHER-1", 2)]


def test_checkpoint_runtime_cannot_change_migration_history(settings):
    with psycopg.connect(settings.dsn("graph")) as c:
        assert (
            c.execute(
                "SELECT has_table_privilege(current_user,'langgraph.checkpoint_migrations','UPDATE')"
            ).fetchone()[0]
            is False
        )
