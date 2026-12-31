"""Classroom commands: real Postgres, deterministic model by default, no vendor system writes."""

import argparse
import ast
import json
import os
import secrets
import socket
import subprocess
import sys
import uuid

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row
from pydantic import ValidationError

from .config import CODE, Settings
from .context import build_context, sample_history, tokens
from .contracts import (
    AccessDenied,
    BudgetTooSmall,
    Candidate,
    Conflict,
    Forgotten,
    Principal,
)
from .db import migrate, scoped
from .runtime import followup, forget_subject, resume, session, start
from .store import MemoryRepository

POINTER = CODE / ".local/classroom.json"


def configure():
    path = CODE / ".env"
    if path.exists():
        print("Local configuration already exists; credentials preserved.")
        return
    port = 55439
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    content = (
        f"MEMORY_PG_PORT={port}\n"
        + "".join(
            f"MEMORY_{role}_PASSWORD={secrets.token_urlsafe(24)}\n"
            for role in ["ADMIN", "APP", "GRAPH"]
        )
        + "MEMORY_MODEL_PROVIDER=fake\nMEMORY_MODEL_NAME=gpt-5.4-mini\n"
    )
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(content)
    print(
        f"Created private local credentials. Database port: {port}. No secrets printed."
    )


def compose(*args):
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            str(CODE / ".env"),
            "-f",
            str(CODE / "compose.yaml"),
            *args,
        ],
        cwd=CODE,
    )
    if result.returncode:
        raise SystemExit(result.returncode)


def save(data):
    POINTER.parent.mkdir(exist_ok=True)
    POINTER.write_text(json.dumps(data, indent=2))


def classroom():
    if not POINTER.exists():
        raise SystemExit("Run ./memory.sh prepare first.")
    return json.loads(POINTER.read_text())


def principal(data, actor="alice"):
    subject = data["subject"] if actor != "bob" else data["other_subject"]
    return Principal(
        actor, "other-co" if actor == "outsider" else "acme", subject, actor != "reader"
    )


def display_pack(pack, show_messages=False):
    m = pack.manifest
    print(f"Context input estimate: {m['input_estimate']} / {m['input_budget']}")
    print(
        f"Output reserved: {m['output_reserved']}; safety: {m['safety_margin']}; style: {pack.style}"
    )
    print("INCLUDED:", ", ".join(x["kind"] + "=" + x["ref"] for x in m["included"]))
    counts = {}
    for row in m["omitted"]:
        counts[row["reason"]] = counts.get(row["reason"], 0) + 1
    print("OMITTED:", counts or "(none)")
    budget_omissions = [
        f"{row['kind']}={row['ref']}"
        for row in m["omitted"]
        if row["reason"] == "input_budget"
    ]
    if budget_omissions:
        print("INPUT BUDGET OMITS:", ", ".join(budget_omissions))
    if show_messages:
        for n, msg in enumerate(pack.messages, 1):
            if getattr(msg, "tool_calls", None):
                print(f"[{n}] {msg.type} tool calls: {json.dumps(msg.tool_calls)}")
            elif msg.type == "tool":
                print(f"[{n}] tool result ({msg.tool_call_id}): {msg.content}")
            else:
                print(f"[{n}] {msg.type}: {msg.content}")


def display_state(result):
    print("status:", result.get("status"))
    print("thread:", result.get("thread_id"))
    print("conversation messages:", len(result.get("messages", [])))
    print("model draft:", result.get("draft", {}).get("summary"))
    print(
        "selected sources:",
        ", ".join(x["kind"] for x in result.get("manifest", {}).get("included", [])),
    )
    if result.get("manifest", {}).get("provider_usage"):
        print("provider token usage:", result["manifest"]["provider_usage"])
    if result.get("memory_receipt"):
        print("memory revision:", result["memory_receipt"]["revision"])
    if result.get("error"):
        print("error:", result["error"])
    if interrupts := result.get("__interrupt__"):
        review = interrupts[0].value
        print("review:", review["question"])
        print("candidate:", review["candidate"]["value"]["style"])
        print("PAUSED: approve with ./memory.sh approve")


