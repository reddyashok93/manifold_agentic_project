import hashlib
import json
import operator
from dataclasses import dataclass
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class BoundaryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CaseRequest(BoundaryModel):
    case_id: str = Field(pattern=r"^SF-[0-9]{4}$")


class Proposal(BoundaryModel):
    action: Literal["create_review_task", "investigate"]
    case_id: str
    invoice_id: str
    summary: str = Field(min_length=12, max_length=240)
    evidence_refs: list[str] = Field(min_length=1, max_length=4)


class Approval(BoundaryModel):
    approved: bool
    proposal_hash: str = Field(min_length=64, max_length=64)


class Failure(BoundaryModel):
    code: str
    retryable: bool
    safe_message: str


class State(TypedDict, total=False):
    schema_version: int
    request_id: str
    tenant_id: str
    case_id: str
    scenario: str
    status: Literal["new", "ready", "planning", "review", "approved", "rejected",
                    "completed", "failed", "needs_reconciliation"]
    evidence: dict
    proposal: dict
    proposal_hash: str
    approved_hash: str
    approved_by: str
    approval_expires_at: float
    model_calls: int
    reserved_tokens: int
    reported_tokens: int
    input_estimate: int
    failure: dict | None
    receipt: dict
    audit: Annotated[list[str], operator.add]


@dataclass(frozen=True)
class Principal:
    subject: str
    tenant_id: str
    permissions: frozenset[str]


# Actors available to the CLI. This process does not authenticate users.
DIRECTORY = {
    "analyst": Principal("analyst", "acme-in", frozenset({"case:read"})),
    "manager": Principal("manager", "acme-in", frozenset({"case:read", "task:approve", "task:write"})),
    "viewer": Principal("viewer", "acme-in", frozenset()),
    "outsider": Principal("outsider", "other-co", frozenset({"case:read", "task:approve", "task:write"})),
}


def digest(proposal: dict) -> str:
    canonical = json.dumps(proposal, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def failed(code: str, message: str, *, retryable: bool = False) -> dict:
    failure = Failure(code=code, retryable=retryable, safe_message=message)
    return {"status": "failed", "failure": failure.model_dump(), "audit": [code]}
