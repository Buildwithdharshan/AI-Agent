"""Tesseract OCR service with PyMuPDF page rendering and OpenCV image preprocessing.

Applies OCR page-by-page ONLY to PDF pages that lack extractable text, supporting:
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
    has_fitz = False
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
        import fitz  # noqa: F401
        has_fitz = True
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
        "pymupdf": has_fitz,
        "pillow": has_pil,
        "tesseract_binary": tesseract_bin,
        "ocr_ready": all([has_pytesseract, has_cv2, has_fitz, has_pil, bool(tesseract_bin)]),
    }


def preprocess_image_for_ocr(image_bytes: bytes) -> Any:
    """Apply OpenCV preprocessing: grayscale, denoise, contrast enhancement, thresholding."""
    import cv2
    import numpy as np

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValidationAppError("Failed to decode rendered PDF page image for OCR.", code="ocr_decode_error")

    # 1. Grayscale conversion
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # 2. Gentle noise removal preserving text edges
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=50, sigmaSpace=50)
    # 3. Contrast enhancement (CLAHE)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    # 4. Adaptive / Otsu thresholding for crisp black-on-white glyphs
    binary = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        15,
    )
    return binary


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

    import fitz
    import pytesseract
    from PIL import Image

    settings = get_settings()
    pytesseract.pytesseract.tesseract_cmd = caps["tesseract_binary"]

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            page = doc.load_page(page_index_zero_based)
            zoom = settings.ocr_dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            png_bytes = pix.tobytes("png")
        finally:
            doc.close()

        processed = preprocess_image_for_ocr(png_bytes)
        pil_img = Image.fromarray(processed)
        text = pytesseract.image_to_string(
            pil_img,
            lang=settings.ocr_language,
            config="--oem 3 --psm 6",
        )
        return text or ""
    except ServiceUnavailableError:
        raise
    except Exception as exc:
        logger.exception("OCR failed on page %d", page_index_zero_based + 1)
        raise ValidationAppError(
            f"OCR failed on page {page_index_zero_based + 1}: {exc}",
            code="ocr_processing_error",
        ) from exc
