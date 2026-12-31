import asyncio
import json
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from adapters import lookup_invoice
from contracts import InvoiceLookup

mcp = FastMCP("billing-invoices")
DELAY = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
AUDIT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("mcp_calls.jsonl")


@mcp.tool()
async def read_invoice(
    tenant: str, invoice_id: str, workload: str, request_id: str
) -> InvoiceLookup:
    """Read synthetic SAP invoice evidence."""
    with AUDIT.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({
            "event": "mcp_invoice_started",
            "request_id": request_id,
            "workload": workload,
        }) + "\n")
    if DELAY:
        await asyncio.sleep(DELAY)
    return lookup_invoice(tenant, invoice_id)


if __name__ == "__main__":
    mcp.run(transport="stdio")