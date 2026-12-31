import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import open_mcp_reader
from gateway import READER, run_tool


def count_calls(path):
    return len(path.read_text().splitlines()) if path.exists() else 0


async def main():
    args = {"invoice_id": "SAP-8841"}
    with TemporaryDirectory() as tmp:
        audit = Path(tmp) / "mcp_calls.jsonl"

        async def via_mcp(caller, args, request_id):
            async with open_mcp_reader(audit_path=audit) as read:
                return await read(caller, args, request_id)

        allowed = await run_tool(
            READER, "read_invoice", args, request_id="mcp-allowed", read=via_mcp
        )
        print("Allowed:", allowed)
        print("Server calls after allow:", count_calls(audit))

        no_access = replace(READER, scopes=frozenset())
        denied = await run_tool(
            no_access, "read_invoice", args, request_id="mcp-denied", read=via_mcp
        )
        print("Denied:", denied)
        print("Server calls after denial:", count_calls(audit))
        print("MCP server audit:", audit.read_text().strip())


if __name__ == "__main__":
    asyncio.run(main())