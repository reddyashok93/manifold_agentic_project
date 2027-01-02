import asyncio
import json
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from foundation import InvoiceLookup, lookup_invoice


DELAY = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
AUDIT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("mcp_calls.jsonl")
server = FastMCP("invoice-evidence")


@server.tool()
async def read_invoice(
    tenant: str, invoice_id: str, workload: str, request_id: str,
) -> InvoiceLookup:
    with AUDIT.open("a") as log:
        log.write(json.dumps({"request_id": request_id, "workload": workload}) + "\n")
    await asyncio.sleep(DELAY)
    return lookup_invoice(tenant, invoice_id)


if __name__ == "__main__":
    server.run(transport="stdio")