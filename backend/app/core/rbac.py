"""Role-Based Access Control (RBAC) policy matrix and privilege-escalation guards."""

from typing import Literal, cast

WorkspaceRole = Literal["owner", "admin", "member", "viewer"]
VALID_WORKSPACE_ROLES: tuple[WorkspaceRole, ...] = ("owner", "admin", "member", "viewer")


class Permissions:
    """Explicit permission identifiers checked on backend API routes."""

    WORKSPACE_READ = "workspace:read"
    WORKSPACE_UPDATE = "workspace:update"
    WORKSPACE_DELETE = "workspace:delete"
    MEMBERS_READ = "members:read"
    MEMBERS_MANAGE = "members:manage"
    CONNECTIONS_READ = "connections:read"
    CONNECTIONS_MANAGE = "connections:manage"
    QUERIES_VALIDATE = "queries:validate"
    QUERIES_READ = "queries:read"
    QUERIES_ANALYZE = "queries:analyze"
    SAVED_QUERIES_READ = "saved_queries:read"
    SAVED_QUERIES_WRITE = "saved_queries:write"
    BENCHMARKS_READ = "benchmarks:read"
    BENCHMARKS_WRITE = "benchmarks:write"


_ROLE_PERMISSIONS: dict[WorkspaceRole, frozenset[str]] = {
    "owner": frozenset(
        {
            Permissions.WORKSPACE_READ,
            Permissions.WORKSPACE_UPDATE,
            Permissions.WORKSPACE_DELETE,
            Permissions.MEMBERS_READ,
            Permissions.MEMBERS_MANAGE,
            Permissions.CONNECTIONS_READ,
            Permissions.CONNECTIONS_MANAGE,
            Permissions.QUERIES_VALIDATE,
            Permissions.QUERIES_READ,
            Permissions.QUERIES_ANALYZE,
            Permissions.SAVED_QUERIES_READ,
            Permissions.SAVED_QUERIES_WRITE,
            Permissions.BENCHMARKS_READ,
            Permissions.BENCHMARKS_WRITE,
        }
    ),
    "admin": frozenset(
        {
            Permissions.WORKSPACE_READ,
            Permissions.WORKSPACE_UPDATE,
            Permissions.MEMBERS_READ,
            Permissions.MEMBERS_MANAGE,
            Permissions.CONNECTIONS_READ,
            Permissions.CONNECTIONS_MANAGE,
            Permissions.QUERIES_VALIDATE,
            Permissions.QUERIES_READ,
            Permissions.QUERIES_ANALYZE,
            Permissions.SAVED_QUERIES_READ,
            Permissions.SAVED_QUERIES_WRITE,
            Permissions.BENCHMARKS_READ,
            Permissions.BENCHMARKS_WRITE,
        }
    ),
    "member": frozenset(
        {
            Permissions.WORKSPACE_READ,
            Permissions.MEMBERS_READ,
            Permissions.CONNECTIONS_READ,
            Permissions.QUERIES_VALIDATE,
            Permissions.QUERIES_READ,
            Permissions.QUERIES_ANALYZE,
            Permissions.SAVED_QUERIES_READ,
            Permissions.SAVED_QUERIES_WRITE,
            Permissions.BENCHMARKS_READ,
            Permissions.BENCHMARKS_WRITE,
        }
    ),
    "viewer": frozenset(
        {
            Permissions.WORKSPACE_READ,
            Permissions.MEMBERS_READ,
            Permissions.CONNECTIONS_READ,
            Permissions.QUERIES_VALIDATE,
            Permissions.QUERIES_READ,
            Permissions.SAVED_QUERIES_READ,
            Permissions.BENCHMARKS_READ,
        }
    ),
}


def normalize_workspace_role(raw_role: str) -> WorkspaceRole:
    """Normalize role case and validate membership against supported RBAC roles."""
    lowered = raw_role.strip().lower()
    if lowered not in _ROLE_PERMISSIONS:
        raise ValueError(f"Unsupported workspace role: {raw_role}")
    return cast(WorkspaceRole, lowered)


def has_permission(role: str, permission: str) -> bool:
    """Return True if `role` is explicitly granted `permission`."""
    try:
        normalized = normalize_workspace_role(role)
    except ValueError:
        return False
    return permission in _ROLE_PERMISSIONS[normalized]


def can_assign_role(actor_role: str, assigned_role: str) -> bool:
    """Enforce role assignment rules preventing privilege escalation."""
    try:
        actor = normalize_workspace_role(actor_role)
        target = normalize_workspace_role(assigned_role)
    except ValueError:
        return False

    if actor == "owner":
        return True
    if actor == "admin":
        # Admins cannot promote anyone (including themselves) to OWNER.
        return target in {"admin", "member", "viewer"}
    return False


def can_modify_member(
    actor_role: str,
    target_current_role: str,
    target_new_role: str | None = None,
) -> bool:
    """Enforce member modification/removal rules against role escalation or owner tampering."""
    try:
        actor = normalize_workspace_role(actor_role)
        current = normalize_workspace_role(target_current_role)
    except ValueError:
        return False

    if actor == "owner":
        if target_new_role is not None:
            return can_assign_role(actor, target_new_role)
        return True
    if actor == "admin":
        if current == "owner":
            return False
        if target_new_role is not None:
            return can_assign_role(actor, target_new_role)
        return True
    return False
