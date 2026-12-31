"""Add document_versions, document_processing_jobs, security_events, and version-aware chunk/chat columns.

Revision ID: 0003_versioning_security_jobs
Revises: 0002_upgrade_schema
Create Date: 2026-12-29
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_versioning_security_jobs"
down_revision: Union[str, None] = "0002_upgrade_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_postgres = bind.dialect.name == "postgresql"

    # 1. Create document_versions table
    if "document_versions" not in tables:
        op.create_table(
            "document_versions",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "document_id",
                sa.String(length=36),
                sa.ForeignKey("documents.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("stored_filename", sa.String(length=255), nullable=False, unique=True),
            sa.Column("file_type", sa.String(length=20), nullable=False),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("file_hash", sa.String(length=64), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=True),
            sa.Column("extracted_text", sa.Text(), nullable=True),
            sa.Column("pages_json", sa.JSON(), nullable=True),
            sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("character_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("processing_method", sa.String(length=30), nullable=True, server_default="text"),
            sa.Column("ocr_pages", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("processing_status", sa.String(length=30), nullable=False, server_default="completed"),
            sa.Column("extraction_quality", sa.Float(), nullable=True),
            sa.Column("extraction_quality_label", sa.String(length=30), nullable=True),
            sa.Column("quality_warnings_json", sa.JSON(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("diff_summary_json", sa.JSON(), nullable=True),
            sa.Column("processing_steps_json", sa.JSON(), nullable=True),
            sa.Column("embedding_model", sa.String(length=150), nullable=True),
            sa.Column("embedding_dimension", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("document_id", "version_number", name="uq_doc_version_number"),
        )
        op.create_index("ix_document_versions_document_id", "document_versions", ["document_id"])
        op.create_index("ix_document_versions_file_hash", "document_versions", ["file_hash"])
        op.create_index("ix_document_versions_content_hash", "document_versions", ["content_hash"])

    # 2. Add new columns to documents
    doc_cols = {c["name"] for c in inspector.get_columns("documents")}
    if "document_name" not in doc_cols:
        op.add_column("documents", sa.Column("document_name", sa.String(length=255), nullable=True))
    if "content_hash" not in doc_cols:
        op.add_column("documents", sa.Column("content_hash", sa.String(length=64), nullable=True))
        op.create_index("ix_documents_content_hash", "documents", ["content_hash"])
    if "latest_version_id" not in doc_cols:
        op.add_column("documents", sa.Column("latest_version_id", sa.String(length=36), nullable=True))
        op.create_index("ix_documents_latest_version_id", "documents", ["latest_version_id"])
        if is_postgres:
            op.create_foreign_key(
                "fk_documents_latest_version",
                "documents",
                "document_versions",
                ["latest_version_id"],
                ["id"],
                ondelete="SET NULL",
            )
    if "latest_version_number" not in doc_cols:
        op.add_column(
            "documents",
            sa.Column("latest_version_number", sa.Integer(), nullable=False, server_default="1"),
        )

    # 3. Add version_id, section_title, quality_score to document_chunks
    chunk_cols = {c["name"] for c in inspector.get_columns("document_chunks")}
    if "version_id" not in chunk_cols:
        op.add_column("document_chunks", sa.Column("version_id", sa.String(length=36), nullable=True))
        op.create_index("ix_document_chunks_version_id", "document_chunks", ["version_id"])
        if is_postgres:
            op.create_foreign_key(
                "fk_document_chunks_version",
                "document_chunks",
                "document_versions",
                ["version_id"],
                ["id"],
                ondelete="CASCADE",
            )
    if "section_title" not in chunk_cols:
        op.add_column("document_chunks", sa.Column("section_title", sa.String(length=300), nullable=True))
    if "quality_score" not in chunk_cols:
        op.add_column("document_chunks", sa.Column("quality_score", sa.Float(), nullable=True))

    # Index on page_number for fast reference lookups
    chunk_indexes = {idx["name"] for idx in inspector.get_indexes("document_chunks")}
    if "ix_document_chunks_page_number" not in chunk_indexes:
        op.create_index("ix_document_chunks_page_number", "document_chunks", ["page_number"])

    # 4. Backfill existing documents into Version 1 cleanly (zero data loss!)
    existing_docs = bind.execute(
        sa.text(
            "SELECT id, filename, stored_filename, file_type, file_size_bytes, sha256, status, "
            "chunk_count, character_count, processing_method, ocr_pages, total_pages, "
            "processing_steps_json, metadata_json, created_at, updated_at, latest_version_id "
            "FROM documents"
        )
    ).mappings().all()

    now = datetime.now(timezone.utc)
    for row in existing_docs:
        doc_id = row["id"]
        if row["latest_version_id"]:
            continue
        ver_id = str(uuid.uuid4())
        # Reconstruct extracted text from existing chunks ordered by chunk_index
        chunk_rows = bind.execute(
            sa.text(
                "SELECT content, page_number FROM document_chunks "
                "WHERE document_id = :doc_id ORDER BY chunk_index ASC"
            ),
            {"doc_id": doc_id},
        ).mappings().all()
        reconstructed = "\n\n".join(c["content"] for c in chunk_rows if c["content"])
        meta = row["metadata_json"] or {}
        if isinstance(meta, str):
            import json
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        import hashlib
        normalized = " ".join(reconstructed.lower().split())
        content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest() if normalized else None

        status_val = "completed" if row["status"] in ("indexed", "completed", "ready") else (row["status"] or "completed")
        bind.execute(
            sa.text(
                "INSERT INTO document_versions ("
                "id, document_id, version_number, original_filename, stored_filename, file_type, "
                "file_size_bytes, file_hash, content_hash, extracted_text, page_count, chunk_count, "
                "character_count, processing_method, ocr_pages, processing_status, "
                "extraction_quality, extraction_quality_label, processing_steps_json, "
                "embedding_model, embedding_dimension, created_at, updated_at"
                ") VALUES ("
                ":id, :document_id, 1, :original_filename, :stored_filename, :file_type, "
                ":file_size_bytes, :file_hash, :content_hash, :extracted_text, :page_count, :chunk_count, "
                ":character_count, :processing_method, :ocr_pages, :processing_status, "
                ":extraction_quality, :extraction_quality_label, :processing_steps_json, "
                ":embedding_model, :embedding_dimension, :created_at, :updated_at"
                ")"
            ),
            {
                "id": ver_id,
                "document_id": doc_id,
                "original_filename": row["filename"],
                "stored_filename": row["stored_filename"],
                "file_type": row["file_type"],
                "file_size_bytes": row["file_size_bytes"] or 0,
                "file_hash": row["sha256"] or hashlib.sha256(doc_id.encode("utf-8")).hexdigest(),
                "content_hash": content_hash,
                "extracted_text": reconstructed or None,
                "page_count": row["total_pages"] or 1,
                "chunk_count": row["chunk_count"] or len(chunk_rows),
                "character_count": row["character_count"] or len(reconstructed),
                "processing_method": row["processing_method"] or "text",
                "ocr_pages": row["ocr_pages"] or 0,
                "processing_status": status_val,
                "extraction_quality": 0.75,
                "extraction_quality_label": "high",
                "processing_steps_json": (
                    __import__("json").dumps(row["processing_steps_json"])
                    if row["processing_steps_json"] is not None
                    else None
                ),
                "embedding_model": meta.get("embedding_model") or "sentence-transformers/all-MiniLM-L6-v2",
                "embedding_dimension": 384,
                "created_at": row["created_at"] or now,
                "updated_at": row["updated_at"] or now,
            },
        )
        bind.execute(
            sa.text(
                "UPDATE documents SET document_name = :name, latest_version_id = :ver_id, "
                "latest_version_number = 1, content_hash = :ch, status = :st WHERE id = :doc_id"
            ),
            {
                "name": row["filename"],
                "ver_id": ver_id,
                "ch": content_hash,
                "st": status_val,
                "doc_id": doc_id,
            },
        )
        bind.execute(
            sa.text("UPDATE document_chunks SET version_id = :ver_id WHERE document_id = :doc_id AND version_id IS NULL"),
            {"ver_id": ver_id, "doc_id": doc_id},
        )

    # 5. Swap unique constraint on document_chunks from (document_id, chunk_index) -> (version_id, chunk_index)
    uqs = {uq["name"] for uq in inspector.get_unique_constraints("document_chunks")}
    if is_postgres:
        if "uq_document_chunk_index" in uqs:
            op.drop_constraint("uq_document_chunk_index", "document_chunks", type_="unique")
        if "uq_version_chunk_index" not in uqs:
            op.create_unique_constraint("uq_version_chunk_index", "document_chunks", ["version_id", "chunk_index"])

    # 6. Create document_processing_jobs table
    if "document_processing_jobs" not in tables:
        op.create_table(
            "document_processing_jobs",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "document_id",
                sa.String(length=36),
                sa.ForeignKey("documents.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "version_id",
                sa.String(length=36),
                sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("staged_file_path", sa.String(length=500), nullable=True),
            sa.Column("file_type", sa.String(length=20), nullable=True),
            sa.Column("file_hash", sa.String(length=64), nullable=True),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="uploading"),
            sa.Column("stage", sa.String(length=50), nullable=False, server_default="uploading"),
            sa.Column("progress_percent", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("message", sa.Text(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("stages_json", sa.JSON(), nullable=True),
            sa.Column("result_json", sa.JSON(), nullable=True),
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("use_ocr", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("upload_mode", sa.String(length=30), nullable=False, server_default="auto"),
            sa.Column("target_document_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_document_processing_jobs_document_id", "document_processing_jobs", ["document_id"])
        op.create_index("ix_document_processing_jobs_version_id", "document_processing_jobs", ["version_id"])
        op.create_index("ix_document_processing_jobs_file_hash", "document_processing_jobs", ["file_hash"])
        op.create_index("ix_document_processing_jobs_status", "document_processing_jobs", ["status"])

    # 7. Create security_events table
    if "security_events" not in tables:
        op.create_table(
            "security_events",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("event_type", sa.String(length=50), nullable=False),
            sa.Column("severity", sa.String(length=20), nullable=False, server_default="medium"),
            sa.Column("action_taken", sa.String(length=50), nullable=False),
            sa.Column("source", sa.String(length=30), nullable=False, server_default="user_input"),
            sa.Column("reason_code", sa.String(length=80), nullable=False),
            sa.Column("conversation_id", sa.String(length=36), nullable=True),
            sa.Column("input_hash", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_security_events_event_type", "security_events", ["event_type"])
        op.create_index("ix_security_events_conversation_id", "security_events", ["conversation_id"])

    # 8. Add selected_document_id & selected_version_id to conversations
    conv_cols = {c["name"] for c in inspector.get_columns("conversations")}
    if "selected_document_id" not in conv_cols:
        op.add_column("conversations", sa.Column("selected_document_id", sa.String(length=36), nullable=True))
    if "selected_version_id" not in conv_cols:
        op.add_column("conversations", sa.Column("selected_version_id", sa.String(length=36), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "selected_version_id")
    op.drop_column("conversations", "selected_document_id")
    op.drop_table("security_events")
    op.drop_table("document_processing_jobs")
    op.drop_constraint("fk_document_chunks_version", "document_chunks", type_="foreignkey")
    op.drop_column("document_chunks", "quality_score")
    op.drop_column("document_chunks", "section_title")
    op.drop_column("document_chunks", "version_id")
    op.drop_constraint("fk_documents_latest_version", "documents", type_="foreignkey")
    op.drop_column("documents", "latest_version_number")
    op.drop_column("documents", "latest_version_id")
    op.drop_column("documents", "content_hash")
    op.drop_column("documents", "document_name")
    op.drop_table("document_versions")
