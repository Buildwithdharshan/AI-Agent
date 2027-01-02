"""Asynchronous Document Ingestion Pipeline with Real-Time SSE Progress Tracking.

Emits genuine progress updates across all 10 processing stages from actual backend
execution — never fake timer-based percentages.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, ValidationAppError
from app.db.session import session_scope
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentProcessingJob,
    DocumentVersion,
    Embedding,
)
from app.services.document_processor import (
    chunk_pages,
    compute_sha256,
    extract_pages_with_report,
    sanitize_filename,
    validate_upload_file,
)
from app.services.embedding_service import embedding_service
from app.services.version_service import (
    compare_texts,
    find_similar_or_matching_document,
    get_next_version_number,
)

logger = logging.getLogger(__name__)

# Ordered real backend processing stages
PIPELINE_STAGES: list[tuple[str, str, int]] = [
    ("uploading", "Uploading", 10),
    ("validating", "Validating file", 20),
    ("extracting", "Extracting text", 35),
    ("cleaning", "Cleaning text", 45),
    ("structuring", "Detecting pages & structure", 55),
    ("chunking", "Chunking content", 65),
    ("embedding", "Generating search index", 78),
    ("storing", "Storing document & versions", 90),
    ("indexing", "Indexing completed", 96),
    ("completed", "Uploaded successfully", 100),
]

STAGE_TO_STATUS = {
    "uploading": "uploading",
    "validating": "processing",
    "extracting": "extracting",
    "cleaning": "processing",
    "structuring": "processing",
    "chunking": "chunking",
    "embedding": "embedding",
    "storing": "indexing",
    "indexing": "indexing",
    "completed": "completed",
    "failed": "failed",
    "awaiting_decision": "processing",
}


def _initial_stages() -> list[dict[str, Any]]:
    return [
        {"key": key, "label": label, "target_percent": pct, "status": "pending", "detail": ""}
        for key, label, pct in PIPELINE_STAGES
    ]


class JobEventBroker:
    """Thread-safe in-memory SSE broadcaster keyed by job_id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        self._active_hashes: set[str] = set()

    def _hash_key(self, file_hash: str, organization_id: str | None = None) -> str:
        return f"{organization_id or '__global__'}::{file_hash}"

    def try_acquire_hash(self, file_hash: str, organization_id: str | None = None) -> bool:
        key = self._hash_key(file_hash, organization_id)
        with self._lock:
            if key in self._active_hashes:
                return False
            self._active_hashes.add(key)
            return True

    def release_hash(self, file_hash: str | None, organization_id: str | None = None) -> None:
        if not file_hash:
            return
        key = self._hash_key(file_hash, organization_id)
        with self._lock:
            self._active_hashes.discard(key)

    def subscribe(self, job_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(job_id, []).append((loop, q))
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(job_id, [])
            self._subscribers[job_id] = [(lp, qq) for lp, qq in subs if qq is not q]
            if not self._subscribers[job_id]:
                self._subscribers.pop(job_id, None)

    def publish(self, job_id: str, payload: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(job_id, []))
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, payload)
            except Exception:
                pass


job_broker = JobEventBroker()


def serialize_job(job: DocumentProcessingJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "document_id": job.document_id,
        "version_id": job.version_id,
        "filename": job.filename,
        "file_type": job.file_type,
        "file_hash": job.file_hash,
        "status": job.status,
        "stage": job.stage,
        "progress_percent": job.progress_percent,
        "message": job.message,
        "error_message": job.error_message,
        "stages": job.stages_json or _initial_stages(),
        "result": job.result_json,
        "retry_count": job.retry_count,
        "use_ocr": job.use_ocr,
        "upload_mode": job.upload_mode,
        "target_document_id": job.target_document_id,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }


