import asyncio
import inspect
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, ValidationError

class InvoiceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    invoice_id: str = Field(pattern=r"^SAP-[0-9]{4}$")

class ReviewArgs(InvoiceArgs):
    summary: str = Field(min_length=5, max_length=200)

class InvoiceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    invoice_id: str = Field(pattern=r"^SAP-[0-9]{4}$")
    state: Literal["review_required","clear"]


class InvoiceLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    evidence: InvoiceEvidence | None

class AdapterStop(Exception):
    pass


@dataclass
class Caller:
    tenant: str
    user: str
    agent: str
    workload: str
    scopes: frozenset[str]

BILLING = Caller(
    "acme", "maya", "billing", "billing-service", frozenset({"invoice:read", "review:create"})
)

@dataclass
class Result:
    outcome: str
    reason: str
    dispatched: bool = False
    data: dict | None = None

def lookup_invoice(tenant, invoice_id):
    records = {
        ("acme", "SAP-8841") : "review_required",
        ("acme", "SAP-8842") : "clear",
    }

    state = records.get((tenant, invoice_id))
    if state is None:
        return InvoiceLookup(evidence=None)
    return InvoiceLookup(evidence=InvoiceEvidence(invoice_id=invoice_id, state=state))

def read_direct(caller, args, request_id):
    return lookup_invoice(caller.tenant, args.invoice_id)

def init_reviews(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS reviews (
            tenant TEXT NOT NULL,
            request_id TEXT NOT NULL,
            review_id TEXT NOT NULL,
            payload TEXT NOT NULL UNIQUE,
            PRIMARY KEY (tenant, request_id)         )
    """)

def write_review(db, caller, args, request_id):
    payload = json.dumps(args.model_dump(), sort_keys=True, separators=(",", ":"))
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reviews (
                tenant TEXT NOT NULL,
                request_id TEXT NOT NULL,
                review_id TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (tenant, request_id)
            )
        """)
        inserted = conn.execute(
            "INSERT INTO reviews VALUES (?, ?, ?, ?) "
            "ON CONFLICT (tenant, request_id) DO NOTHING",
            (caller.tenant, request_id, str(uuid4()), payload),
        ).rowcount
        review_id, stored = conn.execute(
            "SELECT review_id, payload FROM reviews WHERE tenant=? AND request_id=?",
            (caller.tenant, request_id),
        ).fetchone()
        if stored != payload:
            raise AdapterStop("request_id_payload_mismatch")
    return {"review_id": review_id, "replayed": inserted == 0}


def review_count(db):
    if not Path(db).exists():
        return 0
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]


TOOLS = {
    "read_direct": (InvoiceArgs, "invoice:read", "read"),
    "read_invoice": (InvoiceArgs, "invoice:read", "read"),
    "create_billing_review": (ReviewArgs, "review:create", "write"),
}


async def _run_tool(caller, tool, raw_args, *, request_id, db, read):
    spec = TOOLS.get(tool)
    if spec is None:
        return Result("denied", "unknown_tool")
    schema, scope, operation = spec
    try:
        args = schema.model_validate(raw_args)
    except ValidationError:
        return Result("denied", "invalid_arguments")
    if scope not in caller.scopes:
        return Result("denied", "scope_required")
    try:
        if operation == "read":
            found = read(caller, args, request_id)
            if inspect.isawaitable(found):
                found = await found
            if found.evidence is None:
                return Result("failed", "invoice_not_found", True)
            return Result("ok", "invoice_read", True, found.evidence.model_dump())
        return Result("ok", "review_recorded", True,
                      write_review(db, caller, args, request_id))
    except AdapterStop as exc:
        return Result("failed", str(exc), True)


def run_tool(caller, tool, raw_args, *, request_id, db, read=read_direct):
    coro = _run_tool(caller, tool, raw_args, request_id=request_id, db=db, read=read)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    return coro
