"""Tesseract OCR service with PyMuPDF page rendering and OpenCV image preprocessing.

Applies OCR page-by-page ONLY to PDF pages that lack extractable text (or when
explicit OCR retry is requested), supporting:
- Normal text PDFs (no OCR overhead)
- Scanned / image-only PDFs (full OCR)
- Mixed PDFs (native text on text pages + OCR on scanned pages)
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError, ValidationAppError

logger = logging.getLogger(__name__)


def _import_pymupdf():
    import pymupdf
    return pymupdf


def find_tesseract_binary() -> str | None:
    """Locate the Tesseract executable on Windows / Linux / macOS."""
    settings = get_settings()
    candidates = [
        settings.tesseract_cmd,
        os.environ.get("TESSERACT_CMD"),
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return str(path)
    return None


def get_ocr_capabilities() -> dict[str, Any]:
    """Report which OCR dependencies and binaries are currently installed."""
    has_pytesseract = False
    has_cv2 = False
    has_pymupdf = False
    has_pil = False
    try:
        import pytesseract  # noqa: F401
        has_pytesseract = True
    except ImportError:
        pass
    try:
        import cv2  # noqa: F401
        has_cv2 = True
    except ImportError:
        pass
    try:
        import pymupdf  # noqa: F401
        has_pymupdf = True
    except ImportError:
        pass
    try:
        from PIL import Image  # noqa: F401
        has_pil = True
    except ImportError:
        pass

    tesseract_bin = find_tesseract_binary()
    return {
        "pytesseract": has_pytesseract,
        "opencv": has_cv2,
        "pymupdf": has_pymupdf,
        "pillow": has_pil,
        "tesseract_binary": tesseract_bin,
        "ocr_ready": all([has_pytesseract, has_cv2, has_pymupdf, has_pil, bool(tesseract_bin)]),
    }


def preprocess_image_for_ocr(image_bytes: bytes) -> Any:
    """Apply OpenCV preprocessing: grayscale, denoise, contrast enhancement, adaptive thresholding."""
    import cv2
    import numpy as np

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValidationAppError("Failed to decode rendered PDF page image for OCR.", code="ocr_decode_error")

    # 1. Grayscale conversion
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # 2. Upscale small images for crisper Tesseract recognition
    h, w = gray.shape[:2]
    if max(h, w) < 1200:
        scale = 1.5
        gray = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
    # 3. Gentle noise removal preserving text edges
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=50, sigmaSpace=50)
    # 4. Contrast enhancement (CLAHE)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    # 5. Adaptive thresholding for crisp black-on-white glyphs
    binary = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        15,
    )
    return binary


def pdf_page_has_meaningful_images(pdf_bytes: bytes, page_index_zero_based: int, min_px: int = 80) -> bool:
    """Return True if a PDF page contains embedded images large enough to carry text/content."""
    try:
        pymupdf = _import_pymupdf()
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            page = doc.load_page(page_index_zero_based)
            for info in page.get_images(full=True):
                width = int(info[2] or 0)
                height = int(info[3] or 0)
                if width >= min_px and height >= min_px:
                    return True
            return False
        finally:
            doc.close()
    except Exception:
        return False


def _ocr_pil_image(img_bytes: bytes) -> str:
    import pytesseract
    from PIL import Image

    settings = get_settings()
    processed = preprocess_image_for_ocr(img_bytes)
    pil_img = Image.fromarray(processed)
    return pytesseract.image_to_string(
        pil_img,
        lang=settings.ocr_language,
        config="--oem 3 --psm 3",
    ) or ""


def extract_text_from_pdf_page_ocr(pdf_bytes: bytes, page_index_zero_based: int) -> str:
    """Render a single PDF page via PyMuPDF, preprocess with OpenCV, and run Tesseract OCR."""
    caps = get_ocr_capabilities()
    missing = [k for k in ("pymupdf", "opencv", "pytesseract", "pillow") if not caps[k]]
    if missing:
        raise ServiceUnavailableError(
            f"OCR Python dependencies missing: {', '.join(missing)}. Run: pip install pytesseract opencv-python-headless pymupdf pillow",
            code="ocr_dependency_missing",
        )
    if not caps["tesseract_binary"]:
        raise ServiceUnavailableError(
            "Scanned PDF detected, but Tesseract OCR engine is not installed. "
            "Install Tesseract for Windows (winget install UB-Mannheim.TesseractOCR) "
            "or set TESSERACT_CMD in .env.",
            code="tesseract_binary_missing",
        )

    import pytesseract

    pymupdf = _import_pymupdf()
    settings = get_settings()
    pytesseract.pytesseract.tesseract_cmd = caps["tesseract_binary"]

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            page = doc.load_page(page_index_zero_based)
            zoom = max(settings.ocr_dpi, 200) / 72.0
            mat = pymupdf.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            png_bytes = pix.tobytes("png")
        finally:
            doc.close()

        return _ocr_pil_image(png_bytes)
    except ServiceUnavailableError:
        raise
    except Exception as exc:
        logger.exception("OCR failed on page %d", page_index_zero_based + 1)
        raise ValidationAppError(
            f"OCR failed on page {page_index_zero_based + 1}: {exc}",
            code="ocr_processing_error",
        ) from exc


def extract_text_from_embedded_images_ocr(pdf_bytes: bytes, page_index_zero_based: int, min_px: int = 80) -> str:
    """Run OCR directly on embedded images inside a mixed text+image PDF page."""
    caps = get_ocr_capabilities()
    if not caps["ocr_ready"]:
        return ""

    import pytesseract

    pymupdf = _import_pymupdf()
    pytesseract.pytesseract.tesseract_cmd = caps["tesseract_binary"]
    texts: list[str] = []
    seen_xrefs: set[int] = set()

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            page = doc.load_page(page_index_zero_based)
            for info in page.get_images(full=True):
                xref = int(info[0])
                width = int(info[2] or 0)
                height = int(info[3] or 0)
                if xref in seen_xrefs or width < min_px or height < min_px:
                    continue
                seen_xrefs.add(xref)
                extracted = doc.extract_image(xref)
                img_bytes = extracted.get("image")
                if not img_bytes:
                    continue
                txt = _ocr_pil_image(img_bytes).strip()
                if txt:
                    texts.append(txt)
        finally:
            doc.close()
    except Exception as exc:
        logger.warning("Embedded image OCR skipped on page %d: %s", page_index_zero_based + 1, exc)
    return "\n\n".join(texts)
