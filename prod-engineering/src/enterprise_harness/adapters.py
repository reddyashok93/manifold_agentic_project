"""Synthetic Salesforce/SAP reads and an atomic local ServiceNow task simulator.

No vendor SDK, vendor endpoint, or payment operation runs in this module.
"""
import json
import sqlite3
from pathlib import Path

from langchain_core.tools import tool

from .contracts import CaseRequest, Principal


class UnknownWriteOutcome(Exception):
    """The remote side may have committed. Reconcile before attempting another write."""


def make_case_tool(principal: Principal):
    @tool(args_schema=CaseRequest)
    def read_salesforce_case(case_id: str) -> dict:
        """Read a synthetic billing dispute and its SAP invoice evidence."""
        # Identity comes from application context, never from model-generated args.
        if principal.tenant_id != "acme-in" or "case:read" not in principal.permissions:
            raise PermissionError("Case access denied")
        if case_id != "SF-1042":
            raise LookupError("Case not found")
        return {
            "salesforce": {"case_id": case_id, "tenant_id": "acme-in", "account_id": "ACME-17",
                           "version": 7, "description": "Customer reports two charges for the same renewal."},
            "sap": {"invoice_id": "SAP-8841", "account_id": "ACME-17", "currency": "INR",
                    "amount_minor": 14800000, "duplicate_suspected": True, "version": 3},
        }
    return read_salesforce_case


class TaskLedger:
    """Simulates a remote service with transactional idempotency-key uniqueness.

    The task and deduplication record are the SAME row and commit atomically.
    A client-side ledger alone cannot impose this guarantee on a remote API.
    """

    def __init__(self, path: Path):
        self.path = path
        with self.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS tasks (
                action_key TEXT PRIMARY KEY, payload TEXT NOT NULL, receipt TEXT NOT NULL
            )""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def lookup(self, key: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT receipt FROM tasks WHERE action_key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def create(self, key: str, payload: dict, *, lose_response: bool = False) -> dict:
        canonical = json.dumps(payload, sort_keys=True)
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT payload, receipt FROM tasks WHERE action_key=?", (key,)).fetchone()
            if existing:
                if existing[0] != canonical:
                    raise ValueError("Idempotency key reused with a changed payload")
                return json.loads(existing[1])
            count = conn.execute("SELECT count(*) FROM tasks").fetchone()[0]
            receipt = {"task_id": f"SN-TASK-{count + 1:04d}", "system": "ServiceNow simulator"}
            conn.execute("INSERT INTO tasks VALUES (?, ?, ?)", (key, canonical, json.dumps(receipt)))
        if lose_response:
            raise UnknownWriteOutcome("Committed task, lost response")
        return receipt

    def all(self, tenant_id: str | None = None) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT action_key, receipt FROM tasks ORDER BY action_key").fetchall()
        return [{"action_key": key, **json.loads(receipt)} for key, receipt in rows
                if tenant_id is None or key.startswith(tenant_id + ":")]
