import pytest

from ballast.expressions import ExpressionError, evaluate, referenced_paths, resolve

CTX = {
    "input": {"company_name": "Acme", "directors": ["A", "B"], "amount": 120},
    "steps": {"policy": {"output": {"decision": "review", "score": 45}}, "skipped": {"output": None}},
    "config": {"threshold": 100, "labels": ["fraud", "billing"]},
}


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("steps.policy.output.decision == 'review'", True),
        ("steps.policy.output.score >= 30 and steps.policy.output.score < 80", True),
        ("input.amount > config.threshold", True),
        ("[input.company_name] + (input.directors or [])", ["Acme", "A", "B"]),
        ("'fraud' in config.labels", True),
        ("len(input.directors)", 2),
        ("steps.skipped.output.anything", None),  # missing paths resolve to None
        ("steps.missing.output.x == null", True),
        ("default(steps.missing.output, 'fallback')", "fallback"),
        ("'yes' if input.amount > 100 else 'no'", "yes"),
        ("None < 5", False),  # type errors in comparisons are False, not exceptions
    ],
)
def test_evaluate(expr, expected):
    assert evaluate(expr, CTX) == expected


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('id')",
        "input.__class__",
        "(lambda: 1)()",
        "[x for x in input.directors]",
        "'a' * 100000000",
        "open('/etc/passwd')",
        "input.amount ** 99999",
    ],
)
def test_rejects_unsafe(expr):
    with pytest.raises(ExpressionError):
        evaluate(expr, CTX)


def test_resolve_nested():
    value = {"a": "=input.company_name", "b": ["=config.threshold", "literal"], "c": {"d": 1}}
    assert resolve(value, CTX) == {"a": "Acme", "b": [100, "literal"], "c": {"d": 1}}


def test_referenced_paths():
    refs = referenced_paths("=steps.policy.output.decision == 'x' and input.amount > config.threshold")
    assert ("steps", "policy") in refs
    assert ("input", "amount") in refs
    assert ("config", "threshold") in refs
