"""Comprehensive tests for resumable large-document chunked upload & security isolation."""

from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import get_settings
from app.models.upload_session import UploadSession
from app.services.chunk_upload_service import (
    _session_dir,
    file_validation_service,
    upload_cleanup_service,
)


def _make_pdf_bytes(text: str) -> bytes:
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _register(client, email: str, name: str, org: str | None = None):
    payload = {"email": email, "full_name": name, "password": "StrongPassword!123"}
    if org:
        payload["organization_name"] = org
    r = client.post("/api/auth/register", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def _hdr(token: str, org_id: str | None = None, extra: dict | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"}
    if org_id:
        h["X-Organization-Id"] = org_id
    if extra:
        h.update(extra)
    return h


def test_upload_config_endpoint_returns_backend_limits(client):
    res = client.get("/api/documents/uploads/config")
    assert res.status_code == 200
    data = res.json()
    assert data["max_file_size_mb"] == get_settings().max_upload_size_mb
    assert data["chunk_size_mb"] == get_settings().upload_chunk_size_mb
    assert data["max_concurrent_uploads"] == get_settings().max_concurrent_uploads
    assert ".pdf" in data["allowed_extensions"]


def test_multipart_upload_reassembly_checksum_and_resume(client, db, monkeypatch):
    settings = get_settings()
    # Force tiny 1 KB chunk size so a small real PDF splits across multiple binary parts!
    monkeypatch.setattr(settings, "auth_required", True)
    monkeypatch.setattr(settings, "upload_chunk_size_mb", 1)

    # Create a real multi-part payload > 1 MB (valid PDF header + padded content)
    raw_pdf = _make_pdf_bytes("Nexora resumable multi-part upload verification text.")
    padded = raw_pdf + (b"\n%pad" * 260000)  # ~1.3 MB -> 2 binary parts (1 MB + ~0.3 MB)
    full_sha = hashlib.sha256(padded).hexdigest()

    admin = _register(client, "uploader@acme.io", "Uploader Admin", org="Acme Upload Org")
    tok, org = admin["access_token"], admin["active_organization_id"]

    # Step 1: Init session
    init = client.post(
        "/api/documents/uploads/init",
        headers=_hdr(tok, org),
        json={
            "filename": "Large_Handbook.pdf",
            "file_size_bytes": len(padded),
            "mime_type": "application/pdf",
            "file_sha256": full_sha,
        },
    )
    assert init.status_code == 201, init.text
    sess = init.json()
    sid = sess["session_id"]
    assert sess["total_chunks"] == 2
    assert sess["missing_chunks"] == [0, 1]

    chunk_size = sess["chunk_size_bytes"]
    part0 = padded[:chunk_size]
    part1 = padded[chunk_size:]
    part0_sha = hashlib.sha256(part0).hexdigest()
    part1_sha = hashlib.sha256(part1).hexdigest()

    # Corrupted checksum part MUST be rejected
    bad_part = client.put(
        f"/api/documents/uploads/{sid}/parts/0",
        headers=_hdr(tok, org, {"Content-Type": "application/octet-stream", "X-Chunk-Sha256": "0" * 64}),
        content=part0,
    )
    assert bad_part.status_code == 422

    # Upload part 0
    r0 = client.put(
        f"/api/documents/uploads/{sid}/parts/0",
        headers=_hdr(tok, org, {"Content-Type": "application/octet-stream", "X-Chunk-Sha256": part0_sha}),
        content=part0,
    )
    assert r0.status_code == 200
    assert r0.json()["uploaded_chunks"] == [0]
    assert r0.json()["missing_chunks"] == [1]

    # Idempotent retry of part 0 succeeds
    r0_retry = client.put(
        f"/api/documents/uploads/{sid}/parts/0",
        headers=_hdr(tok, org, {"Content-Type": "application/octet-stream", "X-Chunk-Sha256": part0_sha}),
        content=part0,
    )
    assert r0_retry.status_code == 200

    # Conflicting overwrite of part 0 rejected (409)
    r0_conflict = client.put(
        f"/api/documents/uploads/{sid}/parts/0",
        headers=_hdr(tok, org, {"Content-Type": "application/octet-stream"}),
        content=b"X" * len(part0),
    )
    assert r0_conflict.status_code == 409

    # Finalize before uploading part 1 MUST fail (incomplete upload never enters RAG!)
    premature = client.post(f"/api/documents/uploads/{sid}/finalize", headers=_hdr(tok, org))
    assert premature.status_code == 422
    assert "incomplete" in premature.json()["error"]["message"].lower()

    # Resume: check status tells frontend ONLY part 1 is missing
    st = client.get(f"/api/documents/uploads/{sid}", headers=_hdr(tok, org)).json()
    assert st["missing_chunks"] == [1]

    # Upload part 1
    r1 = client.put(
        f"/api/documents/uploads/{sid}/parts/1",
        headers=_hdr(tok, org, {"Content-Type": "application/octet-stream", "X-Chunk-Sha256": part1_sha}),
        content=part1,
    )
    assert r1.status_code == 200
    assert r1.json()["missing_chunks"] == []

    # Finalize -> assembles, verifies checksum & magic bytes, cleans temp part dir, creates 1 job
    fin = client.post(f"/api/documents/uploads/{sid}/finalize", headers=_hdr(tok, org))
    assert fin.status_code == 202, fin.text
    fin_data = fin.json()
    assert fin_data["session"]["status"] == "completed"
    assert fin_data["job"] is not None
    assert not _session_dir(sid).exists()


def test_cross_tenant_upload_isolation_and_member_rbac(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_required", True)

    alpha = _register(client, "a@alpha.io", "Alpha Admin", org="Alpha")
    beta = _register(client, "b@beta.io", "Beta Admin", org="Beta")
    mem = _register(client, "m@alpha.io", "Alpha Member")

    inv = client.post(
        f"/api/organizations/{alpha['active_organization_id']}/members",
        headers=_hdr(alpha["access_token"]),
        json={"email": "m@alpha.io", "role": "member"},
    ).json()
    assert client.post(
        "/api/organizations/invitations/accept",
        headers=_hdr(mem["access_token"]),
        json={"token": inv["invitation_token"]},
    ).status_code == 200

    # Member without document.upload MUST get 403
    denied = client.post(
        "/api/documents/uploads/init",
        headers=_hdr(mem["access_token"], alpha["active_organization_id"]),
        json={"filename": "secret.pdf", "file_size_bytes": 100},
    )
    assert denied.status_code == 403

    # Alpha starts an upload session
    init = client.post(
        "/api/documents/uploads/init",
        headers=_hdr(alpha["access_token"], alpha["active_organization_id"]),
        json={"filename": "Alpha_File.txt", "file_size_bytes": 50, "mime_type": "text/plain"},
    )
    assert init.status_code == 201
    sid = init.json()["session_id"]

    # Beta CANNOT inspect, upload part, finalize, or cancel Alpha's upload session
    assert client.get(
        f"/api/documents/uploads/{sid}",
        headers=_hdr(beta["access_token"], beta["active_organization_id"]),
    ).status_code == 404
    assert client.put(
        f"/api/documents/uploads/{sid}/parts/0",
        headers=_hdr(beta["access_token"], beta["active_organization_id"]),
        content=b"a" * 50,
    ).status_code == 404
    assert client.post(
        f"/api/documents/uploads/{sid}/finalize",
        headers=_hdr(beta["access_token"], beta["active_organization_id"]),
    ).status_code == 404
    assert client.delete(
        f"/api/documents/uploads/{sid}",
        headers=_hdr(beta["access_token"], beta["active_organization_id"]),
    ).status_code == 404


def test_corrupted_pdf_magic_oversize_and_cleanup(client, db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_required", True)
    monkeypatch.setattr(settings, "max_upload_size_mb", 1)

    admin = _register(client, "ops@acme.io", "Ops Admin", org="Ops Org")
    tok, org = admin["access_token"], admin["active_organization_id"]

    # Oversize rejected
    big = client.post(
        "/api/documents/uploads/init",
        headers=_hdr(tok, org),
        json={"filename": "huge.pdf", "file_size_bytes": 2 * 1024 * 1024, "mime_type": "application/pdf"},
    )
    assert big.status_code == 422

    # Fake PDF (missing %PDF- magic header) rejected at finalize
    fake_data = b"NOT_A_REAL_PDF_CONTENT_AT_ALL"
    init = client.post(
        "/api/documents/uploads/init",
        headers=_hdr(tok, org),
        json={"filename": "fake.pdf", "file_size_bytes": len(fake_data), "mime_type": "application/pdf"},
    ).json()
    sid = init["session_id"]
    client.put(
        f"/api/documents/uploads/{sid}/parts/0",
        headers=_hdr(tok, org, {"Content-Type": "application/octet-stream"}),
        content=fake_data,
    )
    fin = client.post(f"/api/documents/uploads/{sid}/finalize", headers=_hdr(tok, org))
    assert fin.status_code == 422
    assert "pdf" in fin.json()["error"]["message"].lower()

    # Expired session cleanup removes temp part folder
    exp_init = client.post(
        "/api/documents/uploads/init",
        headers=_hdr(tok, org),
        json={"filename": "abandoned.txt", "file_size_bytes": 10, "mime_type": "text/plain"},
    ).json()
    exp_sid = exp_init["session_id"]
    sess_row = db.get(UploadSession, exp_sid)
    sess_row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.add(sess_row)
    db.commit()
    res = upload_cleanup_service.cleanup_expired_sessions(db)
    assert res["cleaned_sessions"] >= 1
    assert not _session_dir(exp_sid).exists()


def test_docx_zip_slip_traversal_rejected(tmp_path):
    bad_docx = tmp_path / "evil.docx"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../../evil.sh", "echo hacked")
    bad_docx.write_bytes(buf.getvalue())
    with pytest.raises(Exception) as exc:
        file_validation_service.validate_assembled_file(bad_docx, "docx")
    assert "unsafe" in str(exc.value).lower()
