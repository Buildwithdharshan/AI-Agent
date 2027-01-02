"""Modular Large-Document Resumable Chunked Upload Services for Nexora AI.

Clearly separates:
A. Network Binary Upload Chunking (`UploadSessionService`, `ChunkUploadService`, `FileAssemblyService`)
B. Logical RAG Text Chunking (`DocumentIngestionService` / `ingestion_service.py`)

Only a fully reassembled, checksum-verified, signature-validated original file enters
RAG ingestion as ONE logical Document record.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import shutil
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, ValidationAppError
from app.models.document import DocumentProcessingJob
from app.models.upload_session import UploadSession
from app.services.document_processor import ALLOWED_EXTENSIONS, sanitize_filename

logger = logging.getLogger(__name__)

_STREAM_BUFFER_BYTES = 1024 * 1024  # 1 MB streaming buffer (constant low memory usage)

_ALLOWED_MIME_PREFIXES = {
    "pdf": ("application/pdf", "application/octet-stream"),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    ),
    "txt": ("text/plain", "application/octet-stream"),
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _chunks_root() -> Path:
    d = get_settings().upload_path / "_chunks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _session_dir(session_id: str) -> Path:
    # Strict UUID/alphanumeric guard to eliminate any path traversal risk
    safe_id = "".join(ch for ch in session_id if ch.isalnum() or ch == "-")
    if not safe_id or safe_id != session_id:
        raise ValidationAppError("Invalid upload session identifier.", code="invalid_session_id")
    root = _chunks_root().resolve()
    target = (root / safe_id).resolve()
    if root not in target.parents:
        raise ValidationAppError("Invalid upload session path.", code="invalid_session_path")
    return target


def _part_path(session_id: str, chunk_index: int) -> Path:
    return _session_dir(session_id) / f"part_{chunk_index:06d}"


def _serialize_session(sess: UploadSession) -> dict[str, Any]:
    """Return safe public metadata — NEVER exposes temporary filesystem paths."""
    uploaded_map = sess.uploaded_chunks_json or {}
    uploaded_indexes = sorted(int(k) for k in uploaded_map.keys())
    uploaded_set = set(uploaded_indexes)
    missing_indexes = [i for i in range(sess.total_chunks) if i not in uploaded_set]
    upload_pct = (
        min(100, round((sess.bytes_uploaded / sess.expected_size_bytes) * 100, 1))
        if sess.expected_size_bytes > 0
        else 0.0
    )
    return {
        "session_id": sess.id,
        "filename": sess.filename,
        "file_type": sess.file_type,
        "mime_type": sess.mime_type,
        "expected_size_bytes": sess.expected_size_bytes,
        "chunk_size_bytes": sess.chunk_size_bytes,
        "total_chunks": sess.total_chunks,
        "bytes_uploaded": sess.bytes_uploaded,
        "upload_percent": upload_pct,
        "uploaded_chunks": uploaded_indexes,
        "missing_chunks": missing_indexes,
        "status": sess.status,
        "error_message": sess.error_message,
        "document_id": sess.document_id,
        "job_id": sess.job_id,
        "expires_at": sess.expires_at.isoformat() if sess.expires_at else None,
        "created_at": sess.created_at.isoformat() if sess.created_at else None,
        "updated_at": sess.updated_at.isoformat() if sess.updated_at else None,
    }


# ---- 1. FileValidationService ----

class FileValidationService:
    """Validates extensions, MIME consistency, file signatures, and ZIP/DOCX bomb limits."""

    def validate_metadata(self, filename: str, size_bytes: int, mime_type: str | None = None) -> str:
        settings = get_settings()
        if not filename or not filename.strip():
            raise ValidationAppError("Uploaded file must have a valid filename.", code="invalid_filename")
        safe_name = sanitize_filename(filename)
        suffix = Path(safe_name).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise ValidationAppError(
                f"Unsupported file type '{suffix or 'unknown'}'. Allowed types: PDF, DOCX, TXT.",
                code="unsupported_file_type",
            )
        if size_bytes <= 0:
            raise ValidationAppError("Uploaded file is empty.", code="empty_file")
        max_bytes = settings.max_upload_size_mb * 1024 * 1024
        if size_bytes > max_bytes:
            raise ValidationAppError(
                f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB.",
                code="file_too_large",
            )
        ft = suffix.lstrip(".")
        if mime_type:
            mt = mime_type.split(";", 1)[0].strip().lower()
            allowed_mimes = _ALLOWED_MIME_PREFIXES.get(ft, ())
            if mt and allowed_mimes and mt not in allowed_mimes:
                raise ValidationAppError(
                    f"MIME type '{mt}' does not match file extension '.{ft}'.",
                    code="mime_mismatch",
                )
        return ft

    def validate_assembled_file(self, path: Path, file_type: str) -> None:
        """Verify magic-byte signature and guard against DOCX/ZIP decompression bombs."""
        if not path.exists() or path.stat().st_size <= 0:
            raise ValidationAppError("Reconstructed file is missing or empty.", code="empty_file")

        with path.open("rb") as fh:
            head = fh.read(32)

        if file_type == "pdf":
            if not head.lstrip()[:16].startswith(b"%PDF-"):
                raise ValidationAppError(
                    "Reconstructed file does not appear to be a valid PDF document.",
                    code="invalid_pdf_magic",
                )
        elif file_type == "docx":
            if head[:4] not in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
                raise ValidationAppError(
                    "Reconstructed file does not appear to be a valid Word (.docx) document.",
                    code="invalid_docx_magic",
                )
            self._check_zip_bomb(path)

    def _check_zip_bomb(self, path: Path) -> None:
        settings = get_settings()
        max_uncompressed = settings.max_decompressed_zip_mb * 1024 * 1024
        try:
            with zipfile.ZipFile(path, "r") as zf:
                infos = zf.infolist()
                if len(infos) > 5000:
                    raise ValidationAppError(
                        "DOCX archive contains too many internal entries and was rejected.",
                        code="zip_bomb_detected",
                    )
                total_uncompressed = 0
                for info in infos:
                    # Reject zip-slip path traversal inside archive
                    if ".." in info.filename or info.filename.startswith(("/", "\\")):
                        raise ValidationAppError(
                            "DOCX archive contains unsafe entry paths and was rejected.",
                            code="zip_traversal_detected",
                        )
                    total_uncompressed += max(0, info.file_size)
                    if total_uncompressed > max_uncompressed:
                        raise ValidationAppError(
                            f"DOCX decompressed size exceeds the {settings.max_decompressed_zip_mb} MB safety limit.",
                            code="zip_bomb_detected",
                        )
                compressed = max(1, path.stat().st_size)
                if total_uncompressed > 50 * 1024 * 1024 and (total_uncompressed / compressed) > 100:
                    raise ValidationAppError(
                        "DOCX compression ratio exceeds safety limits (suspected decompression bomb).",
                        code="zip_bomb_detected",
                    )
        except zipfile.BadZipFile as exc:
            raise ValidationAppError("Corrupted DOCX archive.", code="corrupted_docx") from exc


# ---- 2. UploadSessionService ----

class UploadSessionService:
    def __init__(self, validator: FileValidationService | None = None) -> None:
        self.validator = validator or FileValidationService()

    def get_public_config(self) -> dict[str, Any]:
        settings = get_settings()
        return {
            "max_file_size_mb": settings.max_upload_size_mb,
            "max_file_size_bytes": settings.max_upload_size_mb * 1024 * 1024,
            "chunk_size_mb": settings.upload_chunk_size_mb,
            "chunk_size_bytes": settings.upload_chunk_size_mb * 1024 * 1024,
            "max_concurrent_uploads": settings.max_concurrent_uploads,
            "session_ttl_hours": settings.upload_session_ttl_hours,
            "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
        }

    def create_session(
        self,
        db: Session,
        *,
        filename: str,
        file_size_bytes: int,
        mime_type: str | None = None,
        file_sha256: str | None = None,
        upload_mode: str = "auto",
        target_document_id: str | None = None,
        use_ocr: bool = False,
        organization_id: str | None = None,
        user_id: str | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        file_type = self.validator.validate_metadata(filename, file_size_bytes, mime_type)
        if upload_mode not in ("auto", "new_version", "new_document"):
            raise ValidationAppError("Invalid upload mode.", code="invalid_upload_mode")

        safe_name = sanitize_filename(filename)
        chunk_size = settings.upload_chunk_size_mb * 1024 * 1024
        total_chunks = max(1, math.ceil(file_size_bytes / chunk_size))
        clean_sha = (file_sha256 or "").strip().lower() or None
        if clean_sha and (len(clean_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_sha)):
            raise ValidationAppError("file_sha256 must be a valid 64-character hex digest.", code="invalid_checksum")

        sess = UploadSession(
            organization_id=organization_id,
            user_id=user_id,
            filename=safe_name,
            file_type=file_type,
            mime_type=(mime_type or "")[:150] or None,
            expected_size_bytes=file_size_bytes,
            chunk_size_bytes=chunk_size,
            total_chunks=total_chunks,
            uploaded_chunks_json={},
            bytes_uploaded=0,
            file_sha256=clean_sha,
            status="initialized",
            upload_mode=upload_mode,
            target_document_id=target_document_id,
            use_ocr=use_ocr,
            expires_at=_utcnow() + timedelta(hours=settings.upload_session_ttl_hours),
        )
        db.add(sess)
        db.commit()
        db.refresh(sess)

        # Create isolated temp directory for this session's binary parts
        _session_dir(sess.id).mkdir(parents=True, exist_ok=True)
        return _serialize_session(sess)

    def get_authorized_session(
        self,
        db: Session,
        session_id: str,
        *,
        organization_id: str | None = None,
        user_id: str | None = None,
        is_admin: bool = False,
    ) -> UploadSession:
        sess = db.get(UploadSession, session_id)
        if sess is None:
            raise NotFoundError("Upload session not found.", code="upload_session_not_found")
        if organization_id is not None and sess.organization_id != organization_id:
            # Never leak existence of another organization's upload session
            raise NotFoundError("Upload session not found.", code="upload_session_not_found")
        if user_id is not None and not is_admin and sess.user_id != user_id:
            raise NotFoundError("Upload session not found.", code="upload_session_not_found")
        return sess

    def get_status(
        self,
        db: Session,
        session_id: str,
        *,
        organization_id: str | None = None,
        user_id: str | None = None,
        is_admin: bool = False,
    ) -> dict[str, Any]:
        sess = self.get_authorized_session(
            db, session_id, organization_id=organization_id, user_id=user_id, is_admin=is_admin
        )
        if sess.status not in ("completed", "cancelled", "expired") and _ensure_aware(sess.expires_at) <= _utcnow():
            sess.status = "expired"
            db.add(sess)
            db.commit()
            db.refresh(sess)
        return _serialize_session(sess)

    def cancel_session(
        self,
        db: Session,
        session_id: str,
        *,
        organization_id: str | None = None,
        user_id: str | None = None,
        is_admin: bool = False,
    ) -> dict[str, Any]:
        sess = self.get_authorized_session(
            db, session_id, organization_id=organization_id, user_id=user_id, is_admin=is_admin
        )
        if sess.status == "completed":
            raise AppError("Completed upload sessions cannot be cancelled.", status_code=409, code="already_completed")
        sess.status = "cancelled"
        db.add(sess)
        db.commit()
        db.refresh(sess)
        shutil.rmtree(_session_dir(sess.id), ignore_errors=True)
        return _serialize_session(sess)


# ---- 3. ChunkUploadService ----

class ChunkUploadService:
    def __init__(self, session_service: UploadSessionService | None = None) -> None:
        self.session_service = session_service or upload_session_service

    def store_part(
        self,
        db: Session,
        *,
        session_id: str,
        chunk_index: int,
        data: bytes,
        expected_sha256: str | None = None,
        organization_id: str | None = None,
        user_id: str | None = None,
        is_admin: bool = False,
    ) -> dict[str, Any]:
        sess = self.session_service.get_authorized_session(
            db, session_id, organization_id=organization_id, user_id=user_id, is_admin=is_admin
        )
        if sess.status in ("completed", "cancelled", "expired"):
            raise AppError(f"Upload session is {sess.status} and cannot accept parts.", status_code=409, code="session_closed")
        if _ensure_aware(sess.expires_at) <= _utcnow():
            sess.status = "expired"
            db.add(sess)
            db.commit()
            raise AppError("Upload session has expired. Please start a new upload.", status_code=410, code="session_expired")

        if chunk_index < 0 or chunk_index >= sess.total_chunks:
            raise ValidationAppError(
                f"chunk_index must be between 0 and {sess.total_chunks - 1}.",
                code="invalid_chunk_index",
            )

        is_last = chunk_index == sess.total_chunks - 1
        expected_part_size = (
            sess.expected_size_bytes - (sess.chunk_size_bytes * (sess.total_chunks - 1))
            if is_last
            else sess.chunk_size_bytes
        )
        if len(data) != expected_part_size:
            raise ValidationAppError(
                f"Part {chunk_index} size mismatch: expected {expected_part_size} bytes, got {len(data)} bytes.",
                code="invalid_chunk_size",
            )

        actual_sha = hashlib.sha256(data).hexdigest()
        if expected_sha256:
            clean_exp = expected_sha256.strip().lower()
            if clean_exp != actual_sha:
                raise ValidationAppError(
                    f"Checksum verification failed for part {chunk_index}. Please retry uploading this part.",
                    code="chunk_checksum_mismatch",
                )

        uploaded_map = dict(sess.uploaded_chunks_json or {})
        existing = uploaded_map.get(str(chunk_index))
        if existing is not None:
            # Idempotent retry for identical chunk; reject conflicting overwrite
            if existing.get("sha256") == actual_sha and existing.get("size") == len(data):
                return _serialize_session(sess)
            raise AppError(
                f"Conflicting upload detected for part {chunk_index}.",
                status_code=409,
                code="chunk_conflict",
            )

        # Write part atomically using temp file + rename
        s_dir = _session_dir(sess.id)
        s_dir.mkdir(parents=True, exist_ok=True)
        dest = _part_path(sess.id, chunk_index)
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)

        uploaded_map[str(chunk_index)] = {"size": len(data), "sha256": actual_sha}
        sess.uploaded_chunks_json = uploaded_map
        sess.bytes_uploaded = sum(int(v["size"]) for v in uploaded_map.values())
        sess.status = "uploading"
        db.add(sess)
        db.commit()
        db.refresh(sess)
        return _serialize_session(sess)


# ---- 4. FileAssemblyService ----

class FileAssemblyService:
    def __init__(
        self,
        session_service: UploadSessionService | None = None,
        validator: FileValidationService | None = None,
    ) -> None:
        self.session_service = session_service or upload_session_service
        self.validator = validator or file_validation_service

    def finalize_and_start_ingestion(
        self,
        db: Session,
        *,
        session_id: str,
        organization_id: str | None = None,
        user_id: str | None = None,
        is_admin: bool = False,
    ) -> dict[str, Any]:
        from app.services.ingestion_service import (
            create_upload_job_from_staged_file,
            launch_ingestion_job_background,
            serialize_job,
        )

        sess = self.session_service.get_authorized_session(
            db, session_id, organization_id=organization_id, user_id=user_id, is_admin=is_admin
        )
        # Idempotent finalize if already completed
        if sess.status == "completed" and sess.job_id:
            job = db.get(DocumentProcessingJob, sess.job_id)
            return {
                "session": _serialize_session(sess),
                "job": serialize_job(job) if job else None,
            }

        if sess.status in ("cancelled", "expired"):
            raise AppError(f"Upload session is {sess.status}.", status_code=409, code="session_closed")

        uploaded_map = sess.uploaded_chunks_json or {}
        missing = [i for i in range(sess.total_chunks) if str(i) not in uploaded_map]
        if missing:
            raise ValidationAppError(
                f"Upload incomplete: missing {len(missing)} part(s) (first missing: {missing[0]}).",
                code="upload_incomplete",
                details={"missing_chunks": missing[:50]},
            )

        sess.status = "assembling"
        db.add(sess)
        db.commit()

        staging_dir = get_settings().upload_path / "_staging"
        staging_dir.mkdir(parents=True, exist_ok=True)
        temp_assembled = staging_dir / f"{uuid.uuid4().hex}.{sess.file_type}.assembling"
        final_staged = staging_dir / f"{uuid.uuid4().hex}.{sess.file_type}"

        try:
            # Stream-assemble parts sequentially (constant 1 MB RAM footprint)
            hasher = hashlib.sha256()
            total_written = 0
            with temp_assembled.open("wb") as out_fh:
                for idx in range(sess.total_chunks):
                    p_path = _part_path(sess.id, idx)
                    if not p_path.exists():
                        raise ValidationAppError(
                            f"Uploaded part {idx} is missing on server storage. Please re-upload part {idx}.",
                            code="missing_part_file",
                        )
                    part_hasher = hashlib.sha256()
                    part_written = 0
                    with p_path.open("rb") as in_fh:
                        while True:
                            buf = in_fh.read(_STREAM_BUFFER_BYTES)
                            if not buf:
                                break
                            out_fh.write(buf)
                            hasher.update(buf)
                            part_hasher.update(buf)
                            part_written += len(buf)
                            total_written += len(buf)
                    recorded = uploaded_map.get(str(idx), {})
                    if part_written != recorded.get("size") or part_hasher.hexdigest() != recorded.get("sha256"):
                        raise ValidationAppError(
                            f"Part {idx} failed integrity verification.",
                            code="part_corrupted",
                        )

            sess.status = "verifying"
            db.add(sess)
            db.commit()

            if total_written != sess.expected_size_bytes:
                raise ValidationAppError(
                    f"Reconstructed file size mismatch: expected {sess.expected_size_bytes} bytes, got {total_written} bytes.",
                    code="size_mismatch",
                )

            final_sha = hasher.hexdigest()
            if sess.file_sha256 and final_sha != sess.file_sha256:
                raise ValidationAppError(
                    "Final file checksum does not match original uploaded checksum.",
                    code="file_checksum_mismatch",
                )

            # Verify file magic bytes & DOCX decompression bomb protection
            self.validator.validate_assembled_file(temp_assembled, sess.file_type)

            # Atomic promote to permanent staging path
            os.replace(temp_assembled, final_staged)

            # Launch existing RAG ingestion pipeline for this ONE reconstructed logical file
            job = create_upload_job_from_staged_file(
                db,
                filename=sess.filename,
                staged_path=final_staged,
                file_size_bytes=total_written,
                file_hash=final_sha,
                upload_mode=sess.upload_mode,
                target_document_id=sess.target_document_id,
                use_ocr=sess.use_ocr,
                organization_id=sess.organization_id,
                created_by_user_id=sess.user_id,
            )

            sess.assembled_sha256 = final_sha
            sess.assembled_file_path = str(final_staged)
            sess.job_id = job.id
            sess.status = "completed"
            sess.error_message = None
            db.add(sess)
            db.commit()
            db.refresh(sess)

            # Clean up binary upload parts immediately after verified assembly
            shutil.rmtree(_session_dir(sess.id), ignore_errors=True)

            launch_ingestion_job_background(job.id)
            return {
                "session": _serialize_session(sess),
                "job": serialize_job(job),
            }
        except Exception as exc:
            temp_assembled.unlink(missing_ok=True)
            final_staged.unlink(missing_ok=True)
            sess.status = "failed"
            sess.error_message = exc.message if isinstance(exc, AppError) else str(exc)
            db.add(sess)
            db.commit()
            raise


# ---- 5. UploadCleanupService ----

class UploadCleanupService:
    """Safely removes expired, cancelled, or abandoned binary chunk directories."""

    def cleanup_expired_sessions(self, db: Session) -> dict[str, int]:
        now = _utcnow()
        candidates = list(
            db.scalars(
                select(UploadSession).where(
                    UploadSession.status.in_(["initialized", "uploading", "failed", "cancelled", "expired"])
                )
            ).all()
        )
        cleaned = 0
        for sess in candidates:
            if sess.status in ("cancelled", "expired") or _ensure_aware(sess.expires_at) <= now:
                try:
                    shutil.rmtree(_session_dir(sess.id), ignore_errors=True)
                except Exception:
                    pass
                if sess.status not in ("cancelled", "expired"):
                    sess.status = "expired"
                    db.add(sess)
                cleaned += 1
        if cleaned:
            db.commit()
        return {"cleaned_sessions": cleaned}


# Singletons
file_validation_service = FileValidationService()
upload_session_service = UploadSessionService(file_validation_service)
chunk_upload_service = ChunkUploadService(upload_session_service)
file_assembly_service = FileAssemblyService(upload_session_service, file_validation_service)
upload_cleanup_service = UploadCleanupService()
