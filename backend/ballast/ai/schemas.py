"""Strict output contracts for every AI task. LLM output that does not validate is never used."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class BusinessRegistrationFields(BaseModel):
    company_name: str | None = None
    registration_number: str | None = None
    incorporation_date: str | None = None
    registered_address: str | None = None
    directors: list[str] = Field(default_factory=list)
    business_activity: str | None = None
    annual_revenue: float | None = None
    currency: str | None = None

    @field_validator("directors", mode="before")
    @classmethod
    def _split(cls, v):
        if isinstance(v, str):
            return [p.strip() for p in v.replace(";", ",").split(",") if p.strip()]
        return v or []

    @field_validator("annual_revenue", mode="before")
    @classmethod
    def _num(cls, v):
        return _parse_number(v)


class InvoiceLineItem(BaseModel):
    description: str
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None


class InvoiceFields(BaseModel):
    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    po_number: str | None = None
    currency: str | None = None
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None
    line_items: list[InvoiceLineItem] = Field(default_factory=list)

    @field_validator("subtotal", "tax", "total", mode="before")
    @classmethod
    def _num(cls, v):
        return _parse_number(v)


class RiskAssessment(BaseModel):
    risk_level: Literal["low", "medium", "high"]
    recommendation: Literal["approve", "review", "reject"]
    confidence: float = Field(ge=0, le=1)
    summary: str = Field(max_length=1200)
    concerns: list[str] = Field(default_factory=list, max_length=10)


class Classification(BaseModel):
    label: str
    priority: Literal["low", "medium", "high", "urgent"]
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(max_length=800)


class DraftMessage(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=4000)


EXTRACTION_SCHEMAS: dict[str, type[BaseModel]] = {
    "business_registration": BusinessRegistrationFields,
    "invoice": InvoiceFields,
}


def _parse_number(v):
    if v is None or v == "":
        return None
    if isinstance(v, int | float):
        return float(v)
    if isinstance(v, str):
        cleaned = "".join(ch for ch in v if ch.isdigit() or ch in ".-")
        multiplier = 1.0
        low = v.lower()
        if low.strip().endswith(("m", "million")):
            multiplier = 1_000_000.0
        elif low.strip().endswith(("k", "thousand")):
            multiplier = 1_000.0
        try:
            return float(cleaned) * multiplier if cleaned not in ("", ".", "-") else None
        except ValueError:
            return None
    return None