def _update_job_stage(
    db: Session,
    job: DocumentProcessingJob,
    stage_key: str,
    percent: int,
    message: str,
    *,
    status_override: str | None = None,
    error_message: str | None = None,
    result_json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    # Deep-copy each stage dict so SQLAlchemy always detects and persists JSON mutations.
    base_stages = job.stages_json or _initial_stages()
    stages = [dict(st) for st in base_stages]
    seen_current = False
    order = [k for k, _, _ in PIPELINE_STAGES]
    cur_idx = order.index(stage_key) if stage_key in order else -1

    for idx, st in enumerate(stages):
        k = st["key"]
        if stage_key == "failed":
            if st["status"] == "in_progress":
                st["status"] = "failed"
                st["detail"] = error_message or message
        elif k == stage_key:
            seen_current = True
            st["status"] = "completed" if stage_key == "completed" else "in_progress"
            st["detail"] = message
        elif cur_idx != -1 and idx < cur_idx:
            if st["status"] != "completed":
                st["status"] = "completed"
        elif not seen_current and stage_key == "completed":
            st["status"] = "completed"

    job.stage = stage_key
    job.status = status_override or STAGE_TO_STATUS.get(stage_key, "processing")
    job.progress_percent = max(0, min(100, int(percent)))
    job.message = message
    job.stages_json = stages
    flag_modified(job, "stages_json")
    if error_message is not None:
        job.error_message = error_message
    if result_json is not None:
        job.result_json = result_json
        flag_modified(job, "result_json")
    db.add(job)
    db.commit()
    db.refresh(job)

    payload = serialize_job(job)
    job_broker.publish(job.id, payload)
    return payload


def _staging_dir() -> Path:
    d = get_settings().upload_path / "_staging"
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_upload_job_from_staged_file(
    db: Session,
    *,
    filename: str,
    staged_path: Path,
    file_size_bytes: int,
    file_hash: str,
    upload_mode: str = "auto",
    target_document_id: str | None = None,
    use_ocr: bool = False,
    organization_id: str | None = None,
    created_by_user_id: str | None = None,
) -> DocumentProcessingJob:
    """Create a persistent ingestion job from an ALREADY assembled, validated staged file."""
    safe_name = sanitize_filename(filename)
    suffix = Path(safe_name).suffix.lower() or ".bin"

    active_stmt = select(DocumentProcessingJob).where(
        DocumentProcessingJob.file_hash == file_hash,
        DocumentProcessingJob.status.in_(
            ["uploading", "processing", "extracting", "chunking", "embedding", "indexing"]
        ),
    )
    if organization_id is not None:
        active_stmt = active_stmt.where(DocumentProcessingJob.organization_id == organization_id)
    active_job = db.scalar(active_stmt.order_by(DocumentProcessingJob.created_at.desc()).limit(1))
    if active_job is not None:
        staged_path.unlink(missing_ok=True)
        return active_job

    job = DocumentProcessingJob(
        organization_id=organization_id,
        created_by_user_id=created_by_user_id,
        filename=safe_name,
        staged_file_path=str(staged_path),
        file_type=suffix.lstrip(".") if suffix.startswith(".") else None,
        file_hash=file_hash,
        status="processing",
        stage="validating",
        progress_percent=15,
        message=f"Assembled {safe_name} ({file_size_bytes} bytes). Starting ingestion...",
        stages_json=_initial_stages(),
        use_ocr=use_ocr,
        upload_mode=upload_mode,
        target_document_id=target_document_id,
    )
    stages = job.stages_json
    stages[0]["status"] = "completed"
    stages[0]["detail"] = f"Uploaded & verified {file_size_bytes} bytes"
    job.stages_json = stages

    db.add(job)
    db.commit()
    db.refresh(job)
    job_broker.publish(job.id, serialize_job(job))
    return job


def create_upload_job(
    db: Session,
    filename: str,
    content: bytes,
    *,
    upload_mode: str = "auto",
    target_document_id: str | None = None,
    use_ocr: bool = False,
    organization_id: str | None = None,
    created_by_user_id: str | None = None,
) -> DocumentProcessingJob:
    """Create a persistent job row and save raw bytes to staging for async processing & retries."""
    safe_name = sanitize_filename(filename)
    file_hash = compute_sha256(content)
    suffix = Path(safe_name).suffix.lower() or ".bin"
    staged_path = _staging_dir() / f"{uuid.uuid4().hex}{suffix}"
    staged_path.write_bytes(content)

    # Check if an identical processing job is already running IN THIS ORGANIZATION ONLY
    active_stmt = select(DocumentProcessingJob).where(
        DocumentProcessingJob.file_hash == file_hash,
        DocumentProcessingJob.status.in_(["uploading", "processing", "extracting", "chunking", "embedding", "indexing"]),
    )
    if organization_id is not None:
        active_stmt = active_stmt.where(DocumentProcessingJob.organization_id == organization_id)
    else:
        active_stmt = active_stmt.where(DocumentProcessingJob.organization_id.is_(None))
    active_job = db.scalar(active_stmt.order_by(DocumentProcessingJob.created_at.desc()).limit(1))
    if active_job is not None:
        staged_path.unlink(missing_ok=True)
        return active_job

    job = DocumentProcessingJob(
        organization_id=organization_id,
        created_by_user_id=created_by_user_id,
        filename=safe_name,
        staged_file_path=str(staged_path),
        file_type=suffix.lstrip(".") if suffix.startswith(".") else None,
        file_hash=file_hash,
        status="uploading",
        stage="uploading",
        progress_percent=10,
        message=f"Received {safe_name} ({len(content)} bytes).",
        stages_json=_initial_stages(),
        use_ocr=use_ocr,
        upload_mode=upload_mode,
        target_document_id=target_document_id,
    )
    # Mark uploading stage active
    stages = job.stages_json
    stages[0]["status"] = "completed"
    stages[0]["detail"] = f"Uploaded {len(content)} bytes"
    job.stages_json = stages

    db.add(job)
    db.commit()
    db.refresh(job)
    job_broker.publish(job.id, serialize_job(job))
    return job


def execute_ingestion_job(job_id: str) -> None:
    """Run the full real-time ingestion pipeline synchronously (invoked inside a worker thread)."""
    settings = get_settings()
    file_hash_locked: str | None = None
    org_id_locked: str | None = None
    start_time = time.perf_counter()

    with session_scope() as db:
        job = db.get(DocumentProcessingJob, job_id)
        if job is None:
            return
        file_hash_locked = job.file_hash
        org_id_locked = job.organization_id
        if file_hash_locked and not job_broker.try_acquire_hash(file_hash_locked, org_id_locked):
            # Another thread is already processing this exact file hash inside THIS organization
            return

        try:
            staged = Path(job.staged_file_path) if job.staged_file_path else None
            if staged is None or not staged.exists():
                raise ValidationAppError("Uploaded file staging copy is missing. Please re-upload.", code="missing_staged_file")

            content = staged.read_bytes()
            safe_name = job.filename

            # Stage 2: Validating
            _update_job_stage(db, job, "validating", 20, "Validating file format, size, and integrity...")
            file_type = validate_upload_file(safe_name, len(content), content=content)
            job.file_type = file_type
            file_hash = compute_sha256(content)
            job.file_hash = file_hash
            db.add(job)
            db.commit()

            # Level 1 exact duplicate short-circuit (STRICTLY scoped to organization!)
            if job.upload_mode == "auto":
                from app.services.version_service import check_exact_file_duplicate

                exact = check_exact_file_duplicate(db, file_hash, organization_id=job.organization_id)
                if exact is not None:
                    doc, ver = exact
                    result = {
                        "outcome": "exact_duplicate",
                        "duplicate": True,
                        "message": "This document already exists in your organization.",
                        "document_id": doc.id,
                        "document_name": doc.document_name or doc.filename,
                        "version_id": ver.id if ver else doc.latest_version_id,
                        "version_number": ver.version_number if ver else doc.latest_version_number,
                    }
                    job.document_id = doc.id
                    job.version_id = ver.id if ver else None
                    _update_job_stage(
                        db,
                        job,
                        "failed",
                        100,
                        result["message"],
                        status_override="failed",
                        error_message=result["message"],
                        result_json=result,
                    )
                    staged.unlink(missing_ok=True)
                    return

            # Stages 3, 4, 5: Extracting, Cleaning, Structuring (with real per-page callbacks!)
            def _progress_cb(stage_key: str, pct: int, msg: str) -> None:
                _update_job_stage(db, job, stage_key, pct, msg)

            report = extract_pages_with_report(
                content,
                file_type,
                force_ocr=job.use_ocr,
                progress_cb=_progress_cb,
            )

            # Level 2 & Level 3 duplicate / version detection (STRICTLY scoped to organization!)
            if job.upload_mode == "auto":
                dup_info = find_similar_or_matching_document(
                    db,
                    filename=safe_name,
                    extracted_text=report.cleaned_text,
                    file_hash=file_hash,
                    content_hash=report.content_hash,
                    organization_id=job.organization_id,
                )
                if dup_info["status"] == "content_duplicate":
                    result = {
                        "outcome": "content_duplicate",
                        "duplicate": True,
                        **dup_info,
                    }
                    job.document_id = dup_info["matched_document_id"]
                    job.version_id = dup_info["matched_version_id"]
                    _update_job_stage(
                        db,
                        job,
                        "failed",
                        100,
                        dup_info["message"],
                        status_override="failed",
                        error_message=dup_info["message"],
                        result_json=result,
                    )
                    staged.unlink(missing_ok=True)
                    return

                if dup_info["status"] in ("modified_existing", "near_duplicate"):
                    # Keep staged file and pause for explicit user confirmation!
                    result = {
                        "outcome": dup_info["status"],
                        "duplicate": False,
                        "requires_user_decision": True,
                        "extraction_quality": report.overall_quality,
                        "extraction_quality_label": report.overall_quality_label,
                        "quality_warnings": report.quality_warnings,
                        "page_count": report.total_pages,
                        **dup_info,
                    }
                    _update_job_stage(
                        db,
                        job,
                        "structuring",
                        55,
                        dup_info["message"],
                        status_override="awaiting_decision",
                        result_json=result,
                    )
                    return

            # Stage 6: Structure-aware chunking
            _update_job_stage(db, job, "chunking", 65, "Splitting cleaned text into structured sections...")
            chunks = chunk_pages(
                report.pages,
                chunk_size=settings.rag_chunk_size,
                chunk_overlap=settings.rag_chunk_overlap,
            )
            if not chunks:
                raise ValidationAppError("Document produced no usable text chunks.", code="empty_chunks")

            # Stage 7: Embedding generation with real batch progress
            total_chunks = len(chunks)
            _update_job_stage(
                db,
                job,
                "embedding",
                68,
                f"Generating search representations (0/{total_chunks})...",
            )

            def _embed_progress(done: int, total: int) -> None:
                pct = 68 + int((done / max(1, total)) * 20)
                _update_job_stage(
                    db,
                    job,
                    "embedding",
                    min(88, pct),
                    f"Generating search representations ({done}/{total})...",
                )

            vectors = embedding_service.embed_texts(
                [c.content for c in chunks],
                batch_size=16,
                progress_cb=_embed_progress,
            )

            # Stage 8: Store raw file + Document + DocumentVersion + Chunks + Embeddings atomically
            _update_job_stage(db, job, "storing", 90, "Saving document version and search index...")
            stored_filename = f"{uuid.uuid4().hex}.{file_type}"
            stored_path = settings.upload_path / stored_filename
            stored_path.write_bytes(content)

            pages_payload = [
                {
                    "page_number": p.page_number,
                    "text": p.text,
                    "used_ocr": p.used_ocr,
                    "quality_score": p.quality_score,
                    "quality_label": p.quality_label,
                    "warnings": p.warnings,
                    "tables_found": p.tables_found,
                }
                for p in report.pages
            ]

            steps = list(report.steps) + [
                {"stage": "chunk", "status": "done", "detail": f"Created {len(chunks)} structured chunk(s)"},
                {"stage": "embed", "status": "done", "detail": f"Indexed with {embedding_service.model_name}"},
            ]

            total_chars = len(report.cleaned_text)
            diff_summary = None
            target_doc: Document | None = None
            if job.upload_mode == "new_version" and job.target_document_id:
                target_doc = db.get(Document, job.target_document_id)
                if target_doc is None or (job.organization_id is not None and target_doc.organization_id != job.organization_id):
                    raise NotFoundError("Target document for new version was not found.", code="document_not_found")
                prev_ver = db.get(DocumentVersion, target_doc.latest_version_id) if target_doc.latest_version_id else None
                next_num = get_next_version_number(db, target_doc.id)
                if prev_ver is not None:
                    diff_summary = compare_texts(
                        prev_ver.extracted_text or "",
                        report.cleaned_text,
                        old_label=f"V{prev_ver.version_number}",
                        new_label=f"V{next_num}",
                    )
                    if not diff_summary["meaningful_change"]:
                        stored_path.unlink(missing_ok=True)
                        staged.unlink(missing_ok=True)
                        result = {
                            "outcome": "content_duplicate",
                            "duplicate": True,
                            "message": "No meaningful content changes detected compared to the latest version.",
                            "document_id": target_doc.id,
                            "document_name": target_doc.document_name or target_doc.filename,
                            "version_id": prev_ver.id,
                            "version_number": prev_ver.version_number,
                            "diff_summary": diff_summary,
                        }
                        job.document_id = target_doc.id
                        job.version_id = prev_ver.id
                        _update_job_stage(db, job, "completed", 100, result["message"], result_json=result)
                        return
                doc = target_doc
            else:
                next_num = 1
                doc = Document(
                    organization_id=job.organization_id,
                    uploaded_by_user_id=job.created_by_user_id,
                    filename=safe_name,
                    document_name=safe_name,
                    stored_filename=stored_filename,
                    file_type=file_type,
                    file_size_bytes=len(content),
                    sha256=file_hash,
                    content_hash=report.content_hash,
                    latest_version_number=1,
                    status="indexing",
                    chunk_count=len(chunks),
                    character_count=total_chars,
                    processing_method=report.processing_method,
                    ocr_pages=report.ocr_pages,
                    total_pages=report.total_pages,
                    processing_steps_json=steps,
                    metadata_json={
                        "pages": report.total_pages,
                        "ocr_pages": report.ocr_pages,
                        "processing_method": report.processing_method,
                        "headings_detected": report.headings_detected,
                        "extraction_quality": report.overall_quality,
                        "extraction_quality_label": report.overall_quality_label,
                        "chunk_size": settings.rag_chunk_size,
                        "chunk_overlap": settings.rag_chunk_overlap,
                        "embedding_model": embedding_service.model_name,
                        "embedding_dimension": embedding_service.dimension,
                    },
                )
                db.add(doc)
                db.flush()

            ver = DocumentVersion(
                organization_id=doc.organization_id,
                document_id=doc.id,
                version_number=next_num,
                original_filename=safe_name,
                stored_filename=stored_filename,
                file_type=file_type,
                file_size_bytes=len(content),
                file_hash=file_hash,
                content_hash=report.content_hash,
                extracted_text=report.cleaned_text,
                pages_json=pages_payload,
                page_count=report.total_pages,
                chunk_count=len(chunks),
                character_count=total_chars,
                processing_method=report.processing_method,
                ocr_pages=report.ocr_pages,
                processing_status="indexing",
                extraction_quality=report.overall_quality,
                extraction_quality_label=report.overall_quality_label,
                quality_warnings_json=report.quality_warnings,
                diff_summary_json=diff_summary,
                processing_steps_json=steps,
                embedding_model=embedding_service.model_name,
                embedding_dimension=embedding_service.dimension,
            )
            db.add(ver)
            db.flush()

            for chunk, vec in zip(chunks, vectors):
                chunk_row = DocumentChunk(
                    organization_id=doc.organization_id,
                    document_id=doc.id,
                    version_id=ver.id,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    token_estimate=chunk.token_estimate,
                    page_number=chunk.page_number,
                    section_title=chunk.section_title,
                    quality_score=chunk.quality_score,
                    metadata_json={
                        "filename": safe_name,
                        "version_number": next_num,
                        "section_title": chunk.section_title,
                    },
                )
                db.add(chunk_row)
                db.flush()
                db.add(
                    Embedding(
                        chunk_id=chunk_row.id,
                        model_name=embedding_service.model_name,
                        dimension=len(vec),
                        vector=vec,
                    )
                )

            # Stage 9: Indexing completed — flip latest pointer cleanly
            _update_job_stage(db, job, "indexing", 96, "Finalizing version pointers and search index...")
            ver.processing_status = "completed"
            doc.latest_version_id = ver.id
            doc.latest_version_number = ver.version_number
            doc.sha256 = file_hash
            doc.content_hash = report.content_hash
            doc.chunk_count = len(chunks)
            doc.character_count = total_chars
            doc.total_pages = report.total_pages
            doc.ocr_pages = report.ocr_pages
            doc.processing_method = report.processing_method
            doc.status = "completed"
            doc.processing_steps_json = steps
            db.add(ver)
            db.add(doc)

            job.document_id = doc.id
            job.version_id = ver.id
            elapsed_ms = round((time.perf_counter() - start_time) * 1000, 1)

            outcome_label = "new_version" if next_num > 1 else "created"
            msg = (
                f"Created Version {next_num} of '{doc.document_name or doc.filename}'!"
                if next_num > 1
                else f"'{doc.document_name or doc.filename}' is ready to use!"
            )
            result = {
                "outcome": outcome_label,
                "duplicate": False,
                "message": msg,
                "document_id": doc.id,
                "document_name": doc.document_name or doc.filename,
                "version_id": ver.id,
                "version_number": ver.version_number,
                "page_count": report.total_pages,
                "chunk_count": len(chunks),
                "extraction_quality": report.overall_quality,
                "extraction_quality_label": report.overall_quality_label,
                "quality_warnings": report.quality_warnings,
                "processing_time_ms": elapsed_ms,
                "diff_summary": diff_summary,
            }
            _update_job_stage(db, job, "completed", 100, msg, result_json=result)
            staged.unlink(missing_ok=True)
        except IntegrityError:
            # Database unique index caught a simultaneous duplicate upload in the SAME organization
            try:
                db.rollback()
                job = db.get(DocumentProcessingJob, job_id)
                if job:
                    dup_msg = "This document already exists in your organization."
                    _update_job_stage(
                        db,
                        job,
                        "failed",
                        100,
                        dup_msg,
                        status_override="failed",
                        error_message=dup_msg,
                        result_json={"outcome": "exact_duplicate", "duplicate": True, "message": dup_msg},
                    )
            except Exception:
                pass
            try:
                if staged is not None:
                    staged.unlink(missing_ok=True)
            except Exception:
                pass
        except AppError as exc:
            logger.warning("Ingestion job %s failed (%s): %s", job_id, exc.code, exc.message)
            try:
                db.rollback()
                job = db.get(DocumentProcessingJob, job_id)
                if job:
                    _update_job_stage(
                        db,
                        job,
                        "failed",
                        job.progress_percent,
                        exc.message,
                        status_override="failed",
                        error_message=exc.message,
                    )
            except Exception:
                pass
        except Exception as exc:
            logger.exception("Unexpected error in ingestion job %s", job_id)
            try:
                db.rollback()
                job = db.get(DocumentProcessingJob, job_id)
                if job:
                    safe_msg = "Document processing failed due to an internal server error. Please try again."
                    _update_job_stage(
                        db,
                        job,
                        "failed",
                        job.progress_percent,
                        safe_msg,
                        status_override="failed",
                        error_message=safe_msg,
                    )
            except Exception:
                pass
        finally:
            job_broker.release_hash(file_hash_locked, org_id_locked)


def launch_ingestion_job_background(job_id: str) -> None:
    """Spawn a daemon worker thread so HTTP uploads return immediately without freezing."""
    t = threading.Thread(target=execute_ingestion_job, args=(job_id,), daemon=True, name=f"ingest-{job_id[:8]}")
    t.start()
