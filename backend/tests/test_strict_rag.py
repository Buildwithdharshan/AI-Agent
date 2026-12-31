from __future__ import annotations

import math

import pytest

from app.models.document import Document, DocumentChunk, DocumentVersion
from app.services.embedding_service import embedding_service
from app.services.llm_service import llm_service
from app.services.rag_service import (
    DOCUMENT_NOT_INDEXED_MESSAGE,
    NO_CONTEXT_MESSAGE,
    rag_service,
)


def _hashed_vec(text: str, dim: int = 384) -> list[float]:
    vec = [0.0] * dim
    for word in text.lower().split():
        clean = "".join(ch for ch in word if ch.isalnum())
        if not clean:
            continue
        idx = hash(clean) % dim
        vec[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


@pytest.fixture()
def stub_rag(monkeypatch):
    llm_calls = []

    def fake_embed_texts(texts, *, batch_size=16, progress_cb=None):
        res = [_hashed_vec(t) for t in texts]
        if progress_cb:
            progress_cb(len(texts), len(texts))
        return res

    def fake_embed_query(q):
        return _hashed_vec(q)

    async def fake_llm_chat(messages, temperature=None, json_format=False, strip_thinking=True):
        llm_calls.append(messages)
        return "According to Version 1 [Source 1], strings in .NET are immutable and cannot be modified after creation."

    monkeypatch.setattr(embedding_service, "embed_texts", fake_embed_texts)
    monkeypatch.setattr(embedding_service, "embed_query", fake_embed_query)
    monkeypatch.setattr(llm_service, "chat", fake_llm_chat)
    return llm_calls


def test_strict_rag_selected_doc_forces_rag_even_for_what_is_question(client, db, stub_rag):
    doc, _ = rag_service.ingest_document(
        db,
        "NET_Interview_QA.txt",
        b"9. What is string immutability?\nIn .NET, string immutability means a string object cannot be modified once created.",
    )

    # Even if caller passes chat_type="general", selecting a document MUST enforce strict RAG!
    res = client.post(
        "/api/chat",
        json={
            "message": "9. What is string immutability?",
            "chat_type": "general",
            "selected_document_id": doc.id,
            "selected_version_id": "latest",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "rag"
    assert data["metadata"].get("rag_status") == "answered_from_document"
    assert len(data["sources"]) >= 1
    assert data["sources"][0]["document_id"] == doc.id
    assert len(stub_rag) == 1
    # Verify document context was actually passed to the LLM
    assert "<document_data>" in stub_rag[0][-1]["content"]
    assert "immutability" in stub_rag[0][-1]["content"].lower()


def test_strict_rag_no_match_never_calls_llm(client, db, stub_rag):
    doc, _ = rag_service.ingest_document(
        db,
        "NET_Interview_QA.txt",
        b"String immutability means strings cannot be modified after creation in C#.",
    )

    res = client.post(
        "/api/chat",
        json={
            "message": "What is the annual leave policy for employees?",
            "chat_type": "rag",
            "selected_document_id": doc.id,
            "selected_version_id": "latest",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "rag"
    assert data["metadata"].get("rag_status") == "insufficient_evidence"
    assert data["response"] == NO_CONTEXT_MESSAGE
    assert data["sources"] == []
    assert len(stub_rag) == 0  # LLM MUST NOT be called when retrieval returns nothing!


def test_strict_rag_does_not_leak_from_other_document(client, db, stub_rag):
    doc_net, _ = rag_service.ingest_document(
        db,
        "NET_Guide.txt",
        b"String immutability means strings cannot be modified in .NET.",
    )
    doc_hr, _ = rag_service.ingest_document(
        db,
        "HR_Policy.txt",
        b"Annual leave entitlement is 18 paid vacation days per calendar year.",
    )

    # Asking HR question while NET_Guide is selected MUST NOT retrieve HR_Policy!
    res = client.post(
        "/api/chat",
        json={
            "message": "What is the annual leave entitlement vacation days?",
            "selected_document_id": doc_net.id,
            "selected_version_id": "latest",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "rag"
    assert data["response"] == NO_CONTEXT_MESSAGE
    assert data["sources"] == []
    assert len(stub_rag) == 0

    # Asking HR question while HR_Policy is selected DOES retrieve ONLY HR_Policy
    res2 = client.post(
        "/api/chat",
        json={
            "message": "What is the annual leave entitlement vacation days?",
            "selected_document_id": doc_hr.id,
            "selected_version_id": "latest",
        },
    )
    assert res2.status_code == 200
    d2 = res2.json()
    assert d2["intent"] == "rag"
    assert all(s["document_id"] == doc_hr.id for s in d2["sources"])


def test_strict_rag_unindexed_document_reports_cleanly(client, db, stub_rag):
    # Document exists with a version, but 0 indexed chunks / embeddings
    doc = Document(
        filename="broken.pdf",
        stored_filename="broken_test.pdf",
        file_type="pdf",
        file_size_bytes=123,
        status="failed",
    )
    db.add(doc)
    db.flush()
    ver = DocumentVersion(
        document_id=doc.id,
        version_number=1,
        original_filename="broken.pdf",
        stored_filename="broken_test_v1.pdf",
        file_type="pdf",
        file_size_bytes=123,
        file_hash="abc123",
        processing_status="failed",
        chunk_count=0,
    )
    db.add(ver)
    db.flush()
    doc.latest_version_id = ver.id
    db.commit()

    res = client.post(
        "/api/chat",
        json={
            "message": "Summarize this document",
            "selected_document_id": doc.id,
            "selected_version_id": ver.id,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["intent"] == "rag"
    assert data["metadata"].get("rag_status") == "document_not_indexed"
    assert data["response"] == DOCUMENT_NOT_INDEXED_MESSAGE
    assert len(stub_rag) == 0


def test_strict_rag_rejects_mismatched_version_id(client, db, stub_rag):
    doc1, _ = rag_service.ingest_document(db, "DocA.txt", b"Alpha unique topic facts.")
    doc2, _ = rag_service.ingest_document(db, "DocB.txt", b"Beta unique topic facts.")

    # Passing DocB's version_id while DocA is selected MUST return no results and NOT leak DocB
    srcs, _, _ = rag_service.retrieve(
        db,
        "Beta unique topic facts",
        document_ids=[doc1.id],
        version_id=doc2.latest_version_id,
    )
    assert srcs == []


def test_strict_rag_version_v1_vs_v2_isolation(client, db, stub_rag):
    doc, _ = rag_service.ingest_document(
        db, "Policy.txt", b"Normal working hours are 9 AM to 6 PM."
    )
    v1_id = doc.latest_version_id
    rag_service.ingest_document(
        db,
        "Policy_v2.txt",
        b"Normal working hours are 9:30 AM to 6 PM.",
        upload_mode="new_version",
        target_document_id=doc.id,
    )
    v2_id = doc.latest_version_id
    assert v1_id != v2_id

    s1, t1, _ = rag_service.retrieve(db, "working hours", document_ids=[doc.id], version_id=v1_id)
    assert s1 and all(s.version_id == v1_id for s in s1)
    assert any("9 AM" in txt for txt in t1)
    assert not any("9:30 AM" in txt for txt in t1)

    s2, t2, _ = rag_service.retrieve(db, "working hours", document_ids=[doc.id], version_id=v2_id)
    assert s2 and all(s.version_id == v2_id for s in s2)
    assert any("9:30 AM" in txt for txt in t2)


def test_deselecting_document_returns_to_normal_chat(client, db, stub_rag):
    doc, _ = rag_service.ingest_document(db, "Notes.txt", b"Alpha project details.")
    # First turn WITH selected document -> strict RAG
    r1 = client.post(
        "/api/chat",
        json={
            "message": "Alpha project details",
            "chat_type": "rag",
            "selected_document_id": doc.id,
            "selected_version_id": "latest",
        },
    )
    conv_id = r1.json()["conversation_id"]
    assert r1.json()["intent"] == "rag"

    # Second turn DESELECTING document -> general chat works normally!
    r2 = client.post(
        "/api/chat",
        json={
            "conversation_id": conv_id,
            "message": "Calculate 6 * 7",
            "chat_type": "general",
            "selected_document_id": None,
            "document_ids": None,
        },
    )
    assert r2.status_code == 200
    assert r2.json()["intent"] == "calculator"
    assert "42" in r2.json()["response"]
