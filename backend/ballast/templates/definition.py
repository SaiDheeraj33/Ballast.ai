"""Workflow template definition schema + static validation.

A template is versioned, immutable JSON. Executions pin the exact version they started with, so
editing a template never changes the behaviour of in-flight workflows (a classic durable-execution
pitfall).
"""

from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, Field, ValidationError, field_validator

from ballast.expressions import ExpressionError, compile_expression, is_expression, referenced_paths
from ballast.templates.catalog import ACTIONS

STEP_ID_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"


class RetrySpec(BaseModel):
    max_attempts: int = Field(default=6, ge=1, le=50)
    initial_interval_s: float = Field(default=1.0, gt=0, le=600)
    backoff: float = Field(default=2.0, ge=1.0, le=10)
    max_interval_s: float = Field(default=30.0, gt=0, le=3600)
    non_retryable_errors: list[str] = Field(default_factory=list)


class ApprovalSpec(BaseModel):
    title: str
    summary: str = ""
    required_role: Literal["reviewer", "admin"] = "reviewer"
    timeout_s: int | str = 86400
    on_timeout: Literal["approve", "reject"] = "reject"
    context: dict[str, Any] = Field(default_factory=dict)


class StepSpec(BaseModel):
    id: str = Field(pattern=STEP_ID_PATTERN)
    name: str = Field(min_length=1, max_length=120)
    type: Literal["activity", "approval", "gate"]
    description: str = ""
    action: str | None = None
    input: dict[str, Any] = Field(default_factory=dict)
    when: str | None = None
    compensate: str | None = None
    compensate_input: dict[str, Any] = Field(default_factory=dict)
    retry: RetrySpec | None = None
    timeout_s: int | None = Field(default=None, ge=1, le=86400)
    approval: ApprovalSpec | None = None
    condition: str | None = None
    on_fail: Literal["reject", "fail"] = "reject"
    reason: str = "Gate condition not met"


class TemplateDefinition(BaseModel):
    schema_version: Literal[1] = 1
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"})
    config: dict[str, Any] = Field(default_factory=dict)
    business_key: str | None = None
    steps: list[StepSpec] = Field(min_length=1, max_length=60)
    output: dict[str, Any] = Field(default_factory=dict)

    @field_validator("input_schema")
    @classmethod
    def _valid_json_schema(cls, v: dict[str, Any]) -> dict[str, Any]:
        try:
            Draft202012Validator.check_schema(v)
        except SchemaError as exc:
            raise ValueError(f"input_schema is not a valid JSON Schema: {exc.message}") from exc
        if v.get("type") != "object":
            raise ValueError("input_schema must describe an object")
        return v


class TemplateValidationError(Exception):
    def __init__(self, errors: list[dict[str, Any]]):
        super().__init__("Template definition is invalid")
        self.errors = errors


def _collect_expressions(value: Any, path: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if is_expression(value):
        found.append((path, value))
    elif isinstance(value, dict):
        for k, v in value.items():
            found.extend(_collect_expressions(v, f"{path}.{k}"))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            found.extend(_collect_expressions(v, f"{path}[{i}]"))
    return found


def validate_definition(raw: dict[str, Any]) -> TemplateDefinition:
    """Parse and semantically validate a template. Raises TemplateValidationError with all problems."""
    try:
        definition = TemplateDefinition.model_validate(raw)
    except ValidationError as exc:
        raise TemplateValidationError(
            [{"path": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
        ) from exc

    errors: list[dict[str, Any]] = []
    seen: set[str] = set()

    def check_expr(path: str, expr: str, available: set[str], allow_self: str | None = None) -> None:
        try:
            refs = referenced_paths(expr)
            compile_expression(expr)
        except ExpressionError as exc:
            errors.append({"path": path, "message": str(exc)})
            return
        for ref in refs:
            # ast.walk also yields the bare `steps` Name inside `steps.x`, so only full chains are checked
            if ref[0] == "steps" and len(ref) >= 2:
                if ref[1] not in available and ref[1] != allow_self:
                    errors.append(
                        {"path": path, "message": f"References step '{ref[1]}' which does not run before this point"}
                    )

    for i, step in enumerate(definition.steps):
        base = f"steps[{i}]({step.id})"
        if step.id in seen:
            errors.append({"path": base, "message": f"Duplicate step id '{step.id}'"})
        if step.type == "activity":
            if not step.action:
                errors.append({"path": base, "message": "Activity steps require an 'action'"})
            elif step.action not in ACTIONS:
                errors.append({"path": base, "message": f"Unknown action '{step.action}'"})
        elif step.type == "approval" and step.approval is None:
            errors.append({"path": base, "message": "Approval steps require an 'approval' block"})
        elif step.type == "gate" and not step.condition:
            errors.append({"path": base, "message": "Gate steps require a 'condition'"})
        if step.compensate:
            if step.type != "activity":
                errors.append({"path": base, "message": "Only activity steps can declare a compensation"})
            elif step.compensate not in ACTIONS:
                errors.append({"path": base, "message": f"Unknown compensation action '{step.compensate}'"})

        if step.when:
            check_expr(f"{base}.when", step.when if step.when.startswith("=") else "=" + step.when, seen)
        if step.condition:
            cond = step.condition if step.condition.startswith("=") else "=" + step.condition
            check_expr(f"{base}.condition", cond, seen)
        for p, e in _collect_expressions(step.input, f"{base}.input"):
            check_expr(p, e, seen)
        # compensation runs after the step completed, so it may reference its own output
        for p, e in _collect_expressions(step.compensate_input, f"{base}.compensate_input"):
            check_expr(p, e, seen, allow_self=step.id)
        if step.approval:
            for p, e in _collect_expressions(step.approval.model_dump(), f"{base}.approval"):
                check_expr(p, e, seen)
        seen.add(step.id)

    for p, e in _collect_expressions(definition.output, "output"):
        check_expr(p, e, seen)
    if definition.business_key:
        check_expr("business_key", definition.business_key, set())

    if errors:
        raise TemplateValidationError(errors)
    return definition
