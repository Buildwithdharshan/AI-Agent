"""Granular Role-Based Access Control (RBAC) permission definitions for Nexora AI.

All permissions are checked server-side independently of UI visibility or LLM outputs.
"""

from __future__ import annotations

# Granular permission identifiers
PERM_DOCUMENT_UPLOAD = "document.upload"
PERM_DOCUMENT_VIEW_ALL = "document.view_all"
PERM_DOCUMENT_EDIT = "document.edit"
PERM_DOCUMENT_DELETE = "document.delete"
PERM_DOCUMENT_ASSIGN = "document.assign"
PERM_RAG_SEARCH_ALL = "rag.search_all"
PERM_RAG_SEARCH_ASSIGNED = "rag.search_assigned"
PERM_MEMBER_INVITE = "member.invite"
PERM_MEMBER_REMOVE = "member.remove"
PERM_MEMBER_MANAGE_PERMISSIONS = "member.manage_permissions"
PERM_ORGANIZATION_MANAGE = "organization.manage"
PERM_AUDIT_VIEW = "audit.view"
PERM_TASK_MANAGE = "task.manage"
PERM_CALCULATOR_USE = "calculator.use"

ALL_PERMISSIONS: frozenset[str] = frozenset(
    {
        PERM_DOCUMENT_UPLOAD,
        PERM_DOCUMENT_VIEW_ALL,
        PERM_DOCUMENT_EDIT,
        PERM_DOCUMENT_DELETE,
        PERM_DOCUMENT_ASSIGN,
        PERM_RAG_SEARCH_ALL,
        PERM_RAG_SEARCH_ASSIGNED,
        PERM_MEMBER_INVITE,
        PERM_MEMBER_REMOVE,
        PERM_MEMBER_MANAGE_PERMISSIONS,
        PERM_ORGANIZATION_MANAGE,
        PERM_AUDIT_VIEW,
        PERM_TASK_MANAGE,
        PERM_CALCULATOR_USE,
    }
)

# Role defaults
ROLE_ADMIN = "admin"
ROLE_MEMBER = "member"
VALID_ROLES: frozenset[str] = frozenset({ROLE_ADMIN, ROLE_MEMBER})

DEFAULT_ADMIN_PERMISSIONS: list[str] = sorted(ALL_PERMISSIONS)
# All normal Nexora AI features are automatically enabled for every active member.
DEFAULT_MEMBER_PERMISSIONS: list[str] = [
    PERM_CALCULATOR_USE,
    PERM_RAG_SEARCH_ASSIGNED,
    PERM_TASK_MANAGE,
]

# Document management, org-wide RAG, member administration, and audit logs are strictly admin-only.
# Normal features (AI chat, calculator, weather, tasks, assigned-doc RAG) are always available to members.
ADMIN_ONLY_PERMISSIONS: frozenset[str] = frozenset(
    {
        PERM_DOCUMENT_UPLOAD,
        PERM_DOCUMENT_VIEW_ALL,
        PERM_DOCUMENT_EDIT,
        PERM_DOCUMENT_DELETE,
        PERM_DOCUMENT_ASSIGN,
        PERM_RAG_SEARCH_ALL,
        PERM_MEMBER_INVITE,
        PERM_MEMBER_REMOVE,
        PERM_MEMBER_MANAGE_PERMISSIONS,
        PERM_ORGANIZATION_MANAGE,
        PERM_AUDIT_VIEW,
    }
)


def default_permissions_for_role(role: str) -> list[str]:
    if role == ROLE_ADMIN:
        return list(DEFAULT_ADMIN_PERMISSIONS)
    return list(DEFAULT_MEMBER_PERMISSIONS)


def sanitize_permissions(role: str, requested: list[str] | None) -> list[str]:
    """Validate and filter requested permissions against allowlist & role boundaries."""
    if role == ROLE_ADMIN:
        return list(DEFAULT_ADMIN_PERMISSIONS)
    # Members always receive all standard app features automatically and never document-management/admin rights.
    return list(DEFAULT_MEMBER_PERMISSIONS)


def effective_permissions(role: str, stored_permissions: list[str] | None) -> frozenset[str]:
    if role == ROLE_ADMIN:
        return ALL_PERMISSIONS
    # Defense-in-depth: ignore stale per-member toggles; standard features are always on and admin-only perms are always blocked.
    return frozenset(DEFAULT_MEMBER_PERMISSIONS)