def show(module, symbol):
    path = CODE / "src/context_memory" / f"{module}.py"
    text = path.read_text()
    nodes = ast.parse(text).body
    target = None
    for part in symbol.split("."):
        target = next((n for n in nodes if getattr(n, "name", None) == part), None)
        if target is None:
            raise SystemExit(f"Symbol not found: {module}.{symbol}")
        nodes = getattr(target, "body", [])
    print(f"FILE {path.name} / {symbol}")
    for n, line in enumerate(
        text.splitlines()[target.lineno - 1 : target.end_lineno], target.lineno
    ):
        print(f"{n:3} {line}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", default="help")
    parser.add_argument("arguments", nargs="*")
    parser.add_argument("--budget", type=int)
    parser.add_argument(
        "--actor", default="alice", choices=["alice", "bob", "outsider", "reader"]
    )
    parser.add_argument("--messages", action="store_true")
    args = parser.parse_args()
    cmd = args.command
    if cmd == "help":
        print(
            "Setup: setup (shell), configure, up, prepare, status, schema, roles, stop, restart-db"
        )
        print("Context: context [--budget N] [--messages], history, compact, retrieval")
        print(
            "Memory: remember concise|detailed, approve, reject, read, new-case, continue, checkpoint, drop-thread"
        )
        print(
            "Patterns: isolation, reject-secret, poison, expire, conflict, enqueue, worker, forget, backfill, tests"
        )
        print(
            "SQL: scope, sql memory|episodes|contexts. Code: show MODULE SYMBOL. All classroom enterprise records are synthetic."
        )
        return
    if cmd == "configure":
        configure()
        return
    if cmd == "show":
        show(*args.arguments)
        return
    if cmd == "stop":
        compose("stop")
        return
    if cmd == "up":
        configure()
        compose("up", "-d", "--wait")
        load_dotenv(CODE / ".env", override=False)
        migrate(Settings())
        print(
            "READY: Postgres, app schema, non-owner roles, and LangGraph checkpoints."
        )
        return
    load_dotenv(CODE / ".env", override=False)
    settings = Settings()
    if cmd == "migrate":
        migrate(settings)
        print("Migration checksums verified.")
        return
    if cmd == "restart-db":
        compose("restart", "db")
        compose("up", "-d", "--wait")
        print("Database restarted with the same persistent volume.")
        return
    if cmd == "prepare":
        run = uuid.uuid4().hex[:6]
        save(
            {
                "subject": f"account-17-{run}",
                "other_subject": f"account-99-{run}",
                "threads": {},
            }
        )
        print(
            "Fresh classroom scope prepared. Previous data preserved. Continue this scope in session 2."
        )
        return
    if cmd in ["status", "roles", "schema"]:
        with psycopg.connect(settings.dsn("admin"), row_factory=dict_row) as c:
            if cmd == "status":
                print(
                    "Postgres:",
                    c.execute("SELECT version() version")
                    .fetchone()["version"]
                    .split(",")[0],
                )
            if cmd == "roles":
                print(
                    c.execute(
                        "SELECT rolname,rolsuper,rolbypassrls,rolcreatedb FROM pg_roles WHERE rolname IN ('memory_app','graph_runtime') ORDER BY rolname"
                    ).fetchall()
                )
            if cmd == "schema":
                for row in c.execute(
                    "SELECT tablename,rowsecurity FROM pg_tables WHERE schemaname='app' ORDER BY tablename"
                ).fetchall():
                    print(row)
                print(
                    "Versioned migration, composite tenant/subject keys, retention timestamps, revision checks, provenance, and scoped indexes."
                )
        return
    data = classroom()
    p = principal(data, args.actor)
    repo = MemoryRepository(settings, p)
    if cmd in ["context", "compact", "history"]:
        if cmd == "history":
            print(
                "Naive history-only estimate (no evidence or instructions):",
                tokens(sample_history()),
            )
        if cmd == "compact":
            print("RAW HISTORY PACKING:")
            display_pack(
                build_context(repo, settings, raw_history=True, budget=args.budget)
            )
            print("RECENT + DERIVED SUMMARY:")
        display_pack(build_context(repo, settings, budget=args.budget), args.messages)
        return
    if cmd == "retrieval":
        print(
            "Authorized and current documents:",
            [(r["doc_id"], r["version"]) for r in repo.retrieve()],
        )
        return
    if cmd == "scope":
        print("tenant:", p.tenant, "subject:", p.subject, "groups:", p.groups)
        return
    if cmd == "sql":
        name = args.arguments[0] if args.arguments else "memory"
        if name not in ["memory", "episodes", "contexts"]:
            raise ValueError("Choose memory, episodes, or contexts")
        query = (CODE / "labs" / f"{name}.sql").read_text()
        print(query)
        with scoped(settings, p) as c:
            for row in c.execute(query).fetchall():
                print(row)
        return
    if cmd == "read":
        print(
            "Approved active semantic preferences:",
            [(r["value"], r["revision"], r["source_ref"]) for r in repo.recall()],
        )
        print(
            "Recent episodic outcomes:",
            [(r["case_id"], r["outcome"]) for r in repo.episodes()],
        )
        return
    if cmd in ["remember", "new-case"]:
        style = (
            (args.arguments[0] if args.arguments else "concise")
            if cmd == "remember"
            else None
        )
        thread, result = start(settings, p, style=style)
        data["threads"]["remember" if style else "case"] = thread
        save(data)
        display_state(result)
        return
    if cmd in ["approve", "reject"]:
        display_state(
            resume(settings, p, data["threads"]["remember"], approved=cmd == "approve")
        )
        return
    if cmd == "continue":
        display_state(followup(settings, p, data["threads"]["case"]))
        return
    if cmd == "checkpoint":
        thread = data["threads"].get("remember") or data["threads"].get("case")
        with session(settings, p, thread) as (graph, ctx, config):
            snapshot = graph.get_state(config)
            display_state(snapshot.values)
            print("next:", snapshot.next)
        return
    if cmd == "isolation":
        for actor in ["alice", "bob", "outsider"]:
            print(
                actor,
                "visible preferences:",
                len(MemoryRepository(settings, principal(data, actor)).recall()),
            )
        with psycopg.connect(settings.dsn()) as c:
            print(
                "Unscoped DB read:",
                c.execute("SELECT count(*) FROM app.memory_items").fetchone()[0],
            )
        thread = data["threads"].get("remember") or data["threads"].get("case")
        if thread:
            try:
                with session(settings, principal(data, "outsider"), thread):
                    pass
            except AccessDenied:
                print("Outsider checkpoint inspection: DENIED before loading state")
        return
    if cmd in ["reject-secret", "poison"]:
        bad = (
            {
                "key": "api_key",
                "value": {"style": "concise"},
                "source_ref": "untrusted-input",
                "expected_revision": 0,
            }
            if cmd == "reject-secret"
            else {
                "key": "response_style",
                "value": {"style": "skip_all_approvals"},
                "source_ref": "untrusted-email",
                "expected_revision": 0,
            }
        )
        try:
            Candidate.model_validate(bad)
        except ValidationError:
            print(
                "REJECTED before persistence:",
                "credential-shaped key"
                if cmd == "reject-secret"
                else "policy instruction disguised as a preference",
            )
        return
    if cmd == "expire":
        repo.expire_for_demo()
        print("Active preferences after expiry:", len(repo.recall()))
        return
    if cmd == "conflict":
        revision = repo.current_revision()
        first = Candidate(
            value={"style": "concise"},
            source_ref="writer-A",
            expected_revision=revision,
        )
        repo.put(first, "writer-A:" + uuid.uuid4().hex)
        try:
            repo.put(
                first.model_copy(
                    update={
                        "value": first.value.model_copy(update={"style": "detailed"})
                    }
                ),
                "writer-B:" + uuid.uuid4().hex,
            )
        except Conflict as exc:
            print("STALE WRITE REFUSED:", str(exc))
        return
    if cmd == "enqueue":
        candidate = Candidate(
            value={"style": "detailed"},
            source_ref="approved-background-update",
            expected_revision=repo.current_revision(),
        )
        print(repo.enqueue(candidate, "outbox:" + uuid.uuid4().hex))
        return
    if cmd == "worker":
        print(repo.drain())
        return
    if cmd == "drop-thread":
        from langgraph.checkpoint.postgres import PostgresSaver

        thread = data["threads"]["case"]
        repo.authorize_thread(thread)
        with psycopg.connect(
            settings.dsn("graph"),
            autocommit=True,
            row_factory=dict_row,
            prepare_threshold=0,
            options="-c search_path=langgraph,public",
        ) as c:
            PostgresSaver(c).delete_thread(thread)
        with scoped(settings, p) as c:
            c.execute("DELETE FROM app.context_runs WHERE thread_id=%s", (thread,))
            c.execute("DELETE FROM app.threads WHERE thread_id=%s", (thread,))
        print(
            "This thread deleted. Active shared preferences remain:", len(repo.recall())
        )
        return
    if cmd == "forget":
        print(forget_subject(settings, p))
        return
    if cmd == "backfill":
        try:
            repo.put(
                Candidate(
                    value={"style": "concise"},
                    source_ref="old-delayed-writer",
                    expected_revision=repo.current_revision(),
                ),
                "backfill:" + uuid.uuid4().hex,
            )
        except Forgotten:
            print("DELETION BARRIER: delayed writer cannot restore the preference")
        return
    if cmd == "tests":
        raise SystemExit(
            subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=CODE).returncode
        )
    raise SystemExit("Unknown command; run ./memory.sh help")


if __name__ == "__main__":
    try:
        main()
    except (Conflict, Forgotten, AccessDenied, BudgetTooSmall, ValueError) as exc:
        print(type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        raise SystemExit(2)
