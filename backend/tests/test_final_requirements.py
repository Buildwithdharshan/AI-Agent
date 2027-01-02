"""Tests for Nexora AI final requirements:
1. Standard member features enabled automatically; document management strictly admin-only.
2. Strict member document-only restriction across BOTH RAG and LLM pipelines (0 LLM calls on denied queries).
3. Strict private chat history per user & org with ZERO admin override.
4. General QA & normal tools remain fully accessible to members.
"""

from __future__ import annotations

import math

import pytest

from app.core.config import get_settings
from app.core.permissions import (
    PERM_CALCULATOR_USE,
    PERM_DOCUMENT_EDIT,
    PERM_DOCUMENT_UPLOAD,
    PERM_RAG_SEARCH_ASSIGNED,
    PERM_TASK_MANAGE,
    ROLE_MEMBER,
    effective_permissions,
    sanitize_permissions,
)
from app.orchestrator.orchestrator import (
    MEMBER_ACCESS_DENIED_MESSAGE,
    MEMBER_NO_ASSIGNED_DOC_MESSAGE,
)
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


def _create_member(client, admin_tok: str, org_id: str, email: str, name: str) -> tuple[str, str]:
    res = client.post(
        f"/api/organizations/{org_id}/members/create",
        headers=_hdr(admin_tok),
        json={"full_name": name, "email": email, "role": "member"},
    )
    assert res.status_code == 201, res.text
    data = res.json()
    temp_pw = data["temporary_password"]
    login = client.post("/api/auth/login", json={"email": email, "password": temp_pw})
    assert login.status_code == 200, login.text
    tok = login.json()["access_token"]
    # Change temporary password so member is fully active
    ch = client.post(
        "/api/auth/change-password",
        headers=_hdr(tok),
        json={"current_password": temp_pw, "new_password": "MemberStrong!Pass9"},
    )
    assert ch.status_code == 200, ch.text
    return tok, data["user_id"]


def test_member_permissions_always_standard_and_doc_mgmt_admin_only():
    # Even if caller tries to pass upload/edit or omit task/calculator, members get exact standard set
    sanitized = sanitize_permissions(ROLE_MEMBER, [PERM_DOCUMENT_UPLOAD, PERM_DOCUMENT_EDIT])
    assert set(sanitized) == {PERM_CALCULATOR_USE, PERM_RAG_SEARCH_ASSIGNED, PERM_TASK_MANAGE}
    assert PERM_DOCUMENT_UPLOAD not in sanitized
    assert PERM_DOCUMENT_EDIT not in sanitized

    # Even stale DB rows cannot grant document management to members
    eff = effective_permissions(ROLE_MEMBER, [PERM_DOCUMENT_UPLOAD, PERM_DOCUMENT_EDIT])
    assert set(eff) == {PERM_CALCULATOR_USE, PERM_RAG_SEARCH_ASSIGNED, PERM_TASK_MANAGE}


def test_member_normal_features_enabled_and_document_mgmt_blocked(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)
    admin = _register(client, "admin@normal.io", "Admin", org="Normal Org")
    a_tok, org_id = admin["access_token"], admin["active_organization_id"]
    m_tok, m_id = _create_member(client, a_tok, org_id, "m@normal.io", "Member Normal")

    # Member can use Tasks immediately without admin enabling permissions
    t = client.post("/api/tasks", headers=_hdr(m_tok, org_id), json={"title": "Buy groceries"})
    assert t.status_code == 201, t.text
    assert len(client.get("/api/tasks", headers=_hdr(m_tok, org_id)).json()["tasks"]) == 1

    # Member can use Calculator MCP tool immediately
    calc = client.post(
        "/api/tools/execute",
        headers=_hdr(m_tok, org_id),
        json={"tool_name": "calculator", "arguments": {"expression": "25 * 30"}},
    )
    assert calc.status_code == 200, calc.text
    assert calc.json()["success"] is True

    # Member CANNOT upload documents (legacy, async, or chunked init)
    assert client.post(
        "/api/documents/upload",
        headers=_hdr(m_tok, org_id),
        files={"file": ("no.txt", b"denied", "text/plain")},
    ).status_code == 403
    assert client.post(
        "/api/documents/upload/async",
        headers=_hdr(m_tok, org_id),
        files={"file": ("no.txt", b"denied", "text/plain")},
    ).status_code == 403
    assert client.post(
        "/api/documents/uploads/init",
        headers=_hdr(m_tok, org_id),
        json={"filename": "no.pdf", "file_size_bytes": 100},
    ).status_code == 403

    # Member CANNOT list all org documents via MCP tool
    assert client.post(
        "/api/tools/execute",
        headers=_hdr(m_tok, org_id),
        json={"tool_name": "document_management", "arguments": {"action": "list"}},
    ).status_code == 403


