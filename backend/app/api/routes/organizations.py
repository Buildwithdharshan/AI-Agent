"""Organization management, RBAC member management, document assignment & audit log routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_session, get_db
from app.core.exceptions import AppError, NotFoundError, ValidationAppError
from app.core.permissions import (
    PERM_AUDIT_VIEW,
    PERM_DOCUMENT_ASSIGN,
    PERM_MEMBER_INVITE,
    PERM_MEMBER_MANAGE_PERMISSIONS,
    PERM_MEMBER_REMOVE,
    PERM_ORGANIZATION_MANAGE,
    ROLE_ADMIN,
    effective_permissions,
    sanitize_permissions,
)
from app.models.conversation import Conversation
from app.models.document import Document
from app.models.task import Task
from app.models.tenant import (
    AuditLog,
    AuthSession,
    MemberDocumentAssignment,
    Organization,
    OrganizationMember,
    User,
)
from app.schemas.auth import (
    AcceptInvitationRequest,
    AssignDocumentRequest,
    AuditLogOut,
    CreateMemberRequest,
    InviteMemberRequest,
    ManagedOrganizationOut,
    MemberAssignmentOut,
    OrganizationCreateRequest,
    OrganizationDependenciesOut,
    OrganizationMemberOut,
    OrganizationSummary,
    OrganizationUpdateRequest,
    SetMemberAssignmentsRequest,
    TransferOwnershipRequest,
    UpdateMemberRequest,
)
from app.services.auth_service import (
    ForbiddenError,
    TenantContext,
    audit_log_service,
    authentication_service,
    document_assignment_service,
    tenant_isolation_service,
)

router = APIRouter(prefix="/organizations", tags=["Organizations & RBAC"])


def _require_org_ctx(
    org_id: str,
    auth: tuple[User, AuthSession],
    db: Session,
    *,
    permission: str | None = None,
) -> TenantContext:
    user, session = auth
    ctx = tenant_isolation_service.resolve_tenant_context(
        db, user=user, session=session, requested_org_id=org_id
    )
    if permission and not ctx.has_permission(permission):
        raise ForbiddenError(
            f"Permission '{permission}' is required for this organization action.",
            code="permission_denied",
        )
    return ctx


@router.get("", response_model=list[OrganizationSummary])
def list_my_organizations(
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[OrganizationSummary]:
    user, _session = auth
    orgs = authentication_service.list_user_organizations(db, user.id)
    return [OrganizationSummary(**o) for o in orgs]


@router.post("", response_model=OrganizationSummary, status_code=status.HTTP_201_CREATED)
def create_organization(
    payload: OrganizationCreateRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    user, session = auth
    orgs_before = authentication_service.list_user_organizations(db, user.id)
    # Users who already belong to an organization may create another one ONLY if they are an Admin
    # in at least one active organization (users with zero organizations can create their first org).
    if orgs_before and not any(o.get("role") == ROLE_ADMIN for o in orgs_before):
        raise ForbiddenError(
            "Only organization administrators can create another organization.",
            code="admin_required_create_org",
        )
    org = tenant_isolation_service.create_organization(
        db,
        owner_user=user,
        name=payload.name,
        description=payload.description,
        parent_organization_id=payload.parent_organization_id,
        session=session,
    )
    orgs = authentication_service.list_user_organizations(db, user.id)
    match = next(o for o in orgs if o["id"] == org.id)
    return OrganizationSummary(**match)


@router.post("/invitations/accept")
def accept_invitation(
    payload: AcceptInvitationRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user, session = auth
    res = tenant_isolation_service.accept_invitation(db, user=user, token=payload.token)
    session.active_organization_id = res["organization_id"]
    db.add(session)
    db.commit()
    return res


@router.get("/{org_id}")
def get_organization(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ctx = _require_org_ctx(org_id, auth, db)
    org = db.get(Organization, ctx.organization_id)
    if org is None:
        raise NotFoundError("Organization not found.", code="organization_not_found")
    return {
        "id": org.id,
        "name": org.name,
        "display_name": org.display_name,
        "slug": org.slug,
        "description": org.description,
        "website": org.website,
        "contact_number": org.contact_number,
        "address": org.address,
        "logo_url": org.logo_url,
        "role": ctx.role,
        "permissions": sorted(ctx.permissions),
        "settings_json": (org.settings_json or {}) if ctx.is_admin else {},
        "is_active": org.is_active,
        "lifecycle_status": org.lifecycle_status or ("active" if org.is_active else "archived"),
        "owner_user_id": org.owner_user_id,
        "archived_at": org.archived_at.isoformat() if org.archived_at else None,
        "purge_after_at": org.purge_after_at.isoformat() if org.purge_after_at else None,
        "can_archive": tenant_isolation_service.can_archive_or_delete_organization(db, ctx.user_id, org.id)
        and org.lifecycle_status == "active",
        "can_restore": tenant_isolation_service.can_archive_or_delete_organization(db, ctx.user_id, org.id)
        and org.lifecycle_status != "active",
        "can_delete": tenant_isolation_service.can_archive_or_delete_organization(db, ctx.user_id, org.id)
        and org.lifecycle_status != "active",
        "can_transfer_ownership": tenant_isolation_service.can_transfer_ownership(db, ctx.user_id, org.id),
        "created_at": org.created_at.isoformat() if org.created_at else None,
    }


@router.patch("/{org_id}")
def update_organization(
    org_id: str,
    payload: OrganizationUpdateRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_ORGANIZATION_MANAGE)
    org = db.get(Organization, ctx.organization_id)
    if org is None:
        raise NotFoundError("Organization not found.", code="organization_not_found")
    if payload.name is not None:
        new_name = payload.name.strip()
        if len(new_name) < 2:
            raise ValidationAppError("Organization name must be at least 2 characters.", code="invalid_org_name")
        dup = db.scalar(
            select(Organization.id).where(
                func.lower(Organization.name) == new_name.lower(),
                Organization.id != org.id,
                Organization.is_active.is_(True),
            )
        )
        if dup is not None:
            raise AppError(
                "Another active organization already uses this name.",
                status_code=409,
                code="organization_name_exists",
            )
        org.name = new_name
    if payload.display_name is not None:
        org.display_name = payload.display_name.strip() or None
    if payload.description is not None:
        org.description = payload.description.strip() or None
    if payload.website is not None:
        org.website = payload.website.strip() or None
    if payload.contact_number is not None:
        org.contact_number = payload.contact_number.strip() or None
    if payload.address is not None:
        org.address = payload.address.strip() or None
    if payload.logo_url is not None:
        org.logo_url = payload.logo_url.strip() or None
    if payload.settings_json is not None:
        org.settings_json = payload.settings_json
    db.add(org)
    db.commit()
    db.refresh(org)
    audit_log_service.record(
        db,
        action="organization.updated",
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        resource_type="organization",
        resource_id=org.id,
        details={"name": org.name, "display_name": org.display_name},
    )
    return {
        "id": org.id,
        "name": org.name,
        "display_name": org.display_name,
        "slug": org.slug,
        "description": org.description,
        "website": org.website,
        "contact_number": org.contact_number,
        "address": org.address,
        "logo_url": org.logo_url,
        "settings_json": org.settings_json or {},
        "is_active": org.is_active,
        "created_at": org.created_at.isoformat() if org.created_at else None,
    }


@router.post("/{org_id}/switch")
def switch_organization(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user, session = auth
    ctx = tenant_isolation_service.switch_organization(
        db, user=user, session=session, target_org_id=org_id
    )
    return {
        "active_organization_id": ctx.organization_id,
        "organization_name": ctx.organization_name,
        "role": ctx.role,
        "permissions": sorted(ctx.permissions),
    }


@router.get("/{org_id}/overview")
def organization_overview(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Role-aware organization dashboard stats backed strictly by real database counts."""
    ctx = _require_org_ctx(org_id, auth, db)
    if ctx.is_admin:
        doc_count = int(
            db.scalar(
                select(func.count(Document.id)).where(
                    Document.organization_id == ctx.organization_id
                )
            )
            or 0
        )
        member_count = int(
            db.scalar(
                select(func.count(OrganizationMember.id)).where(
                    OrganizationMember.organization_id == ctx.organization_id,
                    OrganizationMember.status == "active",
                )
            )
            or 0
        )
        assignment_count = int(
            db.scalar(
                select(func.count(MemberDocumentAssignment.id)).where(
                    MemberDocumentAssignment.organization_id == ctx.organization_id,
                    MemberDocumentAssignment.is_active.is_(True),
                )
            )
            or 0
        )
    # Record no private chat content; count only the caller's own conversations in this organization.
        conv_count = int(
            db.scalar(
                select(func.count(Conversation.id)).where(
                    Conversation.organization_id == ctx.organization_id,
                    Conversation.user_id == ctx.user_id,
                )
            )
            or 0
        )
        task_count = int(
            db.scalar(
                select(func.count(Task.id)).where(
                    Task.organization_id == ctx.organization_id
                )
            )
            or 0
        )
        return {
            "organization_id": ctx.organization_id,
            "organization_name": ctx.organization_name,
            "role": ctx.role,
            "documents_count": doc_count,
            "members_count": member_count,
            "assignments_count": assignment_count,
            "conversations_count": conv_count,
            "tasks_count": task_count,
        }

    # Member view: NEVER reveal org-wide counts or other documents!
    assigned_docs = document_assignment_service.get_assigned_documents(db, ctx.organization_id, ctx.user_id)
    first_assigned = assigned_docs[0] if assigned_docs else None
    my_convs = int(
        db.scalar(
            select(func.count(Conversation.id)).where(
                Conversation.organization_id == ctx.organization_id,
                Conversation.user_id == ctx.user_id,
            )
        )
        or 0
    )
    my_tasks = int(
        db.scalar(
            select(func.count(Task.id)).where(
                Task.organization_id == ctx.organization_id,
                Task.user_id == ctx.user_id,
            )
        )
        or 0
    )
    return {
        "organization_id": ctx.organization_id,
        "organization_name": ctx.organization_name,
        "role": ctx.role,
        "assigned_document": (
            {
                "id": first_assigned.id,
                "filename": first_assigned.document_name or first_assigned.filename,
                "file_type": first_assigned.file_type,
                "latest_version_number": first_assigned.latest_version_number or 1,
            }
            if first_assigned
            else None
        ),
        "assigned_documents": [
            {
                "id": d.id,
                "filename": d.document_name or d.filename,
                "file_type": d.file_type,
                "latest_version_number": d.latest_version_number or 1,
            }
            for d in assigned_docs
        ],
        "my_conversations_count": my_convs,
        "my_tasks_count": my_tasks,
    }


