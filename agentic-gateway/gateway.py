import asyncio
import inspect
from dataclasses import dataclass
from pathlib import Path
from pydantic import ValidationError
import adapters
from contracts import InvoiceArgs, ReviewArgs, InvoiceLookup
import sqlite3
from contextlib import closing


@dataclass
class Caller:
    tenant: str
    user: str
    agent: str
    workload: str
    scopes: list[str]

READER = Caller(tenant="acme", user="maya", agent="reporting", workload="reporting-service", scopes=["invoice:read"])

BILLING = Caller(tenant="acme", user="maya", agent="billing", workload="billing-service", scopes=["invoice:read", "review:create"])

TOOLS = {
    "read_direct": (InvoiceArgs, "invoice:read", "read"),
    "read_invoice": (InvoiceArgs, "invoice:read", "read"),
    "create_billing_review": (ReviewArgs, "review:create", "write"),
}

@dataclass
class Result:
    outcome: str
    reason: str
    dispatched: bool = False
    data: dict | None = None

async def _run_tool(caller, tool, raw_args, request_id, db, read):
    spec = TOOLS.get(tool)
    if spec is None:
        return {"error": f"Unknown tool: {tool}"}
    
    schema, required_scope, operation = spec
   
    try:
        args = schema.model_validate(raw_args)
    except ValidationError as e:
        return {"error": str(e)}
    
    if required_scope not in caller.scopes:
        return {"error": f"Caller {caller.user} does not have scope {required_scope}"}
    
    try:
        if operation == "read":
            found = read(caller, args, request_id)
            if inspect.isawaitable(found):
                found = await found
            if found.evidence is None:
                return {"error": f"Invoice {args.invoice_id} not found"}
            return {"result": found}

        receipt = adapters.write_review(db, caller, args, request_id)
        return Result("ok", "review_recorded", True, receipt)
    except adapters.AdapterStop as e:
        return Result("error", "idempotency_conflict", False, str(e))
    except Exception as e:
        return Result("error", "unexpected_error", False, str(e))

def run_tool(caller, tool, raw_args, request_id, db=Path("reviews.sqlite3"),
            read=adapters.read_direct):
    coro = _run_tool(caller, tool, raw_args, request_id, db, read)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    return coro

def demo():
    invoice = {"invoice_id": "SAP-8841"}
    review = {**invoice, "summary": "Verify the suspected duplicate"}

    for label, caller, tool, args in [
        ("read", READER, "read_direct", invoice),
        ("invalid", READER, "read_direct", {"invoice_id": "bad"}),
        ("denied write", READER, "create_billing_review", review),
        ("unknown", BILLING, "issue_refund", invoice),
    ]:
        result = run_tool(caller, tool, args, request_id=label)
        print(label, "|", caller.user, caller.agent, caller.workload, "|", result)

def write_demo():
    from tempfile import TemporaryDirectory 

    with TemporaryDirectory() as tempdir:
        db = Path(tempdir) / "reviews.sqlite3"
        args = {"invoice_id": "SAP-8841", "summary": "Verify the suspected duplicate."}
        denied = run_tool(
            READER, "create_billing_review", args, request_id="review-42", db=db
        )
        print("Denied:", denied, "| Review count:", adapters.review_count(db))

        for label in ("First", "Retry"):
            result = run_tool(
                BILLING, "create_billing_review", args, request_id="review-42", db=db
            )
            print(label, result)

        changed = {**args, "summary": "This changes the original operation."}
        print("Changed payload:", run_tool(
            BILLING, "create_billing_review", changed, request_id="review-42", db=db
        ))
        print("Review count:", adapters.review_count(db))

if __name__ == "__main__":
    #demo()
    write_demo()