def test_strict_member_document_only_restriction_llm_and_rag(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)
    llm_calls: list[str] = []

    def fake_embed_texts(texts, *, batch_size=16, progress_cb=None):
        res = [_hashed_vec(t) for t in texts]
        if progress_cb:
            progress_cb(len(texts), len(texts))
        return res

    async def fake_llm_chat(messages, temperature=None, json_format=False, strip_thinking=True):
        last = messages[-1]["content"] if messages else ""
        llm_calls.append(last)
        if "machine learning" in last.lower():
            return "Machine learning is a subset of AI that learns patterns from data."
        return "According to Employee Handbook.pdf [Source 1], employees get 20 paid leave days."

    monkeypatch.setattr(embedding_service, "embed_texts", fake_embed_texts)
    monkeypatch.setattr(embedding_service, "embed_query", _hashed_vec)
    monkeypatch.setattr(llm_service, "chat", fake_llm_chat)

    admin = _register(client, "owner@strict.io", "Strict Admin", org="Strict Org")
    a_tok, org_id = admin["access_token"], admin["active_organization_id"]
    m_tok, m_id = _create_member(client, a_tok, org_id, "membera@strict.io", "Member A")
    u_tok, _u_id = _create_member(client, a_tok, org_id, "unassigned@strict.io", "Unassigned Member")

    doc_hb = client.post(
        "/api/documents/upload",
        headers=_hdr(a_tok, org_id),
        files={"file": ("Employee Handbook.pdf", _make_pdf_bytes("Employee Handbook leave policy grants 20 paid leave days."), "application/pdf")},
    ).json()["document"]
    doc_pol = client.post(
        "/api/documents/upload",
        headers=_hdr(a_tok, org_id),
        files={"file": ("Company Policy.pdf", _make_pdf_bytes("Company Policy states attendance must be logged by 9 AM."), "application/pdf")},
    ).json()["document"]

    # Assign ONLY Employee Handbook.pdf to Member A
    assert client.post(
        f"/api/organizations/{org_id}/assignments",
        headers=_hdr(a_tok),
        json={"user_id": m_id, "document_id": doc_hb["id"]},
    ).status_code == 201

    # 1. Assigned doc question succeeds and returns ONLY Employee Handbook chunks
    llm_calls.clear()
    ok_res = client.post(
        "/api/chat",
        headers=_hdr(m_tok, org_id),
        json={"message": "What is the leave policy in my document?"},
    )
    assert ok_res.status_code == 200, ok_res.text
    assert all(s["document_id"] == doc_hb["id"] for s in ok_res.json()["sources"])

    # 2. Asking about Company Policy (another org doc) -> DENIED with ZERO LLM calls & no leaked filename!
    llm_calls.clear()
    denied_doc = client.post(
        "/api/chat",
        headers=_hdr(m_tok, org_id),
        json={"message": "What does the Company Policy document say about attendance?"},
    )
    assert denied_doc.status_code == 200
    assert denied_doc.json()["response"] == MEMBER_ACCESS_DENIED_MESSAGE
    assert denied_doc.json()["sources"] == []
    assert llm_calls == [], f"LLM must NOT be called for unauthorized doc request, got: {llm_calls}"

    # 3. Asking to search/compare ALL company documents -> DENIED with ZERO LLM calls!
    llm_calls.clear()
    denied_all = client.post(
        "/api/chat",
        headers=_hdr(m_tok, org_id),
        json={"message": "Search all company documents and compare them."},
    )
    assert denied_all.status_code == 200
    assert denied_all.json()["response"] == MEMBER_ACCESS_DENIED_MESSAGE
    assert llm_calls == []

    # 4. Asking about another organization's policy -> DENIED with ZERO LLM calls!
    llm_calls.clear()
    denied_org = client.post(
        "/api/chat",
        headers=_hdr(m_tok, org_id),
        json={"message": "What does the other organization's policy say?"},
    )
    assert denied_org.status_code == 200
    assert denied_org.json()["response"] == MEMBER_ACCESS_DENIED_MESSAGE
    assert llm_calls == []

    # 5. Direct /api/rag/query mentioning unauthorized doc name -> 403
    assert client.post(
        "/api/rag/query",
        headers=_hdr(m_tok, org_id),
        json={"question": "What does Company Policy say about attendance?"},
    ).status_code == 403

    # 6. Direct /api/rag/chat targeting another doc ID -> 403
    assert client.post(
        "/api/rag/chat",
        headers=_hdr(m_tok, org_id),
        json={"message": "attendance", "selected_document_id": doc_pol["id"]},
    ).status_code == 403

    # 7. Unassigned member in RAG mode -> exact no-assigned message with ZERO LLM calls!
    llm_calls.clear()
    unassigned_res = client.post(
        "/api/chat",
        headers=_hdr(u_tok, org_id),
        json={"message": "What is the leave policy?", "chat_type": "rag"},
    )
    assert unassigned_res.status_code == 200
    assert unassigned_res.json()["response"] == MEMBER_NO_ASSIGNED_DOC_MESSAGE
    assert llm_calls == []

    # 8. Legitimate GENERAL_QA still routes cleanly to Qwen!
    llm_calls.clear()
    gen_res = client.post(
        "/api/chat",
        headers=_hdr(m_tok, org_id),
        json={"message": "What is machine learning?"},
    )
    assert gen_res.status_code == 200
    assert "machine learning" in gen_res.json()["response"].lower()
    assert len(llm_calls) == 1

    # 9. Admin CAN still search across Company Policy normally
    admin_res = client.post(
        "/api/chat",
        headers=_hdr(a_tok, org_id),
        json={"message": "What does the Company Policy document say about attendance?"},
    )
    assert admin_res.status_code == 200
    assert any(s["document_id"] == doc_pol["id"] for s in admin_res.json()["sources"])


