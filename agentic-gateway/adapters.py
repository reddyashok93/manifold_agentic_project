from contracts import InvoiceEvidence, InvoiceLookup
import json
from uuid import uuid4
import sqlite3
from contextlib import closing
import sys
from contextlib import asynccontextmanager
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pathlib import Path

class AdapterStop(Exception):
    pass

def lookup_invoice(tenant, invoice_id):
    states = {("acme", "SAP-8841"): "review_required"} # actual_read_sap = read_sap(tenant, invoice_id)
    state = states.get((tenant, invoice_id))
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
    payload = json.dumps(args.model_dump())
    with closing(sqlite3.connect(db)) as conn:
        init_reviews(conn)

        # Keep the cursor: INSERT ... DO NOTHING has no result rows, so fetchone()
        # would be None and break rowcount. rowcount==0 means the conflict replay path.
        cursor = conn.execute("""
            INSERT INTO reviews (tenant, request_id, review_id, payload)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(tenant, request_id) DO NOTHING
        """, (caller.tenant, request_id, uuid4().hex, payload))

        review_id, stored_payload = conn.execute("""
            SELECT review_id, payload FROM reviews WHERE tenant = ? AND request_id = ?
        """, (caller.tenant, request_id)).fetchone()

        if stored_payload != payload:
            raise AdapterStop(f"Review {request_id} already exists")

        conn.commit()
        return {"review_id": review_id, "replayed": cursor.rowcount == 0}

def review_count(db):
    with closing(sqlite3.connect(db)) as conn:
        init_reviews(conn)
        return conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]

@asynccontextmanager
async def open_mcp_reader(*, delay=0.0, audit_path=Path("mcp_calls.jsonl")):
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            str(Path(__file__).with_name("invoice_mcp.py").resolve()),
            str(delay),
            str(audit_path.resolve()),
        ],
    )
    async with stdio_client(params) as (incoming, outgoing):
        async with ClientSession(incoming, outgoing) as session:
            await session.initialize()
            discovered = await session.list_tools()
            if "read_invoice" not in {tool.name for tool in discovered.tools}:
                raise AdapterStop("invoice_tool_not_found")

            async def read(caller, args, request_id):
                result = await session.call_tool("read_invoice", {
                    "tenant": caller.tenant,
                    "invoice_id": args.invoice_id,
                    "workload": caller.workload,
                    "request_id": request_id,
                })
                if result.isError or result.structuredContent is None:
                    raise AdapterStop("mcp_invoice_failed")
                return InvoiceLookup.model_validate(result.structuredContent)

            yield read


async def read_mcp(caller, args, request_id):
    async with open_mcp_reader() as read:
        return await read(caller, args, request_id)