@router.get("/{org_id}/members", response_model=list[OrganizationMemberOut])
def list_members(
    org_id: str,
    include_removed: bool = Query(default=False),
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[OrganizationMemberOut]:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_MEMBER_MANAGE_PERMISSIONS)
    allowed_statuses = ["active", "suspended", "disabled", "invited"]
    if include_removed:
        allowed_statuses.append("removed")
    rows = db.execute(
        select(OrganizationMember, User)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == ctx.organization_id,
            OrganizationMember.status.in_(allowed_statuses),
        )
        .order_by(OrganizationMember.created_at.asc())
    ).all()

    assignments_by_user: dict[str, list[dict[str, Any]]] = {}
    for a in document_assignment_service.list_org_assignments(db, ctx.organization_id):
        assignments_by_user.setdefault(a["user_id"], []).append(a)

    out: list[OrganizationMemberOut] = []
    for mem, user in rows:
        user_assigns = assignments_by_user.get(user.id, [])
        first_assign = user_assigns[0] if user_assigns else None
        out.append(
            OrganizationMemberOut(
                user_id=user.id,
                email=user.email,
                full_name=user.full_name,
                first_name=user.first_name,
                last_name=user.last_name,
                display_name=user.display_name,
                phone_number=user.phone_number,
                avatar_url=user.avatar_url,
                role=mem.role,  # type: ignore[arg-type]
                permissions=sorted(effective_permissions(mem.role, mem.permissions_json)),
                status=mem.status,
                must_change_password=bool(user.must_change_password),
                assigned_document_id=first_assign["document_id"] if first_assign else None,
                assigned_document_name=first_assign["document_name"] if first_assign else None,
                assigned_document_ids=[a["document_id"] for a in user_assigns],
                assigned_documents=[
                    {
                        "id": a["document_id"],
                        "document_name": a["document_name"],
                        "file_type": a["file_type"],
                        "latest_version_number": a["latest_version_number"],
                    }
                    for a in user_assigns
                ],
                joined_at=mem.created_at,
                removed_at=mem.removed_at,
            )
        )
    return out


