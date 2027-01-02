"""Comprehensive multi-tenant SaaS security, RBAC, auth & document-assignment tests.

Runs strictly with AUTH_REQUIRED=True (deny-by-default) to verify every security boundary.
"""

from __future__ import annotations

import math

import pytest

from app.core.config import get_settings
from app.models.tenant import User
from app.services.embedding_service import embedding_service
from app.services.llm_service import llm_service


def _hashed_vec(text: str, dim: int = 384) -> list[float]:
    vec = [0.0] * dim
    for word in text.lower().split():
        clean = "".join(ch for ch in word if ch.isalnum())
        if len(clean) < 2:
            continue
        vec[hash(clean) % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _make_pdf_bytes(text: str) -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture()
def saas_env(monkeypatch, client, db):
    """Enable strict AUTH_REQUIRED=True and stub embeddings/LLM deterministically."""
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_required", True)
    monkeypatch.setattr(settings, "expose_dev_tokens", True)

    def fake_embed_texts(texts, *, batch_size=16, progress_cb=None):
        res = [_hashed_vec(t) for t in texts]
        if progress_cb:
            progress_cb(len(texts), len(texts))
        return res

    async def fake_llm_chat(messages, temperature=None, json_format=False, strip_thinking=True):
        ctx = messages[-1]["content"] if messages else ""
        if "handbook" in ctx.lower() or "vacation" in ctx.lower():
            return "According to Employee_Handbook.pdf [Source 1], employees get 20 vacation days."
        if "policy" in ctx.lower() or "remote" in ctx.lower():
            return "According to Company_Policy.pdf [Source 1], remote work is allowed 3 days a week."
        if "technical" in ctx.lower() or "kubernetes" in ctx.lower():
            return "According to Technical_Docs.pdf [Source 1], deployments run on Kubernetes clusters."
        return "Grounded response [Source 1]."

    monkeypatch.setattr(embedding_service, "embed_texts", fake_embed_texts)
    monkeypatch.setattr(embedding_service, "embed_query", _hashed_vec)
    monkeypatch.setattr(llm_service, "chat", fake_llm_chat)
    return client, db


def _headers(token: str, org_id: str | None = None) -> dict[str, str]:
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


def test_unauthenticated_requests_denied(saas_env):
    client, _db = saas_env
    for method, url in [
        ("get", "/api/documents"),
        ("get", "/api/tasks"),
        ("get", "/api/conversations"),
        ("get", "/api/organizations"),
        ("get", "/api/auth/me"),
    ]:
        resp = getattr(client, method)(url)
        assert resp.status_code == 401, f"{method.upper()} {url} returned {resp.status_code}"
    assert client.post("/api/chat", json={"message": "hello"}).status_code == 401


def test_auth_lifecycle_scrypt_refresh_logout_and_password_reset(saas_env):
    client, db = saas_env
    reg = _register(client, "alice@alpha.io", "Alice", "MySecret!Pass9", org="Alpha Corp")
    assert reg["active_organization_id"] is not None
    assert reg["organizations"][0]["role"] == "admin"

    # Password is stored hashed with scrypt, NEVER plaintext
    user = db.query(User).filter(User.email == "alice@alpha.io").first()
    assert user is not None
    assert user.password_hash.startswith("scrypt$")
    assert "MySecret!Pass9" not in user.password_hash

    # Wrong password rejected
    bad = client.post("/api/auth/login", json={"email": "alice@alpha.io", "password": "wrong"})
    assert bad.status_code == 401

    # Refresh rotates tokens cleanly
    ref = client.post("/api/auth/refresh", json={"refresh_token": reg["refresh_token"]})
    assert ref.status_code == 200
    new_access = ref.json()["access_token"]
    assert new_access != reg["access_token"]
    # Old access token no longer works after rotation
    assert client.get("/api/auth/me", headers=_headers(reg["access_token"])).status_code == 401
    assert client.get("/api/auth/me", headers=_headers(new_access)).status_code == 200

    # Logout revokes session immediately
    assert client.post("/api/auth/logout", headers=_headers(new_access)).status_code == 204
    assert client.get("/api/auth/me", headers=_headers(new_access)).status_code == 401

    # Password reset issues token and revokes active sessions upon confirmation
    login = client.post("/api/auth/login", json={"email": "alice@alpha.io", "password": "MySecret!Pass9"}).json()
    reset_req = client.post("/api/auth/password-reset/request", json={"email": "alice@alpha.io"})
    assert reset_req.status_code == 200
    rtok = reset_req.json()["dev_reset_token"]
    confirm = client.post("/api/auth/password-reset/confirm", json={"token": rtok, "new_password": "NewStrong!Pass7"})
    assert confirm.status_code == 200
    # Active session revoked
    assert client.get("/api/auth/me", headers=_headers(login["access_token"])).status_code == 401
    # New password works
    assert client.post("/api/auth/login", json={"email": "alice@alpha.io", "password": "NewStrong!Pass7"}).status_code == 200


def test_strict_tenant_isolation_alpha_vs_beta(saas_env):
    client, _db = saas_env
    alpha = _register(client, "admin@alpha.io", "Alpha Admin", org="Organization Alpha")
    beta = _register(client, "admin@beta.io", "Beta Admin", org="Organization Beta")
    alpha_tok, alpha_org = alpha["access_token"], alpha["active_organization_id"]
    beta_tok, beta_org = beta["access_token"], beta["active_organization_id"]

    # Beta creates document, task, and conversation
    b_doc = client.post(
        "/api/documents/upload",
        headers=_headers(beta_tok, beta_org),
        files={"file": ("Beta_Secret.pdf", _make_pdf_bytes("Beta secret project codename Obsidian 42."), "application/pdf")},
    )
    assert b_doc.status_code == 201
    b_doc_id = b_doc.json()["document"]["id"]

    b_task = client.post(
        "/api/tasks",
        headers=_headers(beta_tok, beta_org),
        json={"title": "Beta confidential launch", "priority": "high"},
    )
    assert b_task.status_code == 201
    b_task_id = b_task.json()["id"]

    b_chat = client.post(
        "/api/chat",
        headers=_headers(beta_tok, beta_org),
        json={"message": "What is my Beta secret document codename?"},
    )
    assert b_chat.status_code == 200
    b_conv_id = b_chat.json()["conversation_id"]

    # Alpha uploads the SAME file bytes -> must NOT collide or leak Beta's document ID
    a_doc = client.post(
        "/api/documents/upload",
        headers=_headers(alpha_tok, alpha_org),
        files={"file": ("Alpha_Copy.pdf", _make_pdf_bytes("Beta secret project codename Obsidian 42."), "application/pdf")},
    )
    assert a_doc.status_code == 201
    assert a_doc.json()["duplicate"] is False
    assert a_doc.json()["document"]["id"] != b_doc_id

    # Cross-tenant header spoofing MUST return 403
    assert client.get("/api/documents", headers=_headers(alpha_tok, beta_org)).status_code == 403
    assert client.post(f"/api/organizations/{beta_org}/switch", headers=_headers(alpha_tok)).status_code == 403
    assert client.get(f"/api/organizations/{beta_org}/members", headers=_headers(alpha_tok)).status_code == 403
    assert client.get(f"/api/organizations/{beta_org}/audit-logs", headers=_headers(alpha_tok)).status_code == 403

    # Direct IDOR attempts MUST fail (404 — no metadata leaked!)
    assert client.get(f"/api/documents/{b_doc_id}/file", headers=_headers(alpha_tok, alpha_org)).status_code == 404
    assert client.get(f"/api/documents/{b_doc_id}/chunks", headers=_headers(alpha_tok, alpha_org)).status_code == 404
    assert client.delete(f"/api/documents/{b_doc_id}", headers=_headers(alpha_tok, alpha_org)).status_code == 404
    assert client.get(f"/api/tasks/{b_task_id}", headers=_headers(alpha_tok, alpha_org)).status_code == 404
    assert client.delete(f"/api/tasks/{b_task_id}", headers=_headers(alpha_tok, alpha_org)).status_code == 404
    assert client.get(f"/api/conversations/{b_conv_id}", headers=_headers(alpha_tok, alpha_org)).status_code == 404
    assert client.delete(f"/api/conversations/{b_conv_id}", headers=_headers(alpha_tok, alpha_org)).status_code == 404


def test_member_single_assigned_document_rbac_and_reassignment(saas_env):
    client, _db = saas_env
    admin = _register(client, "owner@acme.io", "Acme Admin", org="Acme Corp")
    mem_a = _register(client, "membera@acme.io", "Member A")
    mem_b = _register(client, "memberb@acme.io", "Member B")

    admin_tok, org_id = admin["access_token"], admin["active_organization_id"]
    tok_a, id_a = mem_a["access_token"], mem_a["user"]["id"]
    tok_b, id_b = mem_b["access_token"], mem_b["user"]["id"]

    # Admin invites both members & they accept
    inv_a = client.post(
        f"/api/organizations/{org_id}/members",
        headers=_headers(admin_tok),
        json={"email": "membera@acme.io", "role": "member"},
    ).json()
    inv_b = client.post(
        f"/api/organizations/{org_id}/members",
        headers=_headers(admin_tok),
        json={"email": "memberb@acme.io", "role": "member"},
    ).json()
    assert client.post("/api/organizations/invitations/accept", headers=_headers(tok_a), json={"token": inv_a["invitation_token"]}).status_code == 200
    assert client.post("/api/organizations/invitations/accept", headers=_headers(tok_b), json={"token": inv_b["invitation_token"]}).status_code == 200

    # Admin uploads 3 documents
    doc_hb = client.post(
        "/api/documents/upload",
        headers=_headers(admin_tok, org_id),
        files={"file": ("Employee_Handbook.pdf", _make_pdf_bytes("Employee handbook leave policy grants 20 paid vacation days."), "application/pdf")},
    ).json()["document"]
    doc_pol = client.post(
        "/api/documents/upload",
        headers=_headers(admin_tok, org_id),
        files={"file": ("Company_Policy.pdf", _make_pdf_bytes("Company policy allows remote work 3 days per week."), "application/pdf")},
    ).json()["document"]
    doc_tech = client.post(
        "/api/documents/upload",
        headers=_headers(admin_tok, org_id),
        files={"file": ("Technical_Docs.pdf", _make_pdf_bytes("Technical deployments run on Kubernetes clusters."), "application/pdf")},
    ).json()["document"]

    # Admin assigns 1 doc per member
    assert client.post(
        f"/api/organizations/{org_id}/assignments",
        headers=_headers(admin_tok),
        json={"user_id": id_a, "document_id": doc_hb["id"]},
    ).status_code == 201
    assert client.post(
        f"/api/organizations/{org_id}/assignments",
        headers=_headers(admin_tok),
        json={"user_id": id_b, "document_id": doc_pol["id"]},
    ).status_code == 201

    # Member A sees ONLY Employee_Handbook.pdf — never Company_Policy or Technical_Docs!
    docs_a = client.get("/api/documents", headers=_headers(tok_a, org_id)).json()
    assert [d["id"] for d in docs_a] == [doc_hb["id"]]

    # Member A RAG query succeeds on assigned document
    rag_a = client.post(
        "/api/chat",
        headers=_headers(tok_a, org_id),
        json={"message": "What is the leave policy vacation days?"},
    )
    assert rag_a.status_code == 200
    assert all(s["document_id"] == doc_hb["id"] for s in rag_a.json()["sources"])

    # Member A attempting to access Member B's document via ANY endpoint MUST get 403!
    assert client.get(f"/api/documents/{doc_pol['id']}/file", headers=_headers(tok_a, org_id)).status_code == 403
    assert client.get(f"/api/documents/{doc_pol['id']}/chunks", headers=_headers(tok_a, org_id)).status_code == 403
    assert client.post(
        "/api/rag/query",
        headers=_headers(tok_a, org_id),
        json={"question": "remote work", "document_ids": [doc_pol["id"]]},
    ).status_code == 403
    assert client.post(
        "/api/chat",
        headers=_headers(tok_a, org_id),
        json={"message": "remote work", "selected_document_id": doc_pol["id"]},
    ).status_code == 403

    # Member A cannot upload, delete, assign, view audit logs, or escalate permissions
    assert client.post(
        "/api/documents/upload",
        headers=_headers(tok_a, org_id),
        files={"file": ("hack.txt", b"unauthorized", "text/plain")},
    ).status_code == 403
    assert client.delete(f"/api/documents/{doc_hb['id']}", headers=_headers(tok_a, org_id)).status_code == 403
    assert client.post(
        f"/api/organizations/{org_id}/assignments",
        headers=_headers(tok_a),
        json={"user_id": id_a, "document_id": doc_pol["id"]},
    ).status_code == 403
    assert client.patch(
        f"/api/organizations/{org_id}/members/{id_a}",
        headers=_headers(tok_a),
        json={"role": "admin"},
    ).status_code == 403
    assert client.get(f"/api/organizations/{org_id}/audit-logs", headers=_headers(tok_a)).status_code == 403

    # Admin adds Technical_Docs.pdf to Member A (multi-document assignment via POST)
    assert client.post(
        f"/api/organizations/{org_id}/assignments",
        headers=_headers(admin_tok),
        json={"user_id": id_a, "document_id": doc_tech["id"]},
    ).status_code == 201
    docs_a_multi = client.get("/api/documents", headers=_headers(tok_a, org_id)).json()
    assert {d["id"] for d in docs_a_multi} == {doc_hb["id"], doc_tech["id"]}

    # Admin atomically replaces Member A's assignment -> ONLY Technical_Docs.pdf via PUT
    assert client.put(
        f"/api/organizations/{org_id}/assignments/{id_a}",
        headers=_headers(admin_tok),
        json={"document_ids": [doc_tech["id"]]},
    ).status_code == 200

    # Member A immediately loses old doc and sees ONLY Technical_Docs.pdf
    docs_a_after = client.get("/api/documents", headers=_headers(tok_a, org_id)).json()
    assert [d["id"] for d in docs_a_after] == [doc_tech["id"]]
    assert client.get(f"/api/documents/{doc_hb['id']}/chunks", headers=_headers(tok_a, org_id)).status_code == 403

    # Audit log recorded the assignment change
    logs = client.get(f"/api/organizations/{org_id}/audit-logs", headers=_headers(admin_tok)).json()
    actions = {l["action"] for l in logs}
    assert "document.assigned" in actions

    # Admin can search ALL 3 org documents globally
    admin_rag = client.post(
        "/api/chat",
        headers=_headers(admin_tok, org_id),
        json={"message": "What does our company policy say about remote work?"},
    )
    assert admin_rag.status_code == 200
    assert any(s["document_id"] == doc_pol["id"] for s in admin_rag.json()["sources"])


def test_user_multiple_organizations_independent_roles(saas_env):
    client, _db = saas_env
    u1 = _register(client, "multi@nexora.io", "Multi User", org="Alpha Admin Org")
    u2 = _register(client, "betaowner@nexora.io", "Beta Owner", org="Beta Member Org")

    # u1 creates a second org Gamma -> unlimited orgs, creator is admin
    gamma = client.post(
        "/api/organizations",
        headers=_headers(u1["access_token"]),
        json={"name": "Gamma Admin Org"},
    )
    assert gamma.status_code == 201
    assert gamma.json()["role"] == "admin"

    # u2 invites u1 to Beta as MEMBER
    inv = client.post(
        f"/api/organizations/{u2['active_organization_id']}/members",
        headers=_headers(u2["access_token"]),
        json={"email": "multi@nexora.io", "role": "member"},
    ).json()
    assert client.post(
        "/api/organizations/invitations/accept",
        headers=_headers(u1["access_token"]),
        json={"token": inv["invitation_token"]},
    ).status_code == 200

    # u1 switches into Beta -> role is member (cannot invite or view members!)
    sw = client.post(
        f"/api/organizations/{u2['active_organization_id']}/switch",
        headers=_headers(u1["access_token"]),
    )
    assert sw.status_code == 200
    assert sw.json()["role"] == "member"
    assert client.get(
        f"/api/organizations/{u2['active_organization_id']}/members",
        headers=_headers(u1["access_token"]),
    ).status_code == 403

    # u1 switches back into Alpha -> role is still admin!
    sw2 = client.post(
        f"/api/organizations/{u1['active_organization_id']}/switch",
        headers=_headers(u1["access_token"]),
    )
    assert sw2.status_code == 200
    assert sw2.json()["role"] == "admin"
    assert client.get(
        f"/api/organizations/{u1['active_organization_id']}/members",
        headers=_headers(u1["access_token"]),
    ).status_code == 200
