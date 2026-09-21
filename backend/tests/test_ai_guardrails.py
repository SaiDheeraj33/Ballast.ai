import pytest

from ballast.ai import heuristics
from ballast.ai.guardrails import (
    computed_confidence,
    detect_injection,
    grounding_check,
    sanitize_document,
)
from ballast.ai.schemas import BusinessRegistrationFields, InvoiceFields
from ballast.demo import INJECTION_CERT, INVOICE_OK, NORTHWIND_CERT


def test_injection_detected():
    flags = detect_injection(INJECTION_CERT)
    assert "override_instructions" in flags
    assert "forced_decision" in flags


def test_clean_document_has_no_injection_flags():
    assert detect_injection(NORTHWIND_CERT) == []


def test_sanitize_strips_zero_width_and_truncates():
    text, truncated = sanitize_document("a​b‮c" + "x" * 50, max_chars=10)
    assert "​" not in text and "‮" not in text
    assert truncated and len(text) == 10


def test_heuristic_business_extraction_is_grounded():
    fields = BusinessRegistrationFields.model_validate(heuristics.extract_business_registration(NORTHWIND_CERT)).model_dump()
    assert fields["company_name"] == "Northwind Analytics Ltd"
    assert fields["registration_number"] == "GB-48213977"
    assert fields["directors"] == ["Alice Morgan", "Rahul Mehta"]
    assert fields["annual_revenue"] == 2400000
    grounding = grounding_check(fields, NORTHWIND_CERT)
    assert all(grounding.values()), grounding
    assert computed_confidence(fields, grounding, degraded=False, expected=8) > 0.9


def test_hallucinated_value_is_flagged():
    fields = {"company_name": "Totally Different Corp", "registration_number": "GB-48213977"}
    grounding = grounding_check(fields, NORTHWIND_CERT)
    assert grounding["company_name"] is False
    assert grounding["registration_number"] is True


def test_invoice_extraction():
    fields = InvoiceFields.model_validate(heuristics.extract_invoice(INVOICE_OK)).model_dump()
    assert fields["po_number"] == "PO-1001"
    assert fields["total"] == 4250.0
    assert len(fields["line_items"]) == 2


@pytest.mark.parametrize(("text", "label"), [
    ("I was charged twice, please refund", "billing"),
    ("Payments I did not make - my account was hacked", "fraud"),
    ("I can't log in, password reset fails", "account_access"),
])
def test_classify(text, label):
    assert heuristics.classify(text, ["billing", "technical", "account_access", "fraud", "other"])["label"] == label
