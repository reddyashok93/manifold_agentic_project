from dataclasses import replace
from pathlib import Path

from foundation import BILLING, run_tool
from delegation import GrantDenied, mint, delegate

result = run_tool(
    BILLING,
    "read_invoice",
    {"invoice_id": "SAP-8841"},
    request_id="baseline",
    db=Path("baseline.sqlite3"),
)

print(result)

# print(delegate(BILLING, mint(BILLING, ["invoice:read"], ttl=-1))) # Error: Invalid grant lifetime

for caller, token in [
    (BILLING, mint(BILLING, {"invoice:read"}, audience="other-gateway")),
    (replace(BILLING, tenant="other"), mint(BILLING, {"invoice:read"})),
]:
    try:
        delegate(caller, token)
    except GrantDenied as exc:
        print(exc)
