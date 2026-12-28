import pytest

from app.core.exceptions import ValidationAppError
from app.services.document_processor import (
    ExtractedPage,
    chunk_pages,
    clean_text,
    extract_pages,
    validate_upload_file,
)


def test_validate_upload_file():
    assert validate_upload_file("report.pdf", 1024) == "pdf"
    assert validate_upload_file("notes.docx", 1024) == "docx"
    assert validate_upload_file("readme.txt", 100) == "txt"

    with pytest.raises(ValidationAppError):
        validate_upload_file("script.exe", 100)
    with pytest.raises(ValidationAppError):
        validate_upload_file("empty.txt", 0)


def test_clean_and_chunk_pages():
    raw = "Hello   world-\nwide!\x00\n\n\n\nSecond paragraph."
    cleaned = clean_text(raw)
    assert "worldwide" in cleaned
    assert "\x00" not in cleaned

    long_text = " ".join(f"Sentence number {i} contains useful facts." for i in range(60))
    chunks = chunk_pages([ExtractedPage(text=long_text, page_number=1)], chunk_size=250, chunk_overlap=50)
    assert len(chunks) > 2
    assert chunks[0].chunk_index == 0
    assert chunks[1].chunk_index == 1


def test_extract_txt_pages():
    pages = extract_pages(b"Sample knowledge base note.", "txt")
    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert "Sample knowledge base note." in pages[0].text
