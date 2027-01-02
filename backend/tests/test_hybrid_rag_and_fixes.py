"""Tests for upload stage persistence, admin-only org creation, hybrid Dense+Sparse RRF RAG, God Mode & diagnostics."""

from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.document import Document, DocumentChunk, DocumentProcessingJob, DocumentVersion, Embedding
from app.services.embedding_service import embedding_service
from app.services.global_retriever import global_document_retriever
from app.services.ingestion_service import _initial_stages, _update_job_stage
from app.services.rate_limit_service import rate_limit_service


def _hash_vec(text: str, dim: int = 384) -> list[float]:
    vec = [0.0] * dim
    for w in (text or "").lower().split():
        clean = "".join(ch for ch in w if ch.isalnum())
        if len(clean) >= 2:
            vec[hash(clean) % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


@pytest.fixture()
def auth_client(client: TestClient, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()
    rate_limit_service.reset()
    yield client
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    get_settings.cache_clear()
    rate_limit_service.reset()


def _register(client: TestClient, email: str, name: str, org: str) -> dict:
    r = client.post(
        "/api/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword!123", "organization_name": org},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _hdr(auth: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth['access_token']}", "X-Organization-Id": auth["active_organization_id"]}


def test_upload_stage_json_persists_all_preceding_stages(db: Session):
    job = DocumentProcessingJob(
        filename="sample.pdf",
        status="uploading",
        stage="uploading",
        progress_percent=5,
        stages_json=_initial_stages(),
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    _update_job_stage(db, job, "embedding", 68, "Generating search representations (1/4)...")

    # Re-query fresh from DB to verify JSON mutation was actually persisted (not only in memory)
    db.expire_all()
    reloaded = db.get(DocumentProcessingJob, job.id)
    assert reloaded is not None
    status_by_key = {st["key"]: st["status"] for st in reloaded.stages_json}
    for done_key in ("uploading", "validating", "extracting", "cleaning", "structuring", "chunking"):
        assert status_by_key[done_key] == "completed", f"{done_key} should be completed, got {status_by_key[done_key]}"
    assert status_by_key["embedding"] == "in_progress"
    assert status_by_key["storing"] == "pending"
    assert status_by_key["completed"] == "pending"


def test_only_admin_can_create_another_organization(auth_client: TestClient):
    admin = _register(auth_client, "org_admin_only@nexora.test", "Admin", "First Org")
    org_id = admin["active_organization_id"]

    # Admin creates a member inside First Org
    m_create = auth_client.post(
        f"/api/organizations/{org_id}/members/create",
        headers=_hdr(admin),
        json={"full_name": "Regular Member", "email": "reg_mem@nexora.test", "role": "member", "temporary_password": "TempPassword!123"},
    )
    assert m_create.status_code == 201, m_create.text
    m_login = auth_client.post("/api/auth/login", json={"email": "reg_mem@nexora.test", "password": "TempPassword!123"}).json()
    m_hdr = {"Authorization": f"Bearer {m_login['access_token']}", "X-Organization-Id": org_id}

    # Member MUST NOT be able to create another organization
    denied = auth_client.post("/api/organizations", headers=m_hdr, json={"name": "Unauthorized Member Org"})
    assert denied.status_code == 403, denied.text

    # Admin CAN create another organization
    allowed = auth_client.post("/api/organizations", headers=_hdr(admin), json={"name": "Admin Second Org"})
    assert allowed.status_code == 201, allowed.text


def test_hybrid_rrf_god_mode_and_tenant_isolation(db: Session, monkeypatch):
    monkeypatch.setattr(embedding_service, "embed_query", lambda q: _hash_vec(q))

    def _seed_doc(org_id: str, name: str, chunks_text: list[str]) -> Document:
        doc = Document(
            organization_id=org_id,
            filename=name,
            document_name=name,
            stored_filename=f"{org_id}_{name}",
            file_type="txt",
            file_size_bytes=500,
            sha256=(org_id + name)[:64].ljust(64, "0"),
            status="completed",
            latest_version_number=1,
            chunk_count=len(chunks_text),
        )
        db.add(doc)
        db.flush()
        ver = DocumentVersion(
            organization_id=org_id,
            document_id=doc.id,
            version_number=1,
            original_filename=name,
            stored_filename=f"{org_id}_{name}",
            file_type="txt",
            file_size_bytes=500,
            file_hash=doc.sha256,
            processing_status="completed",
        )
        db.add(ver)
        db.flush()
        doc.latest_version_id = ver.id
        for idx, txt in enumerate(chunks_text):
            ch = DocumentChunk(
                organization_id=org_id,
                document_id=doc.id,
                version_id=ver.id,
                chunk_index=idx,
                content=txt,
                page_number=idx + 1,
            )
            db.add(ch)
            db.flush()
            db.add(Embedding(chunk_id=ch.id, model_name=embedding_service.model_name, dimension=384, vector=_hash_vec(txt)))
        db.commit()
        return doc

    doc_a = _seed_doc(
        "org-alpha",
        "ProjectSpec.txt",
        [
            "Project PRJ-9042 implements hybrid dense and sparse retrieval with RRF fusion.",
            "Budget approval requires CFO sign-off for amounts exceeding 50000 USD.",
        ],
    )
    _seed_doc(
        "org-beta",
        "OtherOrgSecret.txt",
        ["Project PRJ-9042 secret data belonging strictly to org-beta MUST NEVER leak."],
    )

    # Exact identifier match + RRF fusion in org-alpha
    res = global_document_retriever.retrieve_global(
        db,
        question="What does PRJ-9042 implement?",
        organization_id="org-alpha",
        god_mode=False,
    )
    assert res.status == "ok"
    assert res.retrieval_mode == "hybrid_rrf"
    assert res.sparse_count >= 1
    assert all(s.filename == "ProjectSpec.txt" for s in res.sources)
    assert all("org-beta" not in t for t in res.chunk_texts)
    assert res.chunk_ranks and res.chunk_ranks[0]["rrf_score"] > 0

    # God Mode uses deeper retrieval mode while strictly enforcing tenant & document_ids filters
    gm = global_document_retriever.retrieve_global(
        db,
        question="Summarize PRJ-9042 and budget approval rules.",
        organization_id="org-alpha",
        document_ids=[doc_a.id],
        god_mode=True,
    )
    assert gm.god_mode is True
    assert gm.retrieval_mode == "god_mode_hybrid_rrf"
    assert all(s.document_id == doc_a.id for s in gm.sources)


def test_rag_diagnostics_admin_only_and_embedding_verify(auth_client: TestClient, monkeypatch):
    monkeypatch.setattr(embedding_service, "embed_query", lambda q: [0.0] * 383 + [1.0])
    admin = _register(auth_client, "rag_diag_admin@nexora.test", "Diag Admin", "Diag Org")
    org_id = admin["active_organization_id"]
    auth_client.post(
        f"/api/organizations/{org_id}/members/create",
        headers=_hdr(admin),
        json={"full_name": "Member", "email": "rag_diag_mem@nexora.test", "role": "member", "temporary_password": "TempPassword!123"},
    )
    m_login = auth_client.post("/api/auth/login", json={"email": "rag_diag_mem@nexora.test", "password": "TempPassword!123"}).json()
    m_hdr = {"Authorization": f"Bearer {m_login['access_token']}", "X-Organization-Id": org_id}

    assert auth_client.get("/api/diagnostics/rag", headers=m_hdr).status_code == 403
    rep = auth_client.get("/api/diagnostics/rag", headers=_hdr(admin))
    assert rep.status_code == 200, rep.text
    body = rep.json()
    assert body["embedding"]["actual_dimension"] == 384
    assert body["embedding"]["compatible"] is True
    assert body["config"]["hybrid_enabled"] is True
    assert body["config"]["rrf_k"] == 60