def test_strict_private_chat_history_no_admin_override(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)

    async def fake_llm_chat(messages, temperature=None, json_format=False, strip_thinking=True):
        return "Private reply."

    monkeypatch.setattr(llm_service, "chat", fake_llm_chat)

    # Org Alpha: Admin A, Member A, Member B; Org Beta: Admin B
    alpha_admin = _register(client, "admina@alpha.io", "Admin A", org="Org Alpha")
    beta_admin = _register(client, "adminb@beta.io", "Admin B", org="Org Beta")

    tok_aa, org_alpha = alpha_admin["access_token"], alpha_admin["active_organization_id"]
    tok_ab, org_beta = beta_admin["access_token"], beta_admin["active_organization_id"]
    tok_ma, _ = _create_member(client, tok_aa, org_alpha, "mema@alpha.io", "Member A")
    tok_mb, _ = _create_member(client, tok_aa, org_alpha, "memb@alpha.io", "Member B")

    # Each user creates their own private conversation
    c_aa = client.post("/api/chat", headers=_hdr(tok_aa, org_alpha), json={"message": "Admin A secret question"}).json()["conversation_id"]
    c_ma = client.post("/api/chat", headers=_hdr(tok_ma, org_alpha), json={"message": "Member A secret question"}).json()["conversation_id"]
    c_mb = client.post("/api/chat", headers=_hdr(tok_mb, org_alpha), json={"message": "Member B secret question"}).json()["conversation_id"]
    c_ab = client.post("/api/chat", headers=_hdr(tok_ab, org_beta), json={"message": "Admin B secret question"}).json()["conversation_id"]

    # Listing: EVERY user sees strictly ONLY their own conversation!
    assert [c["id"] for c in client.get("/api/conversations", headers=_hdr(tok_aa, org_alpha)).json()] == [c_aa]
    assert [c["id"] for c in client.get("/api/conversations", headers=_hdr(tok_ma, org_alpha)).json()] == [c_ma]
    assert [c["id"] for c in client.get("/api/conversations", headers=_hdr(tok_mb, org_alpha)).json()] == [c_mb]
    assert [c["id"] for c in client.get("/api/conversations", headers=_hdr(tok_ab, org_beta)).json()] == [c_ab]

    # NO ADMIN OVERRIDE: Admin A CANNOT read, rename, delete, or post to Member A's or Member B's chats!
    for forbidden_id in (c_ma, c_mb, c_ab):
        assert client.get(f"/api/conversations/{forbidden_id}", headers=_hdr(tok_aa, org_alpha)).status_code == 404
        assert client.patch(f"/api/conversations/{forbidden_id}", headers=_hdr(tok_aa, org_alpha), json={"title": "Snooped"}).status_code == 404
        assert client.delete(f"/api/conversations/{forbidden_id}", headers=_hdr(tok_aa, org_alpha)).status_code == 404
        assert client.post("/api/chat", headers=_hdr(tok_aa, org_alpha), json={"conversation_id": forbidden_id, "message": "Injected"}).status_code == 404
        # Also blocked on dedicated /api/rag/conversations* endpoints!
        assert client.get(f"/api/rag/conversations/{forbidden_id}", headers=_hdr(tok_aa, org_alpha)).status_code == 404
        assert client.patch(f"/api/rag/conversations/{forbidden_id}", headers=_hdr(tok_aa, org_alpha), json={"title": "Snooped"}).status_code == 404
        assert client.delete(f"/api/rag/conversations/{forbidden_id}", headers=_hdr(tok_aa, org_alpha)).status_code == 404

    # Member A CANNOT read/modify/delete Member B's or Admin A's or Admin B's chats
    for forbidden_id in (c_aa, c_mb, c_ab):
        assert client.get(f"/api/conversations/{forbidden_id}", headers=_hdr(tok_ma, org_alpha)).status_code == 404
        assert client.patch(f"/api/conversations/{forbidden_id}", headers=_hdr(tok_ma, org_alpha), json={"title": "Snooped"}).status_code == 404
        assert client.delete(f"/api/conversations/{forbidden_id}", headers=_hdr(tok_ma, org_alpha)).status_code == 404

    # Admin A can still read their own RAG conversation list cleanly (empty since general chat)
    assert client.get("/api/rag/conversations", headers=_hdr(tok_aa, org_alpha)).json() == []
