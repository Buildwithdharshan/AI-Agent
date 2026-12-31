from __future__ import annotations

import hashlib
import io
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.core.config import get_settings
from app.core.exceptions import ValidationAppError

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}


@dataclass
class ExtractedPage:
    text: str
    page_number: int | None = None
    used_ocr: bool = False
    quality_score: float = 1.0
    quality_label: str = "high"  # high | medium | low
    warnings: list[str] = field(default_factory=list)
    tables_found: int = 0


@dataclass
class ExtractionReport:
    pages: list[ExtractedPage]
    total_pages: int
    ocr_pages: int
    processing_method: str  # text | ocr | mixed
    overall_quality: float
    overall_quality_label: str
    quality_warnings: list[dict[str, Any]]
    cleaned_text: str
    content_hash: str
    headings_detected: list[str]
    steps: list[dict[str, str]]


@dataclass
class ProcessedChunk:
    chunk_index: int
    content: str
    token_estimate: int
    page_number: int | None = None
    section_title: str | None = None
    quality_score: float = 1.0


def validate_upload_file(filename: str, size_bytes: int, content: bytes | None = None) -> str:
    """Validate filename extension, file size, and optional magic-byte header."""
    settings = get_settings()
    if not filename or len(filename.strip()) == 0:
        raise ValidationAppError("Uploaded file must have a valid filename.", code="invalid_filename")

    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValidationAppError(
            f"Unsupported file type '{suffix or 'unknown'}'. Allowed types: PDF, DOCX, TXT.",
            code="unsupported_file_type",
        )

    if size_bytes <= 0:
        raise ValidationAppError("Uploaded file is empty.", code="empty_file")

    if size_bytes > settings.max_upload_size_bytes:
        raise ValidationAppError(
            f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB.",
            code="file_too_large",
        )

    ft = suffix.lstrip(".")
    if content is not None:
        if ft == "pdf" and not content.lstrip()[:16].startswith(b"%PDF-"):
            raise ValidationAppError(
                "This file does not appear to be a valid PDF document.",
                code="invalid_pdf_magic",
            )
        if ft == "docx" and not (content[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            raise ValidationAppError(
                "This file does not appear to be a valid Word (.docx) document.",
                code="invalid_docx_magic",
            )

    return ft


def sanitize_filename(filename: str) -> str:
    """Keep only a safe basename for display and storage metadata."""
    name = Path(filename).name
    name = re.sub(r"[^\w.\- ()]", "_", name).strip()
    return name[:200] or "document"


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def normalize_for_content_hash(text: str) -> str:
    """Canonicalize extracted text so metadata/whitespace/casing noise doesn't change the hash."""
    if not text:
        return ""
    s = text.lower()
    # Remove standalone page number markers
    s = re.sub(r"\bpage\s+\d+(?:\s+of\s+\d+)?\b", " ", s)
    # Remove punctuation differences that happen during PDF re-saves
    s = re.sub(r"[^\w\s]", " ", s)
    # Collapse all whitespace
    s = re.sub(r"\s+", " ", s).strip()
    return s


def compute_content_hash(text: str) -> str:
    normalized = normalize_for_content_hash(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ---- Text Cleaning & OCR Noise Removal ----

_PAGE_NUM_LINE_RE = re.compile(
    r"^\s*(?:page\s+\d+(?:\s*(?:of|/)\s*\d+)?|[-–—•·|*\s]*\d{1,4}[-–—•·|*\s]*)\s*$",
    re.IGNORECASE,
)

# Very short OCR garbage fragments like ". =i", "a ' bs", "! |", "ay", "ui lh"
_NOISE_PUNCT_ONLY_RE = re.compile(r"^[\s\W_]+$")
_COMMON_KEEP_SHORT = {
    "a", "i", "an", "as", "at", "be", "by", "do", "go", "if", "in", "is", "it",
    "me", "my", "no", "of", "on", "or", "so", "to", "up", "us", "we",
    "hr", "it", "id", "mr", "ms", "dr", "no", "ok", "pm", "am", "cv", "qa", "ai", "v1", "v2", "v3",
}


def _is_ocr_noise_line(line: str) -> bool:
    """Conservatively identify meaningless OCR artifact lines without dropping real content.

    Never drops lines with dates, numbers >= 2 digits, currency, emails, URLs, or normal words.
    """
    stripped = line.strip()
    if not stripped:
        return False

    # Pure punctuation / symbol noise (keep markdown table separators like | --- | --- |)
    if _NOISE_PUNCT_ONLY_RE.match(stripped):
        return True

    # Never drop lines that contain meaningful numeric codes/dates/amounts/emails/tables
    if "|" in stripped and len(stripped) >= 6:
        return False
    if re.search(r"\d{2,}|[$€£₹%]|@|https?://|\b(?:19|20)\d{2}\b", stripped):
        return False

    tokens = stripped.split()
    # Very short 1-token artifact (e.g., "CS", "ma", "ri", "bs")
    if len(tokens) == 1:
        tok = tokens[0]
        alnum = re.sub(r"[^A-Za-z0-9]", "", tok)
        if len(alnum) <= 2 and alnum.lower() not in _COMMON_KEEP_SHORT:
            # Keep single-letter/roman headings like "1.", "I", "A:" only if formatted as label
            if re.match(r"^(?:\d+|[IVX]+)[.)]?$", tok):
                return False
            # Reject stray 1-2 char OCR debris without vowels or punctuation
            if len(alnum) <= 2 and not re.search(r"[:.)]$", tok):
                return True
        # Garbage mixed symbols inside tiny word (e.g., "=i", "'bs", "a'")
        if len(tok) <= 4 and re.search(r"[^A-Za-z0-9.,:;!?()'\"-]", tok):
            return True
        return False

    # Short line (<= 3 tokens, <= 14 chars) where most tokens are 1-2 char fragments or symbols
    if len(tokens) <= 3 and len(stripped) <= 14:
        alpha_tokens = [re.sub(r"[^A-Za-z]", "", t) for t in tokens]
        symbol_count = sum(1 for ch in stripped if not ch.isalnum() and ch != " ")
        hard_symbol_count = sum(1 for ch in stripped if not ch.isalnum() and ch not in " -.,:")
        tiny_tokens = sum(1 for t in alpha_tokens if len(t) <= 2)
        if (hard_symbol_count >= 1 and tiny_tokens >= len(tokens) - 1 and len(stripped) <= 8) or (
            symbol_count >= 2 and tiny_tokens >= len(tokens) - 1
        ):
            return True
        if all(len(t) <= 2 for t in alpha_tokens) and len(tokens) >= 2:
            # Lines like "ui lh" or "a ' bs"
            if not all(t.lower() in _COMMON_KEEP_SHORT for t in alpha_tokens if t):
                return True

    return False


def _clean_inline_ocr_trailing_noise(line: str) -> str:
    """Trim obvious trailing 1-2 char OCR border debris (e.g. 'Dharshan S <', 'A Grade. ri')."""
    # Strip trailing isolated stray punctuation like " <", " >", " |", " ~", " `"
    line = re.sub(r"\s+[<>~`|\\^_]+\s*$", "", line)
    return line


def clean_text(text: str, strip_ocr_noise: bool = False) -> str:
    """Normalize Unicode, whitespace, control characters, and hyphenated line breaks."""
    if not text:
        return ""
    # Remove null bytes, replacement characters, and non-printable control chars
    text = text.replace("\x00", "").replace("\ufffd", "")
    # Normalize smart quotes and exotic spaces
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Fix common PDF hyphenation across line breaks (word-\ncontinuation -> wordcontinuation)
    text = re.sub(r"([A-Za-z])-\n([A-Za-z])", r"\1\2", text)

    cleaned_lines: list[str] = []
    for raw_line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            cleaned_lines.append("")
            continue
        if strip_ocr_noise:
            line = _clean_inline_ocr_trailing_noise(line)
            if _is_ocr_noise_line(line):
                continue
        cleaned_lines.append(line)

    result = "\n".join(cleaned_lines)
    # Collapse 3+ newlines into paragraph breaks
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def _strip_repeated_headers_footers(pages: list[ExtractedPage]) -> list[ExtractedPage]:
    """Remove repeated headers, footers, and standalone page numbers across multi-page docs."""
    if not pages:
        return pages

    # Strip standalone page number lines on every page
    for p in pages:
        kept = []
        for ln in p.text.split("\n"):
            if _PAGE_NUM_LINE_RE.match(ln):
                continue
            kept.append(ln)
        p.text = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()

    if len(pages) < 3:
        return pages

    # Count normalized first/last 2 non-empty lines appearing across >= 60% of pages
    edge_counter: Counter[str] = Counter()
    for p in pages:
        non_empty = [ln.strip() for ln in p.text.split("\n") if ln.strip()]
        candidates = set()
        for ln in non_empty[:2] + non_empty[-2:]:
            if 2 <= len(ln) <= 90:
                candidates.add(ln.lower())
        for c in candidates:
            edge_counter[c] += 1

    threshold = max(3, int(len(pages) * 0.6))
    repeated = {line for line, cnt in edge_counter.items() if cnt >= threshold}
    if not repeated:
        return pages

    for p in pages:
        kept = [ln for ln in p.text.split("\n") if ln.strip().lower() not in repeated]
        p.text = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return pages


# ---- Quality Scoring ----

def compute_page_quality(text: str, page_number: int | None = None, used_ocr: bool = False) -> tuple[float, str, list[str]]:
    """Estimate text extraction quality (0.0–1.0) and report actionable warnings."""
    warnings: list[str] = []
    stripped = (text or "").strip()
    if not stripped:
        return 0.0, "low", [f"Page {page_number or '?'}: No readable text extracted."]

    total_chars = len(stripped)
    non_space = [c for c in stripped if not c.isspace()]
    if not non_space:
        return 0.0, "low", [f"Page {page_number or '?'}: Blank page."]

    alnum_count = sum(1 for c in non_space if c.isalnum())
    alnum_ratio = alnum_count / len(non_space)

    # Check weird symbols (excluding standard punctuation and markdown table pipes)
    weird_count = sum(
        1 for c in non_space if not c.isalnum() and c not in ".,;:!?'\"-()[]{}|/%$€£₹@#&*+=<>~_"
    )
    weird_ratio = weird_count / len(non_space)

    # Check ratio of sane words (length >= 2 and mostly alphabetic/numeric)
    words = [w.strip(".,;:!?'\"()[]{}") for w in stripped.split()]
    words = [w for w in words if w]
    sane_words = [
        w for w in words
        if (len(w) >= 2 and sum(c.isalnum() for c in w) / len(w) >= 0.75)
        or re.match(r"^\d+$", w)
        or w.lower() in _COMMON_KEEP_SHORT
    ]
    word_quality = len(sane_words) / len(words) if words else 0.0

    # Check average word length sanity (gibberish OCR often has lots of 1-char tokens)
    avg_len = sum(len(w) for w in words) / len(words) if words else 0.0
    len_score = 1.0 if 3.2 <= avg_len <= 10.5 else (0.7 if 2.4 <= avg_len <= 14.0 else 0.35)

    # Short text penalty (might be sparse cover page or failed scan)
    volume_score = 1.0 if total_chars >= 120 else (0.8 if total_chars >= 40 else 0.45)

    score = (
        0.30 * alnum_ratio
        + 0.35 * word_quality
        + 0.15 * max(0.0, 1.0 - weird_ratio * 6.0)
        + 0.10 * len_score
        + 0.10 * volume_score
    )
    score = round(max(0.0, min(1.0, score)), 3)

    if score >= 0.72:
        label = "high"
    elif score >= 0.45:
        label = "medium"
    else:
        label = "low"

    pg = page_number if page_number is not None else "?"
    if word_quality < 0.60:
        warnings.append(f"Page {pg}: Contains possible noisy or garbled text fragments.")
    if alnum_ratio < 0.65:
        warnings.append(f"Page {pg}: High symbol/punctuation noise detected.")
    if total_chars < 40 and not used_ocr:
        warnings.append(f"Page {pg}: Very little selectable text found — scan reader (OCR) may improve it.")
    if label == "low" and not warnings:
        warnings.append(f"Page {pg}: Low extraction quality detected.")

    return score, label, warnings


# ---- Structure & Table Detection ----

def _format_table_as_markdown(rows: list[list[Any]]) -> str:
    cleaned_rows: list[list[str]] = []
    for row in rows:
        vals = [re.sub(r"\s+", " ", str(cell or "")).strip().replace("|", "\\|") for cell in row]
        if any(vals):
            cleaned_rows.append(vals)
    if not cleaned_rows:
        return ""
    col_count = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
    header = "| " + " | ".join(padded[0]) + " |"
    sep = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join([header, sep, *body])


def _extract_pdf_page_structured(page: Any) -> tuple[str, int]:
    """Extract PDF page text preserving reading order, columns, and table structure via PyMuPDF."""
    tables_md: list[str] = []
    table_bboxes: list[tuple[float, float, float, float]] = []

    try:
        finder = page.find_tables()
        if finder and getattr(finder, "tables", None):
            for tbl in finder.tables:
                try:
                    data = tbl.extract()
                    if data and len(data) >= 2:
                        md = _format_table_as_markdown(data)
                        if md:
                            tables_md.append(md)
                            table_bboxes.append(tuple(tbl.bbox))
                except Exception:
                    continue
    except Exception:
        pass

    def _inside_table(bbox: tuple[float, float, float, float]) -> bool:
        x0, y0, x1, y1 = bbox
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        for tx0, ty0, tx1, ty1 in table_bboxes:
            if tx0 - 2 <= cx <= tx1 + 2 and ty0 - 2 <= cy <= ty1 + 2:
                return True
        return False

    try:
        blocks = page.get_text("blocks") or []
    except Exception:
        raw = page.get_text("text") or ""
        return (raw + ("\n\n" + "\n\n".join(tables_md) if tables_md else "")).strip(), len(tables_md)

    text_blocks = []
    for b in blocks:
        # PyMuPDF block tuple: (x0, y0, x1, y1, text, block_no, block_type)
        if len(b) >= 7 and b[6] != 0:
            continue
        bx0, by0, bx1, by1, btext = b[0], b[1], b[2], b[3], (b[4] or "").strip()
        if not btext:
            continue
        if table_bboxes and _inside_table((bx0, by0, bx1, by1)):
            continue
        text_blocks.append((bx0, by0, bx1, by1, btext))

    # Simple 2-column detection: if >= 3 blocks lie cleanly on left & right halves without spanning center
    page_w = float(page.rect.width or 612.0)
    mid_x = page_w * 0.5
    left_blocks = [b for b in text_blocks if b[2] <= mid_x + 15]
    right_blocks = [b for b in text_blocks if b[0] >= mid_x - 15]
    spanning = [b for b in text_blocks if b[0] < mid_x - 15 and b[2] > mid_x + 15]

    if len(left_blocks) >= 2 and len(right_blocks) >= 2 and len(spanning) <= max(2, len(text_blocks) // 4):
        spanning_top = sorted([b for b in spanning if b[1] < min(lb[1] for lb in left_blocks + right_blocks)], key=lambda b: b[1])
        spanning_rest = sorted([b for b in spanning if b not in spanning_top], key=lambda b: b[1])
        ordered = (
            spanning_top
            + sorted(left_blocks, key=lambda b: (b[1], b[0]))
            + sorted(right_blocks, key=lambda b: (b[1], b[0]))
            + spanning_rest
        )
    else:
        ordered = sorted(text_blocks, key=lambda b: (round(b[1] / 6) * 6, b[0]))

    parts = [b[4] for b in ordered]
    if tables_md:
        parts.extend(tables_md)
    return "\n\n".join(parts), len(tables_md)


_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s+.+|\d+(?:\.\d+)*[.)]\s+[A-Z][^\n]{2,90}|(?:SECTION|CHAPTER|ARTICLE|PART)\s+\w+[:.\-\s]*[^\n]{0,80}|[A-Z][A-Z0-9\s,&/\-()]{3,70})$"
)


def _detect_heading(line: str) -> str | None:
    s = line.strip()
    if not s or len(s) < 3 or len(s) > 100:
        return None
    if s.startswith("|") or s.endswith(".") and len(s) > 55:
        return None
    if s.startswith("#"):
        return s.lstrip("#").strip()[:160]
    if _HEADING_RE.match(s) and re.search(r"[A-Za-z]{3,}", s):
        return s.rstrip(":")[:160]
    return None


def extract_pages_with_report(
    content: bytes,
    file_type: str,
    *,
    force_ocr: bool = False,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> ExtractionReport:
    """Extract cleaned, structured text pages with quality scoring and OCR fallback."""
    settings = get_settings()
    ft = file_type.lower().lstrip(".")
    pages: list[ExtractedPage] = []
    ocr_pages = 0
    total_pages = 0
    steps: list[dict[str, str]] = [
        {"stage": "upload", "status": "done", "detail": f"Validated .{ft} ({len(content)} bytes)"}
    ]

    if progress_cb:
        progress_cb("extracting", 30, f"Extracting text from {ft.upper()} file...")

    if ft == "txt":
        for encoding in ("utf-8", "utf-8-sig", "latin-1"):
            try:
                decoded = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            decoded = content.decode("utf-8", errors="replace")
        cleaned = clean_text(decoded)
        total_pages = 1
        if cleaned:
            q, ql, qw = compute_page_quality(cleaned, 1, used_ocr=False)
            pages.append(ExtractedPage(text=cleaned, page_number=1, used_ocr=False, quality_score=q, quality_label=ql, warnings=qw))
        steps.append({"stage": "extract", "status": "done", "detail": "Extracted plain text"})

    elif ft == "pdf":
        from app.services.ocr_service import (
            extract_text_from_embedded_images_ocr,
            extract_text_from_pdf_page_ocr,
            get_ocr_capabilities,
            pdf_page_has_meaningful_images,
        )

        try:
            import pymupdf

            pdf_doc = pymupdf.open(stream=content, filetype="pdf")
        except Exception as exc:
            # Fallback to pypdf if PyMuPDF fails
            logger.warning("PyMuPDF open failed (%s); falling back to pypdf", exc)
            pdf_doc = None

        ocr_error: Exception | None = None

        if pdf_doc is not None:
            try:
                total_pages = len(pdf_doc)
                for idx in range(total_pages):
                    page_num = idx + 1
                    if progress_cb and total_pages > 0:
                        pct = 30 + int((page_num / total_pages) * 12)
                        progress_cb("extracting", min(42, pct), f"Extracting page {page_num} of {total_pages}...")

                    if force_ocr:
                        try:
                            ocr_raw = extract_text_from_pdf_page_ocr(content, idx)
                            ocr_clean = clean_text(ocr_raw, strip_ocr_noise=True)
                            if ocr_clean:
                                pages.append(ExtractedPage(text=ocr_clean, page_number=page_num, used_ocr=True))
                                ocr_pages += 1
                                continue
                        except Exception as exc:
                            ocr_error = exc

                    page = pdf_doc.load_page(idx)
                    raw_structured, tables_found = _extract_pdf_page_structured(page)
                    cleaned = clean_text(raw_structured, strip_ocr_noise=False)
                    has_images = pdf_page_has_meaningful_images(content, idx)

                    if len(cleaned) >= settings.ocr_min_text_chars_per_page:
                        combined = cleaned
                        used_ocr = False
                        if has_images:
                            # Only OCR embedded images if text is sparse relative to likely scan/certificate
                            if len(cleaned) < 200:
                                img_ocr_raw = extract_text_from_embedded_images_ocr(content, idx)
                                img_ocr_clean = clean_text(img_ocr_raw, strip_ocr_noise=True)
                                if img_ocr_clean and img_ocr_clean.lower() not in cleaned.lower():
                                    combined = f"{cleaned}\n\n{img_ocr_clean}"
                                    used_ocr = True
                                    ocr_pages += 1
                        pages.append(ExtractedPage(text=combined, page_number=page_num, used_ocr=used_ocr, tables_found=tables_found))
                    else:
                        # Scanned/image-only page -> run OCR fallback
                        try:
                            ocr_raw = extract_text_from_pdf_page_ocr(content, idx)
                            ocr_clean = clean_text(ocr_raw, strip_ocr_noise=True)
                            if ocr_clean:
                                pages.append(ExtractedPage(text=ocr_clean, page_number=page_num, used_ocr=True, tables_found=tables_found))
                                ocr_pages += 1
                            elif cleaned:
                                pages.append(ExtractedPage(text=cleaned, page_number=page_num, used_ocr=False, tables_found=tables_found))
                        except Exception as exc:
                            ocr_error = exc
                            if cleaned:
                                pages.append(ExtractedPage(text=cleaned, page_number=page_num, used_ocr=False, tables_found=tables_found))
            finally:
                pdf_doc.close()
        else:
            from pypdf import PdfReader

            try:
                reader = PdfReader(io.BytesIO(content))
                total_pages = len(reader.pages)
            except Exception as exc:
                raise ValidationAppError(f"Could not read PDF file: {exc}", code="pdf_parse_error") from exc
            for idx, page in enumerate(reader.pages, start=1):
                cleaned = clean_text(page.extract_text() or "")
                if cleaned:
                    pages.append(ExtractedPage(text=cleaned, page_number=idx, used_ocr=False))

        if ocr_pages > 0:
            steps.append(
                {
                    "stage": "ocr",
                    "status": "done",
                    "detail": f"Applied scan reader (OCR) on {ocr_pages} of {total_pages} page(s)",
                }
            )
        elif ocr_error is not None and not pages:
            caps = get_ocr_capabilities()
            if not caps["ocr_ready"]:
                raise ocr_error
            raise ValidationAppError(
                f"No readable text found even after OCR attempt: {ocr_error}",
                code="no_extractable_text",
            )
        steps.append(
            {
                "stage": "extract",
                "status": "done",
                "detail": f"Extracted text from {len(pages)}/{total_pages} page(s)",
            }
        )

    elif ft == "docx":
        try:
            from docx import Document as DocxDocument
        except ImportError as exc:
            raise ValidationAppError(
                "python-docx is not installed for DOCX extraction.", code="missing_docx_lib"
            ) from exc

        try:
            doc = DocxDocument(io.BytesIO(content))
            parts: list[str] = []
            tables_found = 0
            for p in doc.paragraphs:
                txt = p.text.strip()
                if not txt:
                    continue
                style_name = (p.style.name or "").lower() if p.style else ""
                if "heading" in style_name:
                    parts.append(f"## {txt}")
                else:
                    parts.append(txt)
            for table in doc.tables:
                rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
                md = _format_table_as_markdown(rows)
                if md:
                    parts.append(md)
                    tables_found += 1
            cleaned = clean_text("\n\n".join(parts))
            total_pages = 1
            if cleaned:
                pages.append(ExtractedPage(text=cleaned, page_number=1, used_ocr=False, tables_found=tables_found))
            steps.append({"stage": "extract", "status": "done", "detail": "Extracted DOCX paragraphs & tables"})
        except Exception as exc:
            raise ValidationAppError(f"Could not read DOCX file: {exc}", code="docx_parse_error") from exc
    else:
        raise ValidationAppError(f"Unsupported file type: {file_type}", code="unsupported_file_type")

    if not pages:
        raise ValidationAppError(
            "No readable text could be extracted from the uploaded document. Scanned/image-only PDFs require OCR.",
            code="no_extractable_text",
        )

    # Stage: Cleaning repeated headers/footers & computing page quality
    if progress_cb:
        progress_cb("cleaning", 45, "Cleaning extracted text and removing noise...")
    pages = _strip_repeated_headers_footers(pages)
    # Remove any pages that became empty after header/footer stripping
    pages = [p for p in pages if p.text.strip()]
    if not pages:
        raise ValidationAppError(
            "No meaningful text remained after cleaning the document.",
            code="no_extractable_text",
        )

    if progress_cb:
        progress_cb("structuring", 55, "Detecting pages, headings, tables, and quality...")

    quality_warnings: list[dict[str, Any]] = []
    headings: list[str] = []
    for p in pages:
        q_score, q_label, q_warns = compute_page_quality(p.text, p.page_number, used_ocr=p.used_ocr)
        p.quality_score = q_score
        p.quality_label = q_label
        p.warnings = q_warns
        if q_warns:
            quality_warnings.append(
                {
                    "page_number": p.page_number,
                    "quality_score": q_score,
                    "quality_label": q_label,
                    "messages": q_warns,
                }
            )
        for line in p.text.split("\n"):
            h = _detect_heading(line)
            if h and h not in headings:
                headings.append(h)

    overall_q = round(sum(p.quality_score for p in pages) / len(pages), 3)
    if overall_q >= 0.72:
        overall_label = "high"
    elif overall_q >= 0.45:
        overall_label = "medium"
    else:
        overall_label = "low"

    if ocr_pages == 0:
        method = "text"
    elif ocr_pages == len(pages):
        method = "ocr"
    else:
        method = "mixed"

    full_cleaned = "\n\n".join(p.text for p in pages if p.text.strip())
    c_hash = compute_content_hash(full_cleaned)

    return ExtractionReport(
        pages=pages,
        total_pages=max(total_pages, len(pages)),
        ocr_pages=ocr_pages,
        processing_method=method,
        overall_quality=overall_q,
        overall_quality_label=overall_label,
        quality_warnings=quality_warnings,
        cleaned_text=full_cleaned,
        content_hash=c_hash,
        headings_detected=headings[:60],
        steps=steps,
    )


def extract_pages(content: bytes, file_type: str) -> list[ExtractedPage]:
    """Backward-compatible wrapper returning extracted pages list."""
    return extract_pages_with_report(content, file_type).pages


def _estimate_tokens(text: str) -> int:
    # Approximate token count (~1.3 tokens/word or ~4 chars/token)
    return max(1, len(text) // 4)


def _is_low_signal_chunk(text: str) -> bool:
    """Filter out chunks that contain almost pure noise/punctuation."""
    stripped = text.strip()
    if len(stripped) < 12:
        return True
    alnum = sum(1 for c in stripped if c.isalnum())
    return (alnum / len(stripped)) < 0.35


def chunk_pages(
    pages: list[ExtractedPage],
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[ProcessedChunk]:
    """Split extracted pages into structure-aware overlapping chunks preserving headings & sentences."""
    settings = get_settings()
    size = chunk_size if chunk_size is not None else settings.rag_chunk_size
    overlap = chunk_overlap if chunk_overlap is not None else settings.rag_chunk_overlap

    if size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0 or overlap >= size:
        raise ValueError("chunk_overlap must be >= 0 and < chunk_size")

    chunks: list[ProcessedChunk] = []
    chunk_index = 0
    current_heading: str | None = None

    for page in pages:
        text = page.text.strip()
        if not text:
            continue

        # Build paragraph list carrying forward detected heading context
        paragraphs: list[tuple[str | None, str]] = []
        for raw_para in re.split(r"\n{2,}", text):
            para = raw_para.strip()
            if not para:
                continue
            first_line = para.split("\n", 1)[0].strip()
            detected = _detect_heading(first_line)
            if detected:
                current_heading = detected
            paragraphs.append((current_heading, para))

        # Pack paragraphs cleanly up to `size` chars with overlap
        buffer = ""
        buffer_heading: str | None = current_heading

        def _flush(buf: str, heading: str | None) -> None:
            nonlocal chunk_index
            piece = buf.strip()
            if not piece or _is_low_signal_chunk(piece):
                return
            chunks.append(
                ProcessedChunk(
                    chunk_index=chunk_index,
                    content=piece,
                    token_estimate=_estimate_tokens(piece),
                    page_number=page.page_number,
                    section_title=heading,
                    quality_score=page.quality_score,
                )
            )
            chunk_index += 1

        for p_heading, para in paragraphs:
            if not buffer:
                buffer_heading = p_heading
            # If single paragraph fits cleanly
            candidate = f"{buffer}\n\n{para}" if buffer else para
            if len(candidate) <= size:
                buffer = candidate
                continue

            # Flush existing buffer first if non-empty
            if buffer:
                _flush(buffer, buffer_heading)
                # Keep overlap tail from previous buffer
                if overlap > 0 and len(buffer) > overlap:
                    tail = buffer[-overlap:]
                    cut_space = tail.find(" ")
                    tail = tail[cut_space + 1 :].strip() if cut_space != -1 else tail.strip()
                else:
                    tail = ""
                buffer = f"{tail}\n\n{para}".strip() if (tail and len(tail) + len(para) + 2 <= size) else ""
                buffer_heading = p_heading
                if buffer:
                    continue

            # Paragraph itself is larger than `size` -> split cleanly at sentence/word boundaries
            start = 0
            n = len(para)
            while start < n:
                end = min(start + size, n)
                if end < n:
                    window_start = start + int(size * 0.6)
                    cut = -1
                    for sep in ("\n", ". ", "? ", "! ", "; ", " "):
                        pos = para.rfind(sep, window_start, end)
                        if pos != -1:
                            cut = pos + len(sep)
                            break
                    if cut != -1 and cut > start:
                        end = cut
                piece = para[start:end].strip()
                _flush(piece, p_heading)
                if end >= n:
                    break
                next_start = end - overlap
                if next_start <= start:
                    next_start = end
                start = next_start
            buffer = ""

        if buffer:
            _flush(buffer, buffer_heading)

    # Safety fallback: if noise filter dropped everything on a tiny valid txt note
    if not chunks:
        for page in pages:
            piece = page.text.strip()
            if piece:
                chunks.append(
                    ProcessedChunk(
                        chunk_index=chunk_index,
                        content=piece,
                        token_estimate=_estimate_tokens(piece),
                        page_number=page.page_number,
                        section_title=current_heading,
                        quality_score=page.quality_score,
                    )
                )
                chunk_index += 1

    return chunks
