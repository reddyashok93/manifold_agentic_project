from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

class InvoiceArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    invoice_id: str = Field(pattern=r"^SAP-[0-9]{4}$")

class ReviewArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    invoice_id: str = Field(pattern=r"^SAP-[0-9]{4}$")
    summary: str = Field(min_length=5, max_length=200)

class InvoiceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    invoice_id: str = Field(pattern=r"^SAP-[0-9]{4}$")
    state: Literal["review_required","clear"]


class InvoiceLookup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    evidence: InvoiceEvidence | None