@router.post("/{org_id}/members/create", status_code=status.HTTP_201_CREATED)
def create_member_directly(
    org_id: str,
    payload: CreateMemberRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Admin directly creates a member account (or safely adds an existing global user)."""
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_MEMBER_INVITE)
    return tenant_isolation_service.create_member_account(
        db,
        ctx=ctx,
        full_name=payload.full_name,
        email=payload.email,
        role=payload.role,
        permissions=payload.permissions,
        temporary_password=payload.temporary_password,
        phone_number=payload.phone_number,
        display_name=payload.display_name,
    )


@router.post("/{org_id}/members/{member_user_id}/reset-access")
def reset_member_access(
    org_id: str,
    member_user_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Issue a one-time temporary password safely for single-organization members only."""
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_MEMBER_MANAGE_PERMISSIONS)
    return tenant_isolation_service.reset_member_access(
        db, ctx=ctx, target_user_id=member_user_id
    )


@router.post("/{org_id}/members", status_code=status.HTTP_201_CREATED)
def invite_member(
    org_id: str,
    payload: InviteMemberRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_MEMBER_INVITE)
    return tenant_isolation_service.invite_member(
        db,
        ctx=ctx,
        email=payload.email,
        role=payload.role,
        permissions=payload.permissions,
    )


@router.patch("/{org_id}/members/{member_user_id}")
def update_member(
    org_id: str,
    member_user_id: str,
    payload: UpdateMemberRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_MEMBER_MANAGE_PERMISSIONS)
    mem = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization_id,
            OrganizationMember.user_id == member_user_id,
            OrganizationMember.status.in_(["active", "suspended", "disabled", "invited"]),
        )
    )
    if mem is None:
        raise NotFoundError("Member not found in this organization.", code="member_not_found")

    new_role = payload.role if payload.role is not None else mem.role
    org = db.get(Organization, ctx.organization_id)
    if (
        org is not None
        and org.owner_user_id == member_user_id
        and (new_role != ROLE_ADMIN or payload.status in ("disabled", "suspended"))
    ):
        raise ValidationAppError(
            "Transfer organization ownership to another administrator before demoting or disabling the owner.",
            code="owner_transfer_required",
        )
    if mem.role == ROLE_ADMIN and (new_role != ROLE_ADMIN or payload.status in ("disabled", "suspended")):
        admin_count = int(
            db.scalar(
                select(func.count(OrganizationMember.id)).where(
                    OrganizationMember.organization_id == ctx.organization_id,
                    OrganizationMember.role == ROLE_ADMIN,
                    OrganizationMember.status == "active",
                )
            )
            or 0
        )
        if admin_count <= 1:
            raise ValidationAppError("Cannot demote or disable the last active admin of the organization.", code="last_admin")

    mem.role = new_role
    if payload.status is not None:
        mem.status = payload.status
        if payload.status == "active":
            mem.removed_at = None
    mem.permissions_json = sanitize_permissions(
        new_role, payload.permissions if payload.permissions is not None else mem.permissions_json
    )
    # Allow admin to edit non-security member profile fields ONLY for single-org members (multi-org protection!)
    if any(v is not None for v in (payload.full_name, payload.first_name, payload.last_name, payload.display_name, payload.phone_number)):
        other_org_count = int(
            db.scalar(
                select(func.count(OrganizationMember.id)).where(
                    OrganizationMember.user_id == member_user_id,
                    OrganizationMember.organization_id != ctx.organization_id,
                    OrganizationMember.status == "active",
                )
            )
            or 0
        )
        if other_org_count > 0:
            raise ForbiddenError(
                "This user belongs to multiple organizations. They must edit their own profile to protect other workspaces.",
                code="multi_org_profile_protected",
            )
        target_user = db.get(User, member_user_id)
        if target_user is not None:
            if payload.first_name is not None:
                target_user.first_name = payload.first_name.strip() or None
            if payload.last_name is not None:
                target_user.last_name = payload.last_name.strip() or None
            if payload.full_name is not None:
                target_user.full_name = payload.full_name.strip()
            if payload.display_name is not None:
                target_user.display_name = payload.display_name.strip() or None
            if payload.phone_number is not None:
                target_user.phone_number = payload.phone_number.strip() or None
            db.add(target_user)
    db.add(mem)
    db.commit()
    db.refresh(mem)
    audit_log_service.record(
        db,
        action="member.updated",
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        resource_type="member",
        resource_id=member_user_id,
        details={"role": mem.role, "status": mem.status, "permissions": mem.permissions_json},
    )
    return {
        "user_id": member_user_id,
        "role": mem.role,
        "status": mem.status,
        "permissions": sorted(effective_permissions(mem.role, mem.permissions_json)),
    }


