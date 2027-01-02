"""Tests for Nexora AI admin-created member accounts, temp credentials, profile & RBAC."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.models.tenant import User


def _hdr(token: str, org_id: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if org_id:
        h["X-Organization-Id"] = org_id
    return h


def _register(client, email: str, name: str, password: str = "StrongPass!123", org: str | None = None):
    payload = {"email": email, "full_name": name, "password": password}
    if org:
        payload["organization_name"] = org
    r = client.post("/api/auth/register", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def test_admin_creates_member_forced_password_change_and_readonly_email(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)

    admin = _register(client, "boss@corp.io", "Org Boss", org="Corp One")
    a_tok, org_id = admin["access_token"], admin["active_organization_id"]

    # Admin directly creates a member account (no registration required)
    created = client.post(
        f"/api/organizations/{org_id}/members/create",
        headers=_hdr(a_tok),
        json={
            "full_name": "Priya Nair",
            "email": "priya@corp.io",
            "phone_number": "+91 98765 43210",
            "role": "member",
            "permissions": ["task.manage", "calculator.use"],
        },
    )
    assert created.status_code == 201, created.text
    cdata = created.json()
    assert cdata["created_new_user"] is True
    assert cdata["must_change_password"] is True
    assert cdata["email_sent"] is False
    temp_pw = cdata["temporary_password"]
    assert temp_pw and len(temp_pw) >= 8

    # Password is stored hashed with scrypt, NEVER plaintext
    user = db.query(User).filter(User.email == "priya@corp.io").first()
    assert user is not None and user.password_hash.startswith("scrypt$")
    assert temp_pw not in user.password_hash

    # Member list NEVER exposes temporary_password or password_hash
    members = client.get(f"/api/organizations/{org_id}/members", headers=_hdr(a_tok)).json()
    priya_row = next(m for m in members if m["email"] == "priya@corp.io")
    assert "temporary_password" not in priya_row
    assert "password_hash" not in priya_row
    assert priya_row["must_change_password"] is True

    # Member logs in directly using email + temp password
    login = client.post("/api/auth/login", json={"email": "priya@corp.io", "password": temp_pw})
    assert login.status_code == 200
    m_tok = login.json()["access_token"]
    assert login.json()["user"]["must_change_password"] is True

    # Wrong current password rejected
    bad_pw = client.post(
        "/api/auth/change-password",
        headers=_hdr(m_tok),
        json={"current_password": "wrong", "new_password": "BrandNewPassword!9"},
    )
    assert bad_pw.status_code == 401

    # Valid password change clears must_change_password
    ok_pw = client.post(
        "/api/auth/change-password",
        headers=_hdr(m_tok),
        json={"current_password": temp_pw, "new_password": "BrandNewPassword!9"},
    )
    assert ok_pw.status_code == 200
    me = client.get("/api/auth/me", headers=_hdr(m_tok)).json()
    assert me["user"]["must_change_password"] is False

    # Member attempts email modification — backend MUST explicitly reject it (422)!
    bad_email = client.patch(
        "/api/auth/me",
        headers=_hdr(m_tok),
        json={
            "full_name": "Priya K Nair",
            "display_name": "Priya",
            "phone_number": "+91 90000 11111",
            "email": "hijacked@evil.com",
        },
    )
    assert bad_email.status_code == 422

    # Member updates allowed profile fields without email -> succeeds and email remains untouched!
    upd = client.patch(
        "/api/auth/me",
        headers=_hdr(m_tok),
        json={
            "full_name": "Priya K Nair",
            "display_name": "Priya",
            "phone_number": "+91 90000 11111",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["full_name"] == "Priya K Nair"
    assert upd.json()["display_name"] == "Priya"
    assert upd.json()["email"] == "priya@corp.io"

    # Member cannot create members or reset others' access
    assert client.post(
        f"/api/organizations/{org_id}/members/create",
        headers=_hdr(m_tok),
        json={"full_name": "Rogue", "email": "rogue@corp.io", "role": "member"},
    ).status_code == 403

    # Admin disables membership -> member immediately loses access
    dis = client.patch(
        f"/api/organizations/{org_id}/members/{cdata['user_id']}",
        headers=_hdr(a_tok),
        json={"status": "disabled"},
    )
    assert dis.status_code == 200
    assert client.get("/api/documents", headers=_hdr(m_tok, org_id)).status_code == 403

    # Admin reactivates membership -> member regains access
    react = client.patch(
        f"/api/organizations/{org_id}/members/{cdata['user_id']}",
        headers=_hdr(a_tok),
        json={"status": "active"},
    )
    assert react.status_code == 200
    assert client.get("/api/documents", headers=_hdr(m_tok, org_id)).status_code == 200

    # Single-org admin CAN reset member access (issues fresh temp pw)
    reset = client.post(
        f"/api/organizations/{org_id}/members/{cdata['user_id']}/reset-access",
        headers=_hdr(a_tok),
    )
    assert reset.status_code == 200
    assert reset.json()["must_change_password"] is True
    assert reset.json()["temporary_password"] != temp_pw


def test_existing_global_user_added_without_password_overwrite_and_protected(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)

    org1_admin = _register(client, "admin1@org1.io", "Admin One", org="Org One")
    org2_admin = _register(client, "admin2@org2.io", "Admin Two", org="Org Two")
    existing = _register(client, "shared@nexora.io", "Shared User", password="OriginalUser!Pass9", org="Shared Personal Org")

    # Org 2 admin adds existing global user email -> NO duplicate, NO password overwrite!
    added = client.post(
        f"/api/organizations/{org2_admin['active_organization_id']}/members/create",
        headers=_hdr(org2_admin["access_token"]),
        json={
            "full_name": "Shared User",
            "email": "shared@nexora.io",
            "temporary_password": "AttemptedOverwrite!1",
            "role": "member",
        },
    )
    assert added.status_code == 201
    assert added.json()["created_new_user"] is False
    assert added.json()["temporary_password"] is None
    assert db.query(User).filter(User.email == "shared@nexora.io").count() == 1

    # Original password still works (NOT overwritten!)
    login = client.post("/api/auth/login", json={"email": "shared@nexora.io", "password": "OriginalUser!Pass9"})
    assert login.status_code == 200

    # Org 2 admin CANNOT reset password of multi-org user (protects Org Personal!)
    blocked_reset = client.post(
        f"/api/organizations/{org2_admin['active_organization_id']}/members/{existing['user']['id']}/reset-access",
        headers=_hdr(org2_admin["access_token"]),
    )
    assert blocked_reset.status_code == 403
