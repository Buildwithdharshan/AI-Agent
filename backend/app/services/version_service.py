"""Document Version Control, 3-Level Duplicate Validation & Diff Comparison Service."""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.document import Document, DocumentVersion
from app.services.document_processor import compute_content_hash, normalize_for_content_hash


def _normalize_doc_stem(filename: str) -> str:
    """Normalize filename stem for matching document families (e.g., HR_Policy_v2.pdf -> hr policy)."""
    stem = Path(filename or "").stem.lower()
    # Strip trailing version tokens like _v2, -version-3, (1), _updated, _final
    stem = re.sub(r"[\s_\-]*(?:v(?:ersion)?[\s_\-]*\d+|\(\d+\)|updated|revised|final|new|copy|draft)+$", "", stem, flags=re.I)
    stem = re.sub(r"[_\-]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()
    return stem


def _token_jaccard(text_a: str, text_b: str) -> float:
    """Fast lexical Jaccard similarity on normalized meaningful words."""
    tokens_a = {w for w in normalize_for_content_hash(text_a).split() if len(w) >= 3}
    tokens_b = {w for w in normalize_for_content_hash(text_b).split() if len(w) >= 3}
    if not tokens_a or not tokens_b:
        return 0.0
    inter = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    return inter / union if union else 0.0


def _shingle_similarity(text_a: str, text_b: str, k: int = 3) -> float:
    """Compare word k-gram shingles to detect near-duplicate documents accurately."""
    words_a = normalize_for_content_hash(text_a).split()
    words_b = normalize_for_content_hash(text_b).split()
    if len(words_a) < k or len(words_b) < k:
        return _token_jaccard(text_a, text_b)
    # Cap length for performance on huge manuals
    words_a = words_a[:1500]
    words_b = words_b[:1500]
    sa = {tuple(words_a[i : i + k]) for i in range(len(words_a) - k + 1)}
    sb = {tuple(words_b[i : i + k]) for i in range(len(words_b) - k + 1)}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _split_paragraphs(text: str) -> list[str]:
    if not text:
        return []
    paras = [p.strip() for p in re.split(r"\n{2,}", text.replace("\r\n", "\n")) if p.strip()]
    if len(paras) <= 1 and "\n" in text:
        paras = [ln.strip() for ln in text.split("\n") if ln.strip()]
    return paras


def _word_diff_changes(old_text: str, new_text: str) -> list[dict[str, str]]:
    """Produce concise human-readable changed snippets (e.g. '9 AM -> 9:30 AM')."""
    old_words = old_text.split()
    new_words = new_text.split()
    sm = difflib.SequenceMatcher(None, old_words, new_words)
    changes: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        old_frag = " ".join(old_words[i1:i2]).strip()
        new_frag = " ".join(new_words[j1:j2]).strip()
        if old_frag or new_frag:
            changes.append({"type": tag, "old": old_frag, "new": new_frag})
    return changes[:12]


def compare_texts(old_text: str, new_text: str, old_label: str = "V1", new_label: str = "V2") -> dict[str, Any]:
    """Compare two extracted document texts into structured added/deleted/modified sections."""
    old_paras = _split_paragraphs(old_text)
    new_paras = _split_paragraphs(new_text)

    sm = difflib.SequenceMatcher(None, old_paras, new_paras)
    similarity = round(sm.ratio(), 4)

    changes: list[dict[str, Any]] = []
    added_count = 0
    deleted_count = 0
    modified_count = 0
    unchanged_count = 0

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            unchanged_count += i2 - i1
            continue
        if tag == "insert":
            for para in new_paras[j1:j2]:
                added_count += 1
                changes.append(
                    {
                        "change_type": "added",
                        "old_text": "",
                        "new_text": para[:1200],
                        "inline_changes": [],
                    }
                )
        elif tag == "delete":
            for para in old_paras[i1:i2]:
                deleted_count += 1
                changes.append(
                    {
                        "change_type": "deleted",
                        "old_text": para[:1200],
                        "new_text": "",
                        "inline_changes": [],
                    }
                )
        elif tag == "replace":
            old_block = old_paras[i1:i2]
            new_block = new_paras[j1:j2]
            pair_count = min(len(old_block), len(new_block))
            for k in range(pair_count):
                modified_count += 1
                changes.append(
                    {
                        "change_type": "modified",
                        "old_text": old_block[k][:1200],
                        "new_text": new_block[k][:1200],
                        "inline_changes": _word_diff_changes(old_block[k], new_block[k]),
                    }
                )
            for extra_old in old_block[pair_count:]:
                deleted_count += 1
                changes.append(
                    {
                        "change_type": "deleted",
                        "old_text": extra_old[:1200],
                        "new_text": "",
                        "inline_changes": [],
                    }
                )
            for extra_new in new_block[pair_count:]:
                added_count += 1
                changes.append(
                    {
                        "change_type": "added",
                        "old_text": "",
                        "new_text": extra_new[:1200],
                        "inline_changes": [],
                    }
                )

    meaningful_change = (
        compute_content_hash(old_text) != compute_content_hash(new_text)
        and (added_count + deleted_count + modified_count) > 0
    )

    parts = []
    if modified_count:
        parts.append(f"{modified_count} modified")
    if added_count:
        parts.append(f"{added_count} added")
    if deleted_count:
        parts.append(f"{deleted_count} removed")
    summary_text = (
        f"Changes between {old_label} and {new_label}: {', '.join(parts)}."
        if parts
        else f"No meaningful content differences between {old_label} and {new_label}."
    )

    return {
        "old_label": old_label,
        "new_label": new_label,
        "similarity_ratio": similarity,
        "meaningful_change": meaningful_change,
        "added_count": added_count,
        "deleted_count": deleted_count,
        "modified_count": modified_count,
        "unchanged_count": unchanged_count,
        "summary": summary_text,
        "changes": changes[:100],
    }


def check_exact_file_duplicate(
    db: Session,
    file_hash: str,
    *,
    organization_id: str | None = None,
) -> tuple[Document, DocumentVersion | None] | None:
    """Level 1 duplicate detection: exact SHA-256 file bytes match scoped strictly to organization."""
    ver_stmt = (
        select(DocumentVersion)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(DocumentVersion.file_hash == file_hash, Document.status != "deleted")
    )
    doc_stmt = select(Document).where(Document.sha256 == file_hash, Document.status != "deleted")
    if organization_id is not None:
        ver_stmt = ver_stmt.where(Document.organization_id == organization_id)
        doc_stmt = doc_stmt.where(Document.organization_id == organization_id)
    else:
        ver_stmt = ver_stmt.where(Document.organization_id.is_(None))
        doc_stmt = doc_stmt.where(Document.organization_id.is_(None))

    ver = db.scalar(ver_stmt.order_by(DocumentVersion.created_at.desc()).limit(1))
    if ver is not None:
        doc = db.get(Document, ver.document_id)
        if doc is not None:
            return doc, ver

    doc = db.scalar(doc_stmt.limit(1))
    if doc is not None:
        latest = db.get(DocumentVersion, doc.latest_version_id) if doc.latest_version_id else None
        return doc, latest
    return None


def check_content_duplicate(
    db: Session,
    content_hash: str,
    *,
    organization_id: str | None = None,
) -> tuple[Document, DocumentVersion | None] | None:
    """Level 2 duplicate detection: normalized extracted text content hash scoped strictly to organization."""
    ver_stmt = (
        select(DocumentVersion)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(DocumentVersion.content_hash == content_hash, Document.status != "deleted")
    )
    doc_stmt = select(Document).where(Document.content_hash == content_hash, Document.status != "deleted")
    if organization_id is not None:
        ver_stmt = ver_stmt.where(Document.organization_id == organization_id)
        doc_stmt = doc_stmt.where(Document.organization_id == organization_id)
    else:
        ver_stmt = ver_stmt.where(Document.organization_id.is_(None))
        doc_stmt = doc_stmt.where(Document.organization_id.is_(None))

    ver = db.scalar(ver_stmt.order_by(DocumentVersion.created_at.desc()).limit(1))
    if ver is not None:
        doc = db.get(Document, ver.document_id)
        if doc is not None:
            return doc, ver

    doc = db.scalar(doc_stmt.limit(1))
    if doc is not None:
        latest = db.get(DocumentVersion, doc.latest_version_id) if doc.latest_version_id else None
        return doc, latest
    return None


def find_similar_or_matching_document(
    db: Session,
    filename: str,
    extracted_text: str,
    file_hash: str,
    content_hash: str,
    *,
    organization_id: str | None = None,
) -> dict[str, Any]:
    """Run all 3 duplicate detection levels strictly scoped to ONE organization.

    Returns dict with keys:
      - status: 'unique' | 'exact_duplicate' | 'content_duplicate' | 'modified_existing' | 'near_duplicate'
      - message: user-friendly message
      - matched_document_id / matched_document_name / matched_version_id / matched_version_number
      - similarity: float (0.0-1.0)
      - diff_preview: optional diff dict vs matched latest version
    """
    settings = get_settings()

    # Level 1: Exact file hash within this organization only
    exact = check_exact_file_duplicate(db, file_hash, organization_id=organization_id)
    if exact is not None:
        doc, ver = exact
        return {
            "status": "exact_duplicate",
            "message": "This document already exists in your organization.",
            "matched_document_id": doc.id,
            "matched_document_name": doc.document_name or doc.filename,
            "matched_version_id": ver.id if ver else doc.latest_version_id,
            "matched_version_number": ver.version_number if ver else doc.latest_version_number,
            "similarity": 1.0,
            "diff_preview": None,
        }

    # Level 2: Normalized text hash within this organization only (catches renamed files or re-saved PDF metadata)
    content_dup = check_content_duplicate(db, content_hash, organization_id=organization_id)
    if content_dup is not None:
        doc, ver = content_dup
        return {
            "status": "content_duplicate",
            "message": "This document already exists in your organization.",
            "matched_document_id": doc.id,
            "matched_document_name": doc.document_name or doc.filename,
            "matched_version_id": ver.id if ver else doc.latest_version_id,
            "matched_version_number": ver.version_number if ver else doc.latest_version_number,
            "similarity": 1.0,
            "diff_preview": None,
        }

    # Level 3: Same document name family OR high content overlap within THIS organization only
    upload_stem = _normalize_doc_stem(filename)
    docs_stmt = select(Document).where(Document.status != "deleted")
    if organization_id is not None:
        docs_stmt = docs_stmt.where(Document.organization_id == organization_id)
    else:
        docs_stmt = docs_stmt.where(Document.organization_id.is_(None))
    docs = list(db.scalars(docs_stmt).all())
    best_match: dict[str, Any] | None = None
    best_score = 0.0

    for doc in docs:
        latest = db.get(DocumentVersion, doc.latest_version_id) if doc.latest_version_id else None
        existing_text = (latest.extracted_text if latest else "") or ""
        doc_stem = _normalize_doc_stem(doc.document_name or doc.filename)
        same_family = bool(upload_stem and doc_stem and upload_stem == doc_stem)

        j_score = _token_jaccard(extracted_text, existing_text) if existing_text else 0.0
        s_score = _shingle_similarity(extracted_text, existing_text) if existing_text else 0.0
        content_sim = round(max(j_score, s_score * 0.9 + j_score * 0.1), 4)

        if same_family and content_sim >= 0.25:
            diff = compare_texts(
                existing_text,
                extracted_text,
                old_label=f"V{latest.version_number if latest else 1}",
                new_label=f"V{(latest.version_number if latest else 1) + 1}",
            )
            return {
                "status": "modified_existing",
                "message": "Changes detected. Create a new version?",
                "matched_document_id": doc.id,
                "matched_document_name": doc.document_name or doc.filename,
                "matched_version_id": latest.id if latest else None,
                "matched_version_number": latest.version_number if latest else 1,
                "similarity": content_sim,
                "diff_preview": diff,
            }

        if same_family and existing_text:
            diff = compare_texts(
                existing_text,
                extracted_text,
                old_label=f"V{latest.version_number if latest else 1}",
                new_label=f"V{(latest.version_number if latest else 1) + 1}",
            )
            return {
                "status": "modified_existing",
                "message": "Changes detected. Create a new version?",
                "matched_document_id": doc.id,
                "matched_document_name": doc.document_name or doc.filename,
                "matched_version_id": latest.id if latest else None,
                "matched_version_number": latest.version_number if latest else 1,
                "similarity": content_sim,
                "diff_preview": diff,
            }

        if content_sim >= max(0.55, settings.rag_near_duplicate_threshold - 0.15) and content_sim > best_score:
            best_score = content_sim
            diff = compare_texts(
                existing_text,
                extracted_text,
                old_label=f"V{latest.version_number if latest else 1}",
                new_label=f"V{(latest.version_number if latest else 1) + 1}",
            )
            best_match = {
                "status": "near_duplicate",
                "message": "A similar document already exists. Please review before uploading.",
                "matched_document_id": doc.id,
                "matched_document_name": doc.document_name or doc.filename,
                "matched_version_id": latest.id if latest else None,
                "matched_version_number": latest.version_number if latest else 1,
                "similarity": content_sim,
                "diff_preview": diff,
            }

    if best_match is not None:
        return best_match

    return {
        "status": "unique",
        "message": "New unique document.",
        "matched_document_id": None,
        "matched_document_name": None,
        "matched_version_id": None,
        "matched_version_number": None,
        "similarity": 0.0,
        "diff_preview": None,
    }


def get_next_version_number(db: Session, document_id: str) -> int:
    """Compute the next version number safely inside a DB transaction."""
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect == "postgresql":
        # Row-level lock on parent document prevents race conditions on simultaneous uploads
        db.execute(select(Document).where(Document.id == document_id).with_for_update()).scalar_one_or_none()
    current_max = db.scalar(
        select(func.max(DocumentVersion.version_number)).where(DocumentVersion.document_id == document_id)
    )
    return int(current_max or 0) + 1


def compare_document_versions(
    db: Session,
    document_id: str,
    version_a_id: str,
    version_b_id: str,
) -> dict[str, Any]:
    va = db.get(DocumentVersion, version_a_id)
    vb = db.get(DocumentVersion, version_b_id)
    if va is None or vb is None or va.document_id != document_id or vb.document_id != document_id:
        from app.core.exceptions import NotFoundError
        raise NotFoundError("One or both document versions could not be found.", code="version_not_found")
    doc = db.get(Document, document_id)
    # Order chronologically if needed for clarity
    diff = compare_texts(
        va.extracted_text or "",
        vb.extracted_text or "",
        old_label=f"V{va.version_number}",
        new_label=f"V{vb.version_number}",
    )
    return {
        "document_id": document_id,
        "document_name": (doc.document_name or doc.filename) if doc else "",
        "version_a": {
            "id": va.id,
            "version_number": va.version_number,
            "original_filename": va.original_filename,
            "created_at": va.created_at.isoformat() if va.created_at else None,
        },
        "version_b": {
            "id": vb.id,
            "version_number": vb.version_number,
            "original_filename": vb.original_filename,
            "created_at": vb.created_at.isoformat() if vb.created_at else None,
        },
        **diff,
    }
