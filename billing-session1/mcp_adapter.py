import sys
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

from foundation import AdapterStop, InvoiceLookup


@asynccontextmanager
async def open_mcp_reader(delay, audit):
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(__file__).with_name("invoice_mcp.py")), str(delay), str(audit)],
    )
    async with stdio_client(params) as (incoming, outgoing):
        async with ClientSession(incoming, outgoing) as session:
            await session.initialize()
            await session.list_tools()

            async def read(caller, args, request_id):
                result = await session.call_tool("read_invoice", {
                    "tenant": caller.tenant,
                    "invoice_id": args.invoice_id,
                    "workload": caller.workload,
                    "request_id": request_id,
                })
                if result.isError:
                    raise AdapterStop("invoice_tool_error")
                try:
                    return InvoiceLookup.model_validate(result.structuredContent)
                except ValidationError as exc:
                    raise AdapterStop("invoice_contract_error") from exc

            yield read