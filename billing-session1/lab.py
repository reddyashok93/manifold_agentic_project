import argparse
import asyncio
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from delegation import GrantDenied, delegate, mint
from foundation import BILLING, Result, review_count, run_tool
from mcp_adapter import open_mcp_reader
from resilience import ControlledRead


async def call(caller, token, tool, args, request_id, db, read, trace):
    started = time.monotonic()
    before = read.attempts
    try:
        effective = delegate(caller, token)
    except GrantDenied as exc:
        result = Result("denied", str(exc))
    else:
        result = await run_tool(
            effective, tool, args, request_id=request_id, db=db, read=read,
        )
    trace({
        "request_id": request_id, "agent": caller.agent,
        "tenant": caller.tenant, "user": caller.user,
        "workload": caller.workload, "tool": tool,
        "policy": "deny" if result.outcome == "denied" else "allow",
        "gateway_dispatched": result.dispatched,
        "invoice_attempts": read.attempts - before,
        "duration_ms": round((time.monotonic() - started) * 1000),
        "outcome": result.outcome, "reason": result.reason,
    })
    return result


async def verify_then_review(caller, token, request_id, db, read, trace):
    invoice = {"invoice_id": "SAP-8841"}
    evidence = await call(
        caller, token, "read_invoice", invoice, request_id, db, read, trace,
    )
    if evidence.outcome != "ok":
        return evidence
    review = {**invoice, "summary": "Verify the suspected duplicate."}
    return await call(
        caller, token, "create_billing_review", review, request_id, db, read, trace,
    )


def make_reader(backend, mode):
    #return ControlledRead(backend)
    from resilience import ProtectedRead
    return ProtectedRead(ControlledRead(backend), limit=2 if mode == "limit" else 10)


def print_trace(event):
    print("TRACE", json.dumps(event, sort_keys=True), flush=True)


async def demo(mode):
    slow = mode in {"timeout", "breaker"}
    scopes = {"review:create"} if mode == "denied" else {"invoice:read", "review:create"}
    if mode == "read-only":
        scopes = {"invoice:read"}
    runs = 3 if mode in {"limit", "breaker"} else 1
    with TemporaryDirectory() as folder:
        db = Path(folder) / "reviews.sqlite3"
        audit = Path(folder) / "mcp_calls.jsonl"
        async with open_mcp_reader(1.50 if slow else 0.0, audit) as backend:
            read = make_reader(backend, mode)
            token = mint(BILLING, scopes, ttl=-1 if mode == "expired" else 60)
            for i in range(runs):
                result = await verify_then_review(
                    BILLING, token, f"{mode}-{i + 1}", db, read, print_trace,
                )
                print("OUTCOME", result.outcome, result.reason, flush=True)
            if slow:
                await asyncio.sleep(1.60)
        starts = len(audit.read_text().splitlines()) if audit.exists() else 0
        print("MCP starts:", starts, "| Reviews:", review_count(db))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=[
        "ok", "denied", "read-only", "expired", "timeout", "limit", "breaker",
    ])
    asyncio.run(demo(parser.parse_args().mode))