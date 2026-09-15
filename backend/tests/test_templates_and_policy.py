import copy

import pytest

from ballast import policy
from ballast.templates.builtin import BUILTIN_TEMPLATES, ONBOARDING
from ballast.templates.definition import TemplateValidationError, validate_definition


@pytest.mark.parametrize("tpl", BUILTIN_TEMPLATES, ids=lambda t: t["key"])
def test_builtin_templates_are_valid(tpl):
    definition = validate_definition(tpl["definition"])
    assert definition.steps


def test_forward_reference_is_rejected():
    bad = copy.deepcopy(ONBOARDING)
    bad["steps"][0]["input"] = {"x": "=steps.risk_policy.output.decision"}
    with pytest.raises(TemplateValidationError) as exc:
        validate_definition(bad)
    assert any("does not run before" in e["message"] for e in exc.value.errors)


def test_unknown_action_and_duplicate_ids():
    bad = copy.deepcopy(ONBOARDING)
    bad["steps"][0]["action"] = "shell.exec"
    bad["steps"][1]["id"] = bad["steps"][0]["id"]
    with pytest.raises(TemplateValidationError) as exc:
        validate_definition(bad)
    messages = " ".join(e["message"] for e in exc.value.errors)
    assert "Unknown action" in messages
    assert "Duplicate step id" in messages


def test_unsafe_expression_in_template_rejected():
    bad = copy.deepcopy(ONBOARDING)
    bad["steps"][0]["input"] = {"x": "=__import__('os')"}
    with pytest.raises(TemplateValidationError):
        validate_definition(bad)


CONFIG = ONBOARDING["config"]
APP = {"company_name": "Northwind Analytics Ltd", "registration_number": "GB-48213977", "country": "GB",
       "industry": "software", "annual_revenue": 2400000}
GOOD_EXTRACTION = {
    "fields": {"company_name": "Northwind Analytics Ltd", "registration_number": "GB-48213977", "annual_revenue": 2400000},
    "confidence": 0.95,
    "_meta": {"grounding": {"company_name": True}, "injection_suspected": False, "degraded": False},
}
GOOD_REGISTRY = {"found": True, "name_match": True, "registered_name": "Northwind Analytics Ltd", "status": "active"}


def test_clean_application_is_auto_approved():
    r = policy.evaluate_onboarding_risk(APP, GOOD_EXTRACTION, GOOD_REGISTRY, {"hits": []}, {"risk_level": "low",
                                        "recommendation": "approve", "confidence": 0.9}, CONFIG)
    assert r["decision"] == "approve"
    assert r["risk_score"] < CONFIG["auto_approve_below"]


def test_sanctions_hit_is_hard_reject():
    r = policy.evaluate_onboarding_risk(APP, GOOD_EXTRACTION, GOOD_REGISTRY,
                                        {"hits": [{"name": "Viktor Kessler"}]}, None, CONFIG)
    assert r["decision"] == "reject"
    assert r["reasons"][0]["code"] == "SANCTIONS_HIT"


def test_ai_cannot_downgrade_risk():
    """Even an enthusiastic AI 'approve' cannot rescue an application the rules flag."""
    bad_registry = {"found": False}
    r = policy.evaluate_onboarding_risk(APP, GOOD_EXTRACTION, bad_registry, {"hits": []},
                                        {"risk_level": "low", "recommendation": "approve", "confidence": 0.99}, CONFIG)
    assert r["decision"] == "review"


def test_prompt_injection_forces_human_review():
    extraction = copy.deepcopy(GOOD_EXTRACTION)
    extraction["_meta"]["injection_suspected"] = True
    extraction["_meta"]["injection_flags"] = ["override_instructions"]
    r = policy.evaluate_onboarding_risk(APP, extraction, GOOD_REGISTRY, {"hits": []}, None, CONFIG)
    assert r["decision"] == "review"


def test_validation_rules():
    assert policy.validate_business({**APP, "contact_email": "a@b.com", "document_ids": ["x"]})["valid"]
    bad = policy.validate_business({**APP, "registration_number": "123", "contact_email": "x@mailinator.com"})
    assert not bad["valid"] and len(bad["errors"]) == 2


def test_invoice_match():
    po = {"found": True, "purchase_order": {"vendor_name": "Acme Office Supplies Ltd", "amount": 4250, "currency": "GBP"}}
    ok = policy.match_invoice({"vendor_name": "Acme Office Supplies Ltd", "amount": 4250, "currency": "GBP"}, None, po,
                              {"amount_tolerance_pct": 2, "approval_threshold": 10000})
    assert ok["status"] == "matched" and not ok["requires_approval"]
    over = policy.match_invoice({"vendor_name": "Acme Office Supplies Ltd", "amount": 5000, "currency": "GBP"}, None, po,
                                {"amount_tolerance_pct": 2, "approval_threshold": 10000})
    assert over["status"] == "mismatch" and over["requires_approval"]
