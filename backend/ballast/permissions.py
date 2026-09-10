"""Role based access control: roles map to explicit permission sets (least privilege)."""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    DEVELOPER = "developer"
    OPERATOR = "operator"
    REVIEWER = "reviewer"
    VIEWER = "viewer"


class Perm(StrEnum):
    EXEC_READ = "executions:read"
    EXEC_START = "executions:start"
    EXEC_CANCEL = "executions:cancel"
    DOC_UPLOAD = "documents:upload"
    APPROVAL_READ = "approvals:read"
    APPROVAL_DECIDE = "approvals:decide"
    TEMPLATE_READ = "templates:read"
    TEMPLATE_WRITE = "templates:write"
    INTEGRATION_READ = "integrations:read"
    INTEGRATION_WRITE = "integrations:write"
    SANDBOX_WRITE = "sandbox:write"
    AUDIT_READ = "audit:read"
    MEMBER_READ = "members:read"
    MEMBER_WRITE = "members:write"
    APIKEY_WRITE = "apikeys:write"
    SYSTEM_READ = "system:read"
    AGENT_READ = "agents:read"
    AGENT_WRITE = "agents:write"
    CONVERSATION_START = "conversations:start"
    CONTACT_WRITE = "contacts:write"
    CAMPAIGN_RUN = "campaigns:run"


_READ = {
    Perm.EXEC_READ,
    Perm.APPROVAL_READ,
    Perm.TEMPLATE_READ,
    Perm.INTEGRATION_READ,
    Perm.MEMBER_READ,
    Perm.SYSTEM_READ,
    Perm.AGENT_READ,
}
_RUN_AGENTS = {Perm.CONVERSATION_START, Perm.CONTACT_WRITE, Perm.CAMPAIGN_RUN}

ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.VIEWER: frozenset(_READ),
    Role.REVIEWER: frozenset(_READ | {Perm.APPROVAL_DECIDE, Perm.AUDIT_READ}),
    Role.OPERATOR: frozenset(_READ | _RUN_AGENTS | {Perm.EXEC_START, Perm.EXEC_CANCEL, Perm.DOC_UPLOAD}),
    Role.DEVELOPER: frozenset(
        _READ
        | {
            Perm.EXEC_START,
            Perm.EXEC_CANCEL,
            Perm.DOC_UPLOAD,
            Perm.TEMPLATE_WRITE,
            Perm.INTEGRATION_WRITE,
            Perm.SANDBOX_WRITE,
            Perm.AUDIT_READ,
            Perm.AGENT_WRITE,
            *_RUN_AGENTS,
        }
    ),
    Role.ADMIN: frozenset(Perm),
}

ROLE_DESCRIPTIONS = {
    Role.ADMIN: "Full control of the organisation: members, API keys, integrations, templates and audit.",
    Role.DEVELOPER: "Builds workflow templates and AI agents, configures integrations, runs the chaos sandbox.",
    Role.OPERATOR: "Runs workflows, campaigns and agent calls; manages CRM contacts; uploads documents.",
    Role.REVIEWER: "Compliance reviewer: decides human-in-the-loop approvals; reads audit trail.",
    Role.VIEWER: "Read-only access to executions, templates and integrations.",
}


def permissions_for(role: str) -> frozenset[Perm]:
    try:
        return ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return frozenset()


ROLE_RANK = {Role.VIEWER: 0, Role.REVIEWER: 1, Role.OPERATOR: 1, Role.DEVELOPER: 2, Role.ADMIN: 3}


def can_decide_for_role(actor_role: str, required_role: str) -> bool:
    """A reviewer-gated approval can be decided by reviewers or admins."""
    if actor_role == Role.ADMIN:
        return True
    return actor_role == required_role or Perm.APPROVAL_DECIDE in permissions_for(actor_role) and (
        required_role == Role.REVIEWER
    )
