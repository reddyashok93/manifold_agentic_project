"""Command line for the billing-dispute workflow.

Each command is a separate process. Checkpoints and tasks stay on disk.
"""
import argparse
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .adapters import TaskLedger
from .config import Settings
from .contracts import DIRECTORY
from .graph import Context, build_graph
from .models import make_planner

SCENARIOS = ["happy", "malformed", "loop", "timeout", "wrong_invoice", "unknown_write", "crash_after_commit"]


@contextmanager
def application(settings, principal):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    ledger = TaskLedger(settings.data_dir / "tasks.sqlite")
    ctx = Context(settings, principal, make_planner(settings), ledger,
                  active_deadline=time.time() + settings.active_run_seconds)
    # Keep the checkpoint connection open for this command, then close it.
    conn = sqlite3.connect(settings.data_dir / "checkpoints.sqlite", check_same_thread=False)
    try:
        yield build_graph(SqliteSaver(conn)), ctx
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Billing-dispute workflow")
    parser.add_argument("command", choices=["config", "start", "status", "resume", "recover", "reconcile", "ledger", "graph"])
    parser.add_argument("--thread", default="billing-review")
    parser.add_argument("--actor", choices=list(DIRECTORY), default="analyst")
    parser.add_argument("--scenario", choices=SCENARIOS, default="happy")
    parser.add_argument("--decision", choices=["approve", "reject"], default="approve")
    args = parser.parse_args()
    load_dotenv('.env', override=False)
    settings = Settings()
    if args.command == "config":
        print(settings.model_dump_json(indent=2))  # No API keys in Settings.
        return
    principal = DIRECTORY[args.actor]
    with application(settings, principal) as (graph, ctx):
        config = {"configurable": {"thread_id": args.thread}, "recursion_limit": 32}
        if args.command == "graph":
            print(graph.get_graph().draw_mermaid())
            return
        if args.command == "ledger":
            if "task:write" not in principal.permissions:
                raise SystemExit("Ledger inspection requires the manager identity")
            print(json.dumps(ctx.ledger.all(tenant_id=principal.tenant_id), indent=2))
            return
        snapshot = graph.get_state(config)
        state = snapshot.values
        if state and (state["tenant_id"] != principal.tenant_id or "case:read" not in principal.permissions):
            raise SystemExit("ACCESS_DENIED: identity cannot access this thread")
        if args.command == "status":
            print(json.dumps({"state": state, "next": snapshot.next}, indent=2))
            return
        if args.command == "start":
            if state:
                raise SystemExit("Thread already exists. Use status/resume/recover or choose a NEW --thread.")
            payload = {"schema_version": 1, "request_id": str(uuid.uuid4()), "tenant_id": "acme-in",
                       "case_id": "SF-1042", "scenario": args.scenario, "status": "new",
                       "model_calls": 0, "reserved_tokens": 0, "reported_tokens": 0, "audit": []}
        else:
            if not state:
                raise SystemExit("Thread does not exist")
            if args.command == "resume":
                if "task:approve" not in principal.permissions:
                    raise SystemExit("APPROVAL_FORBIDDEN: manager identity required")
                if not any(task.interrupts for task in snapshot.tasks):
                    raise SystemExit("No pending approval interrupt")
                payload = Command(resume={"approved": args.decision == "approve",
                                          "proposal_hash": state["proposal_hash"]})
            elif args.command == "recover":
                if not snapshot.next:
                    raise SystemExit("No failed/pending node to recover. Inspect terminal state.")
                if any(task.interrupts for task in snapshot.tasks):
                    raise SystemExit("This is a human approval pause. Use resume, not recover.")
                payload = None  # Retry pending failed execution, not human approval.
            else:
                if state["status"] != "needs_reconciliation":
                    raise SystemExit("Thread is not awaiting reconciliation")
                if "task:write" not in principal.permissions:
                    raise SystemExit("RECONCILE_FORBIDDEN: manager identity required")
                payload = {"status": "needs_reconciliation"}
        result = graph.invoke(payload, config=config, context=ctx, durability="sync")
        print(json.dumps(result, indent=2, default=str))
        if "__interrupt__" in result:
            print(f'\nPAUSED. In another terminal/process: python -m enterprise_harness.cli resume --thread {args.thread} --actor manager')


if __name__ == "__main__":
    main()
