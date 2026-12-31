import hashlib
import json
from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    style: Literal["concise", "detailed"]


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: Literal["response_style"] = "response_style"
    value: Preference
    source_ref: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9:_-]+$")
    expected_revision: int = Field(ge=0)
    ttl_days: int = Field(default=30, ge=1, le=90)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    approved: bool
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Draft(BaseModel):
    summary: str = Field(min_length=8, max_length=350)
    citations: list[str] = Field(min_length=1)


class State(TypedDict, total=False):
    schema_version: int
    thread_id: str
    subject_id: str
    case_id: str
    status: str
    candidate: dict | None
    candidate_digest: str
    approval_expires_at: float
    approved_by: str
    manifest: dict
    draft: dict
    memory_receipt: dict
    error: str | None


@dataclass(frozen=True)
class Principal:
    actor: str
    tenant: str
    subject: str
    can_write: bool = True
    groups: str = "billing"


DIRECTORY = {
    "alice": Principal("alice", "acme", "account-17"),
    "bob": Principal("bob", "acme", "account-99"),
    "outsider": Principal("outsider", "other-co", "account-17"),
    "reader": Principal("reader", "acme", "account-17", False),
}


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class Conflict(Exception):
    pass


class Forgotten(Exception):
    pass


class AccessDenied(Exception):
    pass


class BudgetTooSmall(Exception):
    pass
