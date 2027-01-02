"""Comprehensive tests for hierarchical organizations, lifecycle (archive/restore/delete),
dependency validation, ownership transfer, recursive permissions, and anti-escalation security.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.main import create_app
from app.models.document import Document
from app.models.tenant import Organization
from app.services.rate_limit_service import rate_limit_service


@pytest.fixture()
def auth_client(db: Session, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)
    monkeypatch.setattr(get_settings(), "expose_dev_tokens", True)
    monkeypatch.setattr(get_settings(), "org_soft_delete_retention_days", 30)
    rate_limit_service.reset()
    app = create_app()

    def _override_get_db():
        yield db

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    rate_limit_service.reset()


def _register(client: TestClient, email: str, name: str, org_name: str, password: str = "StrongPass!123") -> dict:
    r = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": name, "password": password, "organization_name": org_name},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _login(client: TestClient, email: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def _hdr(token: str, org_id: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if org_id:
        h["X-Organization-Id"] = org_id
    return h


def _create_member(client: TestClient, token: str, org_id: str, email: str, name: str, role: str = "member") -> dict:
    r = client.post(
        f"/api/organizations/{org_id}/members/create",
        headers=_hdr(token, org_id),
        json={"full_name": name, "email": email, "role": role, "temporary_password": "TempPassword!123"},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_hierarchy_recursive_permissions_isolation_and_no_self_escalation(auth_client: TestClient):
    # Org A (root) created by Owner A
    a_auth = _register(auth_client, "owner_a@example.com", "Owner A", "Organization A")
    tok_a = a_auth["access_token"]
    org_a = a_auth["active_organization_id"]

    # Org A creates Org B and Org C
    res_b = auth_client.post(
        "/api/organizations",
        headers=_hdr(tok_a, org_a),
        json={"name": "Organization B", "parent_organization_id": org_a},
    )
    assert res_b.status_code == 201, res_b.text
    org_b = res_b.json()["id"]

    res_c = auth_client.post(
        "/api/organizations",
        headers=_hdr(tok_a, org_a),
        json={"name": "Organization C", "parent_organization_id": org_a},
    )
    assert res_c.status_code == 201, res_c.text
    org_c = res_c.json()["id"]

    # Org B creates Org D (depth 2)
    res_d = auth_client.post(
        "/api/organizations",
        headers=_hdr(tok_a, org_b),
        json={"name": "Organization D", "parent_organization_id": org_b},
    )
    assert res_d.status_code == 201, res_d.text
    org_d = res_d.json()["id"]

    # Org A lists managed orgs recursively -> sees B, C, D
    managed = auth_client.get(f"/api/organizations/{org_a}/managed", headers=_hdr(tok_a, org_a))
    assert managed.status_code == 200
    managed_ids = {m["id"] for m in managed.json()}
    assert {org_b, org_c, org_d}.issubset(managed_ids)

    # Dedicated branch admin INSIDE Org B only (NOT in A or C)
    _create_member(auth_client, tok_a, org_b, "branch_b_admin@example.com", "Branch B Admin", role="admin")
    tok_b = _login(auth_client, "branch_b_admin@example.com", "TempPassword!123")["access_token"]

    # Branch B admin MUST NOT escalate to Org A or sibling Org C
    assert auth_client.get(f"/api/organizations/{org_a}", headers=_hdr(tok_b, org_a)).status_code == 403
    assert auth_client.get(f"/api/organizations/{org_c}", headers=_hdr(tok_b, org_c)).status_code == 403
    assert auth_client.post(f"/api/organizations/{org_a}/archive", headers=_hdr(tok_b)).status_code == 403
    assert auth_client.post(f"/api/organizations/{org_c}/archive", headers=_hdr(tok_b)).status_code == 403
    assert auth_client.post(
        "/api/organizations",
        headers=_hdr(tok_b, org_b),
        json={"name": "Unauthorized Under A", "parent_organization_id": org_a},
    ).status_code == 403

    # Branch B admin MUST NOT archive/delete their own managed branch B (higher-level admin required)
    assert auth_client.post(f"/api/organizations/{org_b}/archive", headers=_hdr(tok_b)).status_code == 403
    assert auth_client.delete(
        f"/api/organizations/{org_b}?confirm_name=Organization%20B&confirm_early_purge=true",
        headers=_hdr(tok_b),
    ).status_code == 403

    # Branch B admin CAN recursively archive child Org D under B!
    arch_d = auth_client.post(f"/api/organizations/{org_d}/archive", headers=_hdr(tok_b))
    assert arch_d.status_code == 200, arch_d.text
    assert arch_d.json()["lifecycle_status"] == "archived"

    # Org A admin can also recursively restore Org D (higher-level ancestor)
    rest_d = auth_client.post(f"/api/organizations/{org_d}/restore", headers=_hdr(tok_a))
    assert rest_d.status_code == 200, rest_d.text
    assert rest_d.json()["lifecycle_status"] == "active"

    # Attempting to overwrite parent_organization_id via PATCH is ignored (no self-escalation)
    auth_client.patch(
        f"/api/organizations/{org_b}",
        headers=_hdr(tok_b, org_b),
        json={"display_name": "Branch B Updated", "parent_organization_id": None},
    )
    deps_b = auth_client.get(f"/api/organizations/{org_b}/dependencies", headers=_hdr(tok_a))
    assert deps_b.status_code == 200
    assert deps_b.json()["counts"]["active_managed_orgs"] == 1


def test_archive_dependency_checks_recovery_period_and_permanent_delete(auth_client: TestClient, db: Session):
    a_auth = _register(auth_client, "lifecycle_owner@example.com", "Owner", "Root Org")
    tok = a_auth["access_token"]
    org_root = a_auth["active_organization_id"]

    org_branch = auth_client.post(
        "/api/organizations",
        headers=_hdr(tok, org_root),
        json={"name": "Branch One", "parent_organization_id": org_root},
    ).json()["id"]

    org_leaf = auth_client.post(
        "/api/organizations",
        headers=_hdr(tok, org_branch),
        json={"name": "Leaf Unit", "parent_organization_id": org_branch},
    ).json()["id"]

    # Seed a document inside Leaf Unit to verify archive preserves data & delete counts it
    db.add(
        Document(
            organization_id=org_leaf,
            filename="leaf_report.pdf",
            document_name="leaf_report.pdf",
            stored_filename="leaf_report_stored.pdf",
            file_type="pdf",
            file_size_bytes=1234,
            sha256="a" * 64,
            status="completed",
        )
    )
    db.commit()

    # Cannot archive Branch One while active Leaf Unit exists (409)
    blocked_arch = auth_client.post(f"/api/organizations/{org_branch}/archive", headers=_hdr(tok))
    assert blocked_arch.status_code == 409
    assert blocked_arch.json()["error"]["code"] == "active_children_exist"

    # Cannot permanently delete Leaf Unit while still active (409)
    assert auth_client.delete(
        f"/api/organizations/{org_leaf}?confirm_name=Leaf%20Unit&confirm_early_purge=true",
        headers=_hdr(tok),
    ).status_code == 409

    # Archive Leaf Unit -> access immediately blocked, data preserved
    arch_leaf = auth_client.post(f"/api/organizations/{org_leaf}/archive", headers=_hdr(tok))
    assert arch_leaf.status_code == 200
    assert arch_leaf.json()["is_active"] is False
    assert arch_leaf.json()["purge_after_at"] is not None
    assert auth_client.get(f"/api/organizations/{org_leaf}", headers=_hdr(tok, org_leaf)).status_code == 403
    assert db.query(Document).filter(Document.organization_id == org_leaf).count() == 1

    # Cannot permanently delete Branch One while archived Leaf Unit still references it (409)
    assert auth_client.post(f"/api/organizations/{org_branch}/archive", headers=_hdr(tok)).status_code == 200
    assert auth_client.delete(
        f"/api/organizations/{org_branch}?confirm_name=Branch%20One&confirm_early_purge=true",
        headers=_hdr(tok),
    ).status_code == 409

    # Cannot restore Leaf Unit while managing Branch One is archived (409)
    assert auth_client.post(f"/api/organizations/{org_leaf}/restore", headers=_hdr(tok)).status_code == 409

    # Dependency summary accurately reports document count & recovery window
    deps = auth_client.get(f"/api/organizations/{org_leaf}/dependencies", headers=_hdr(tok)).json()
    assert deps["counts"]["documents"] == 1
    assert deps["in_recovery_period"] is True

    # Mismatched confirmation name rejected (422)
    assert auth_client.delete(
        f"/api/organizations/{org_leaf}?confirm_name=Wrong%20Name&confirm_early_purge=true",
        headers=_hdr(tok),
    ).status_code == 422

    # Early permanent deletion inside recovery window rejected without confirm_early_purge (409)
    assert auth_client.delete(
        f"/api/organizations/{org_leaf}?confirm_name=Leaf%20Unit",
        headers=_hdr(tok),
    ).status_code == 409

    # Permanent delete succeeds with exact name + explicit early purge confirmation
    del_res = auth_client.delete(
        f"/api/organizations/{org_leaf}?confirm_name=Leaf%20Unit&confirm_early_purge=true",
        headers=_hdr(tok),
    )
    assert del_res.status_code == 200, del_res.text
    assert db.get(Organization, org_leaf) is None
    assert db.query(Document).filter(Document.organization_id == org_leaf).count() == 0

    # Surviving audit trail exists on managing parent organization (Branch One)
    auth_client.post(f"/api/organizations/{org_branch}/restore", headers=_hdr(tok))
    logs = auth_client.get(f"/api/organizations/{org_branch}/audit-logs", headers=_hdr(tok, org_branch)).json()
    actions = {entry["action"] for entry in logs}
    assert "organization.archived" in actions
    assert "organization.restored" in actions
    assert "organization.permanently_deleted" in actions


def test_ownership_transfer_and_owner_protection(auth_client: TestClient):
    owner_auth = _register(auth_client, "orig_owner@example.com", "Original Owner", "Transfer Corp")
    tok_owner = owner_auth["access_token"]
    org_id = owner_auth["active_organization_id"]
    owner_id = owner_auth["user"]["id"]

    # Create regular member and second admin
    member = _create_member(auth_client, tok_owner, org_id, "member_x@example.com", "Member X", role="member")
    admin2 = _create_member(auth_client, tok_owner, org_id, "admin_two@example.com", "Admin Two", role="admin")
    tok_admin2 = _login(auth_client, "admin_two@example.com", "TempPassword!123")["access_token"]

    # Cannot transfer ownership to non-admin member (422)
    bad_xfer = auth_client.post(
        f"/api/organizations/{org_id}/transfer-ownership",
        headers=_hdr(tok_owner),
        json={"new_owner_user_id": member["user_id"]},
    )
    assert bad_xfer.status_code == 422
    assert bad_xfer.json()["error"]["code"] == "owner_must_be_admin"

    # Admin Two cannot remove or demote the current owner (422)
    assert auth_client.delete(
        f"/api/organizations/{org_id}/members/{owner_id}",
        headers=_hdr(tok_admin2, org_id),
    ).status_code == 422
    assert auth_client.patch(
        f"/api/organizations/{org_id}/members/{owner_id}",
        headers=_hdr(tok_admin2, org_id),
        json={"role": "member"},
    ).status_code == 422

    # Transfer ownership to Admin Two succeeds
    xfer = auth_client.post(
        f"/api/organizations/{org_id}/transfer-ownership",
        headers=_hdr(tok_owner),
        json={"new_owner_user_id": admin2["user_id"]},
    )
    assert xfer.status_code == 200, xfer.text
    assert xfer.json()["owner_user_id"] == admin2["user_id"]

    # Audit log records ownership transfer
    logs = auth_client.get(f"/api/organizations/{org_id}/audit-logs", headers=_hdr(tok_admin2, org_id)).json()
    assert any(l["action"] == "organization.ownership_transferred" for l in logs)

    # Original owner can no longer archive root org; new owner CAN!
    assert auth_client.post(f"/api/organizations/{org_id}/archive", headers=_hdr(tok_owner)).status_code == 403
    assert auth_client.post(f"/api/organizations/{org_id}/archive", headers=_hdr(tok_admin2)).status_code == 200