@router.delete("/{org_id}/members/{member_user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    org_id: str,
    member_user_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> Response:
    """Safely soft-remove a member from the organization WITHOUT deleting any user data.

    Preserves: User identity, personal memories, conversations, messages, tasks, documents, audit logs.
    Revokes:   Organization membership (status='removed'), active document assignment (is_active=False),
               and immediately clears/revokes active sessions bound to this organization.
    """
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_MEMBER_REMOVE)
    mem = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization_id,
            OrganizationMember.user_id == member_user_id,
            OrganizationMember.status.in_(["active", "suspended", "disabled", "invited"]),
        )
    )
    if mem is None:
        raise NotFoundError("Member not found in this organization.", code="member_not_found")
    org = db.get(Organization, ctx.organization_id)
    if org is not None and org.owner_user_id == member_user_id:
        raise ValidationAppError(
            "Transfer organization ownership to another administrator before removing the owner.",
            code="owner_transfer_required",
        )
    if mem.role == ROLE_ADMIN and mem.status == "active":
        admin_count = int(
            db.scalar(
                select(func.count(OrganizationMember.id)).where(
                    OrganizationMember.organization_id == ctx.organization_id,
                    OrganizationMember.role == ROLE_ADMIN,
                    OrganizationMember.status == "active",
                )
            )
            or 0
        )
        if admin_count <= 1:
            raise ValidationAppError("Cannot remove the last admin of the organization.", code="last_admin")

    now = datetime.now(timezone.utc)
    mem.status = "removed"
    mem.removed_at = now

    # Soft-deactivate ALL document assignments for this member (preserve historical ownership record!)
    assigns = list(
        db.scalars(
            select(MemberDocumentAssignment).where(
                MemberDocumentAssignment.organization_id == ctx.organization_id,
                MemberDocumentAssignment.user_id == member_user_id,
                MemberDocumentAssignment.is_active.is_(True),
            )
        ).all()
    )
    for assign in assigns:
        assign.is_active = False
        db.add(assign)

    # Immediately revoke access through this organization on ALL active sessions
    other_active_org = db.scalar(
        select(OrganizationMember.organization_id).where(
            OrganizationMember.user_id == member_user_id,
            OrganizationMember.organization_id != ctx.organization_id,
            OrganizationMember.status == "active",
        ).limit(1)
    )
    active_sessions = list(
        db.scalars(
            select(AuthSession).where(
                AuthSession.user_id == member_user_id,
                AuthSession.active_organization_id == ctx.organization_id,
                AuthSession.revoked_at.is_(None),
            )
        ).all()
    )
    for sess in active_sessions:
        sess.active_organization_id = other_active_org  # switch away or clear immediately
        if other_active_org is None:
            sess.revoked_at = now  # no other active orgs -> force re-auth immediately
        db.add(sess)

    db.add(mem)
    db.commit()
    audit_log_service.record(
        db,
        action="member.removed",
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        resource_type="member",
        resource_id=member_user_id,
        details={"soft_removed": True, "data_preserved": True, "sessions_updated": len(active_sessions)},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{org_id}/members/{member_user_id}/restore")
def restore_member(
    org_id: str,
    member_user_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Restore a previously removed member cleanly without duplicating user or memory records."""
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_MEMBER_INVITE)
    mem = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization_id,
            OrganizationMember.user_id == member_user_id,
            OrganizationMember.status.in_(["removed", "suspended", "disabled"]),
        )
    )
    if mem is None:
        raise NotFoundError("Removed member not found in this organization.", code="member_not_found")
    mem.status = "active"
    mem.removed_at = None
    db.add(mem)
    db.commit()
    db.refresh(mem)
    audit_log_service.record(
        db,
        action="member.restored",
        organization_id=ctx.organization_id,
        actor_user_id=ctx.user_id,
        resource_type="member",
        resource_id=member_user_id,
    )
    return {
        "user_id": member_user_id,
        "role": mem.role,
        "status": mem.status,
        "permissions": sorted(effective_permissions(mem.role, mem.permissions_json)),
    }


# ---- Document Assignment Endpoints ----

@router.get("/{org_id}/assignments", response_model=list[MemberAssignmentOut])
def list_assignments(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[MemberAssignmentOut]:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_DOCUMENT_ASSIGN)
    items = document_assignment_service.list_org_assignments(db, ctx.organization_id)
    return [MemberAssignmentOut(**item) for item in items]


@router.post("/{org_id}/assignments", response_model=MemberAssignmentOut, status_code=status.HTTP_201_CREATED)
def assign_document(
    org_id: str,
    payload: AssignDocumentRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> MemberAssignmentOut:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_DOCUMENT_ASSIGN)
    if payload.document_ids is not None:
        updated = document_assignment_service.set_member_assignments(
            db,
            ctx=ctx,
            target_user_id=payload.user_id,
            document_ids=payload.document_ids,
        )
        if not updated:
            raise ValidationAppError("Use PUT /assignments/{user_id} to clear all assignments.", code="empty_document_ids")
        return MemberAssignmentOut(**updated[0])
    if not payload.document_id:
        raise ValidationAppError("Provide document_id or document_ids.", code="missing_document_id")
    assignment = document_assignment_service.assign_document(
        db,
        ctx=ctx,
        target_user_id=payload.user_id,
        document_id=payload.document_id,
    )
    user = db.get(User, assignment.user_id)
    doc = db.get(Document, assignment.document_id)
    return MemberAssignmentOut(
        id=assignment.id,
        organization_id=assignment.organization_id,
        user_id=assignment.user_id,
        user_email=user.email if user else None,
        user_name=user.full_name if user else None,
        document_id=assignment.document_id,
        document_name=(doc.document_name or doc.filename) if doc else "",
        file_type=doc.file_type if doc else None,
        latest_version_number=(doc.latest_version_number or 1) if doc else 1,
        assigned_by_user_id=assignment.assigned_by_user_id,
        is_active=assignment.is_active,
        updated_at=assignment.updated_at,
    )


@router.put("/{org_id}/assignments/{member_user_id}", response_model=list[MemberAssignmentOut])
def set_member_assignments(
    org_id: str,
    member_user_id: str,
    payload: SetMemberAssignmentsRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[MemberAssignmentOut]:
    """Atomically save/replace all assigned documents for a member in this organization."""
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_DOCUMENT_ASSIGN)
    items = document_assignment_service.set_member_assignments(
        db,
        ctx=ctx,
        target_user_id=member_user_id,
        document_ids=payload.document_ids,
    )
    return [MemberAssignmentOut(**item) for item in items]


@router.delete("/{org_id}/assignments/{member_user_id}/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_single_assignment(
    org_id: str,
    member_user_id: str,
    document_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> Response:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_DOCUMENT_ASSIGN)
    document_assignment_service.remove_assignment(
        db, ctx=ctx, target_user_id=member_user_id, document_id=document_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{org_id}/assignments/{member_user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_assignment(
    org_id: str,
    member_user_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> Response:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_DOCUMENT_ASSIGN)
    document_assignment_service.remove_assignment(db, ctx=ctx, target_user_id=member_user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{org_id}/my-assignment")
def get_my_assignment(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ctx = _require_org_ctx(org_id, auth, db)
    docs = document_assignment_service.get_assigned_documents(db, ctx.organization_id, ctx.user_id)
    serialized = [
        {
            "id": doc.id,
            "filename": doc.document_name or doc.filename,
            "file_type": doc.file_type,
            "latest_version_id": doc.latest_version_id,
            "latest_version_number": doc.latest_version_number or 1,
            "total_pages": doc.total_pages or 0,
            "status": doc.status,
        }
        for doc in docs
    ]
    return {
        "assigned": len(serialized) > 0,
        "document": serialized[0] if serialized else None,
        "documents": serialized,
    }


# ---- Organization Lifecycle, Managed Organizations & Ownership Transfer ----

@router.get("/{org_id}/managed", response_model=list[ManagedOrganizationOut])
def list_managed_organizations(
    org_id: str,
    include_archived: bool = Query(default=True),
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[ManagedOrganizationOut]:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_ORGANIZATION_MANAGE)
    items = tenant_isolation_service.list_managed_organizations(
        db,
        actor_user_id=ctx.user_id,
        root_org_id=ctx.organization_id,
        include_archived=include_archived,
    )
    return [ManagedOrganizationOut(**item) for item in items]


@router.get("/{org_id}/dependencies", response_model=OrganizationDependenciesOut)
def get_organization_dependencies(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> OrganizationDependenciesOut:
    user, _session = auth
    if not (
        tenant_isolation_service.can_manage_organization(db, user.id, org_id)
        or tenant_isolation_service.can_archive_or_delete_organization(db, user.id, org_id)
    ):
        raise ForbiddenError(
            "You do not have permission to inspect dependencies for this organization.",
            code="org_access_denied",
        )
    info = tenant_isolation_service.get_organization_dependencies(
        db, actor_user_id=user.id, target_org_id=org_id
    )
    return OrganizationDependenciesOut(**info)


@router.post("/{org_id}/archive")
def archive_organization(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user, _session = auth
    org = tenant_isolation_service.archive_organization(
        db, actor_user=user, target_org_id=org_id
    )
    return {
        "id": org.id,
        "name": org.name,
        "lifecycle_status": org.lifecycle_status,
        "is_active": org.is_active,
        "archived_at": org.archived_at.isoformat() if org.archived_at else None,
        "purge_after_at": org.purge_after_at.isoformat() if org.purge_after_at else None,
    }


@router.post("/{org_id}/restore")
def restore_organization(
    org_id: str,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user, _session = auth
    org = tenant_isolation_service.restore_organization(
        db, actor_user=user, target_org_id=org_id
    )
    return {
        "id": org.id,
        "name": org.name,
        "lifecycle_status": org.lifecycle_status,
        "is_active": org.is_active,
        "archived_at": None,
        "purge_after_at": None,
    }


@router.post("/{org_id}/transfer-ownership")
def transfer_organization_ownership(
    org_id: str,
    payload: TransferOwnershipRequest,
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user, _session = auth
    org = tenant_isolation_service.transfer_ownership(
        db,
        actor_user=user,
        target_org_id=org_id,
        new_owner_user_id=payload.new_owner_user_id,
    )
    return {
        "id": org.id,
        "name": org.name,
        "owner_user_id": org.owner_user_id,
    }


@router.delete("/{org_id}")
def permanently_delete_organization(
    org_id: str,
    confirm_name: str = Query(..., min_length=1, max_length=160),
    confirm_early_purge: bool = Query(default=False),
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user, _session = auth
    return tenant_isolation_service.permanently_delete_organization(
        db,
        actor_user=user,
        target_org_id=org_id,
        confirm_name=confirm_name,
        confirm_early_purge=confirm_early_purge,
    )


# ---- Audit Logs (Admin only) ----

@router.get("/{org_id}/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    org_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    auth: tuple[User, AuthSession] = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[AuditLogOut]:
    ctx = _require_org_ctx(org_id, auth, db, permission=PERM_AUDIT_VIEW)
    rows = list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.organization_id == ctx.organization_id)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        ).all()
    )
    return [AuditLogOut.model_validate(r) for r in rows]
