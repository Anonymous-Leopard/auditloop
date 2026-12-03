"""Turn an uploaded file into text (scenario files and context documents).

Text formats are decoded directly. PDF and DOCX use `pypdf` / `python-docx`,
imported only when such a file arrives. Any failure raises `ExtractError`
with a message naming the file, which the Setup route returns as a 400.
"""

from __future__ import annotations

import io
import os

TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".json", ".csv", ".py"}
DOC_EXTENSIONS = {".pdf", ".docx"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | DOC_EXTENSIONS


class ExtractError(ValueError):
    pass


def decode_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _pdf_text(raw: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover - dependency missing
        raise ExtractError("PDF support needs `pypdf` (pip install pypdf).") from e
    reader = PdfReader(io.BytesIO(raw))
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"[page {i}]\n{text}")
    return "\n\n".join(pages)


def _docx_text(raw: bytes) -> str:
    try:
        import docx
    except ImportError as e:  # pragma: no cover - dependency missing
        raise ExtractError("DOCX support needs `python-docx` (pip install python-docx).") from e
    document = docx.Document(io.BytesIO(raw))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def extract_text(filename: str, raw: bytes) -> str:
    """Return the text of an uploaded file, or raise ExtractError."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext and ext not in SUPPORTED_EXTENSIONS:
        raise ExtractError(
            f"'{filename}': unsupported file type {ext} "
            f"(use {', '.join(sorted(SUPPORTED_EXTENSIONS))})."
        )
    try:
        if ext == ".pdf":
            text = _pdf_text(raw)
        elif ext == ".docx":
            text = _docx_text(raw)
        else:
            text = decode_text(raw)
    except ExtractError:
        raise
    except Exception as e:
        raise ExtractError(f"'{filename}': could not read the file ({e}).") from e
    text = text.strip()
    if ext in DOC_EXTENSIONS and not text:
        raise ExtractError(
            f"'{filename}': no text could be extracted (a scanned PDF needs OCR first)."
        )
    return text
