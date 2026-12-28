from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings
from app.core.exceptions import ValidationAppError

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}


@dataclass
class ExtractedPage:
    text: str
    page_number: int | None = None
    used_ocr: bool = False


@dataclass
class ExtractionReport:
    pages: list[ExtractedPage]
    total_pages: int
    ocr_pages: int
    processing_method: str  # text | ocr | mixed
    steps: list[dict[str, str]]


@dataclass
class ProcessedChunk:
    chunk_index: int
    content: str
    token_estimate: int
    page_number: int | None = None


def validate_upload_file(filename: str, size_bytes: int) -> str:
    """Validate uploaded filename extension and file size; return normalized file_type."""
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

    return suffix.lstrip(".")


def sanitize_filename(filename: str) -> str:
    """Keep only a safe basename for display and storage metadata."""
    name = Path(filename).name
    name = re.sub(r"[^\w.\- ()]", "_", name).strip()
    return name[:200] or "document"


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def clean_text(text: str) -> str:
    """Normalize whitespace, control characters, and hyphenated line breaks."""
    # Remove null bytes and non-printable control chars except newline/tab
    text = text.replace("\x00", "")
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Fix common PDF hyphenation across line breaks (word-\ncontinuation -> wordcontinuation)
    text = re.sub(r"([A-Za-z])-\n([A-Za-z])", r"\1\2", text)
    # Collapse horizontal whitespace
    text = re.sub(r"[ \t]+", " ", text)
    # Collapse 3+ newlines into paragraph breaks
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pages_with_report(content: bytes, file_type: str) -> ExtractionReport:
    """Extract cleaned text pages from PDF, DOCX, or TXT with page-by-page OCR fallback for PDFs."""
    settings = get_settings()
    ft = file_type.lower().lstrip(".")
    pages: list[ExtractedPage] = []
    ocr_pages = 0
    total_pages = 0
    steps: list[dict[str, str]] = [
        {"stage": "upload", "status": "done", "detail": f"Validated .{ft} ({len(content)} bytes)"}
    ]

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
            pages.append(ExtractedPage(text=cleaned, page_number=1, used_ocr=False))
        steps.append({"stage": "extract", "status": "done", "detail": "Extracted plain text"})

    elif ft == "pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ValidationAppError("pypdf is not installed for PDF extraction.", code="missing_pdf_lib") from exc

        try:
            reader = PdfReader(io.BytesIO(content))
            total_pages = len(reader.pages)
        except Exception as exc:
            raise ValidationAppError(f"Could not read PDF file: {exc}", code="pdf_parse_error") from exc

        from app.services.ocr_service import extract_text_from_pdf_page_ocr, get_ocr_capabilities

        ocr_error: Exception | None = None
        for idx, page in enumerate(reader.pages, start=1):
            raw = page.extract_text() or ""
            cleaned = clean_text(raw)
            if len(cleaned) >= settings.ocr_min_text_chars_per_page:
                pages.append(ExtractedPage(text=cleaned, page_number=idx, used_ocr=False))
            else:
                # Page appears scanned / image-only -> attempt Tesseract OCR only for this page
                try:
                    ocr_raw = extract_text_from_pdf_page_ocr(content, idx - 1)
                    ocr_clean = clean_text(ocr_raw)
                    if ocr_clean:
                        pages.append(ExtractedPage(text=ocr_clean, page_number=idx, used_ocr=True))
                        ocr_pages += 1
                    elif cleaned:
                        pages.append(ExtractedPage(text=cleaned, page_number=idx, used_ocr=False))
                except Exception as exc:
                    ocr_error = exc
                    if cleaned:
                        pages.append(ExtractedPage(text=cleaned, page_number=idx, used_ocr=False))

        if ocr_pages > 0:
            steps.append(
                {
                    "stage": "ocr",
                    "status": "done",
                    "detail": f"Applied Tesseract OCR on {ocr_pages} of {total_pages} page(s)",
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
            for p in doc.paragraphs:
                if p.text.strip():
                    parts.append(p.text.strip())
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        parts.append(row_text)
            cleaned = clean_text("\n\n".join(parts))
            total_pages = 1
            if cleaned:
                pages.append(ExtractedPage(text=cleaned, page_number=1, used_ocr=False))
            steps.append({"stage": "extract", "status": "done", "detail": "Extracted DOCX paragraphs & tables"})
        except Exception as exc:
            raise ValidationAppError(f"Could not read DOCX file: {exc}", code="docx_parse_error") from exc

    else:
        raise ValidationAppError(f"Unsupported file type: {file_type}", code="unsupported_file_type")

    if not pages:
        raise ValidationAppError(
            "No readable text could be extracted from the uploaded document. Scanned/image-only PDFs require Tesseract OCR.",
            code="no_extractable_text",
        )

    if ocr_pages == 0:
        method = "text"
    elif ocr_pages == len(pages):
        method = "ocr"
    else:
        method = "mixed"

    return ExtractionReport(
        pages=pages,
        total_pages=max(total_pages, len(pages)),
        ocr_pages=ocr_pages,
        processing_method=method,
        steps=steps,
    )


def extract_pages(content: bytes, file_type: str) -> list[ExtractedPage]:
    """Backward-compatible wrapper returning extracted pages list."""
    return extract_pages_with_report(content, file_type).pages


def _estimate_tokens(text: str) -> int:
    # Approximate token count for English text (~4 chars/token)
    return max(1, len(text) // 4)


def chunk_pages(
    pages: list[ExtractedPage],
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[ProcessedChunk]:
    """Split extracted pages into overlapping chunks while preserving sentence boundaries when possible."""
    settings = get_settings()
    size = chunk_size if chunk_size is not None else settings.rag_chunk_size
    overlap = chunk_overlap if chunk_overlap is not None else settings.rag_chunk_overlap

    if size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0 or overlap >= size:
        raise ValueError("chunk_overlap must be >= 0 and < chunk_size")

    chunks: list[ProcessedChunk] = []
    chunk_index = 0

    for page in pages:
        text = page.text
        n = len(text)
        start = 0

        while start < n:
            end = min(start + size, n)
            # Prefer cutting cleanly at paragraph/sentence/word boundary if not at EOF
            if end < n:
                window_start = start + int(size * 0.6)
                cut = -1
                for sep in ("\n\n", "\n", ". ", "? ", "! ", "; ", " "):
                    pos = text.rfind(sep, window_start, end)
                    if pos != -1:
                        cut = pos + len(sep)
                        break
                if cut != -1 and cut > start:
                    end = cut

            piece = text[start:end].strip()
            if piece:
                chunks.append(
                    ProcessedChunk(
                        chunk_index=chunk_index,
                        content=piece,
                        token_estimate=_estimate_tokens(piece),
                        page_number=page.page_number,
                    )
                )
                chunk_index += 1

            if end >= n:
                break

            next_start = end - overlap
            if next_start <= start:
                next_start = end
            start = next_start

    return chunks
