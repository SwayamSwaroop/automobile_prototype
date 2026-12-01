"""
Document ingestion helpers for the RAG module.

What this does
--------------
Turns an uploaded file into clean, embeddable text chunks. It covers the whole
front half of the pipeline: save the upload, extract text (PDF / DOCX / TXT / MD
directly, and XLSX / CSV by flattening rows into text), clean whitespace, and
split the result into overlapping, paragraph-aware chunks with short titles.

Why it exists
-------------
Embeddings and retrieval only work on plain text, and quality depends heavily on
sensible chunking. Keeping all of this in one module means ``RagService`` can stay
focused on orchestration, and adding a new file type later is a localised change.
Structured spreadsheets are flattened (each row becomes ``col: value | ...``) so
they share the single vector-search path instead of needing a separate SQL engine.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from pathlib import Path

import aiofiles
from docx import Document as DocxDocument
from fastapi import UploadFile
from openpyxl import load_workbook
from pypdf import PdfReader

from apps.rag.rag_constants import (
    ALLOWED_EXTENSIONS,
    STRUCTURED_EXTENSIONS,
)
from apps.settings.config import settings


def get_file_extension(filename: str) -> str:
    """Return the lower-cased file extension, including the leading dot."""

    return Path(filename).suffix.lower()


def validate_supported_file(filename: str) -> str:
    """Raise ``ValueError`` if the file type is not supported, else return it."""

    extension = get_file_extension(filename)

    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValueError(
            f"Unsupported file type '{extension}'. Allowed types: {allowed}"
        )

    return extension


async def save_upload(file: UploadFile) -> tuple[str, str, int]:
    """Stream an upload to disk and return (file_path, saved_name, size_bytes).

    The file is written in chunks so large uploads never sit fully in memory.
    """

    validate_supported_file(file.filename or "")

    upload_dir = Path(settings.rag_upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)

    original_name = Path(file.filename or "uploaded_document").name
    saved_name = f"{uuid.uuid4().hex}_{original_name}"
    file_path = upload_dir / saved_name

    size_bytes = 0

    async with aiofiles.open(file_path, "wb") as out_file:
        while True:
            block = await file.read(1024 * 1024)
            if not block:
                break
            size_bytes += len(block)
            await out_file.write(block)

    return str(file_path), saved_name, size_bytes


def extract_text(*, file_path: str, extension: str) -> str:
    """Extract plain text from a saved file according to its extension."""

    extension = extension.lower()

    if extension in {".txt", ".md"}:
        return _extract_plain_text(file_path)

    if extension == ".pdf":
        return _extract_pdf_text(file_path)

    if extension == ".docx":
        return _extract_docx_text(file_path)

    if extension == ".xlsx":
        return _extract_xlsx_text(file_path)

    if extension == ".csv":
        return _extract_csv_text(file_path)

    raise ValueError(f"No text extractor for '{extension}'.")


def _extract_plain_text(file_path: str) -> str:
    """Read a UTF-8 text/markdown file, ignoring undecodable bytes."""

    with open(file_path, "r", encoding="utf-8", errors="ignore") as handle:
        return handle.read()


def _extract_pdf_text(file_path: str) -> str:
    """Extract text page-by-page from a PDF, tagging each page number."""

    reader = PdfReader(file_path)
    pages: list[str] = []

    for page_number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append(f"[Page {page_number}]\n{text}")

    return "\n\n".join(pages)


def _extract_docx_text(file_path: str) -> str:
    """Extract paragraphs and table rows from a Word document."""

    document = DocxDocument(file_path)
    parts: list[str] = []

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if text:
            parts.append(text)

    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    return "\n".join(parts)


def _extract_xlsx_text(file_path: str) -> str:
    """Flatten every sheet of an Excel workbook into labelled row text.

    The first row of each sheet is treated as a header. Each subsequent row
    becomes ``header: value | header: value`` so the embedded text keeps the
    meaning of each column.
    """

    workbook = load_workbook(filename=file_path, read_only=True, data_only=True)
    lines: list[str] = []

    for sheet in workbook.worksheets:
        rows = sheet.iter_rows(values_only=True)

        try:
            header = next(rows)
        except StopIteration:
            continue  # Empty sheet.

        headers = [str(cell).strip() if cell is not None else "" for cell in header]
        lines.append(f"[Sheet: {sheet.title}]")

        for row in rows:
            lines.append(_flatten_row(headers, row))

    workbook.close()
    return "\n".join(line for line in lines if line.strip())


def _extract_csv_text(file_path: str) -> str:
    """Flatten a CSV file into labelled row text (same shape as Excel)."""

    with open(file_path, "r", encoding="utf-8", errors="ignore", newline="") as handle:
        content = handle.read()

    reader = csv.reader(io.StringIO(content))
    rows = list(reader)

    if not rows:
        return ""

    headers = [str(cell).strip() for cell in rows[0]]
    lines: list[str] = [_flatten_row(headers, row) for row in rows[1:]]

    return "\n".join(line for line in lines if line.strip())


def _flatten_row(headers: list[str], row: tuple | list) -> str:
    """Combine a header list and a data row into ``header: value | ...`` text."""

    pairs: list[str] = []

    for index, value in enumerate(row):
        if value is None or str(value).strip() == "":
            continue

        header = headers[index] if index < len(headers) else f"column_{index + 1}"
        pairs.append(f"{header}: {str(value).strip()}")

    return " | ".join(pairs)


def clean_text(text: str) -> str:
    """Normalise whitespace and strip null bytes from extracted text."""

    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(text: str) -> list[str]:
    """Split cleaned text into overlapping, paragraph-aware chunks.

    Paragraphs are packed together until they reach the configured character
    limit; consecutive chunks share a configurable overlap so a sentence split
    across a boundary still has surrounding context in both chunks.
    """

    max_chars = settings.rag_max_chunk_chars
    overlap_chars = settings.rag_chunk_overlap_chars

    if not text.strip():
        return []

    paragraphs = [
        paragraph.strip()
        for paragraph in re.split(r"\n\s*\n", text)
        if paragraph.strip()
    ]

    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        if not current:
            current = paragraph
            continue

        candidate = f"{current}\n\n{paragraph}"

        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current.strip())
            # Carry the tail of the previous chunk into the next for continuity.
            if overlap_chars > 0 and len(current) > overlap_chars:
                current = f"{current[-overlap_chars:]}\n\n{paragraph}"
            else:
                current = paragraph

    if current.strip():
        chunks.append(current.strip())

    # A single paragraph can still exceed the limit; hard-split those.
    final_chunks: list[str] = []
    for chunk in chunks:
        if len(chunk) <= int(max_chars * 1.25):
            final_chunks.append(chunk.strip())
        else:
            final_chunks.extend(_hard_split(chunk, max_chars, overlap_chars))

    return [chunk for chunk in final_chunks if chunk.strip()]


def _hard_split(chunk: str, max_chars: int, overlap_chars: int) -> list[str]:
    """Split an oversized chunk by character count, preserving overlap."""

    pieces: list[str] = []
    start = 0

    while start < len(chunk):
        end = start + max_chars
        pieces.append(chunk[start:end].strip())
        if end >= len(chunk):
            break
        start = max(0, end - overlap_chars)

    return pieces


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 characters per token) for logging only."""

    return max(1, len(text) // 4)


def make_chunk_title(chunk: str, chunk_index: int) -> str:
    """Derive a short human-readable title from a chunk's first line."""

    lines = [line.strip() for line in chunk.splitlines() if line.strip()]

    if not lines:
        return f"Chunk {chunk_index}"

    first_line = re.sub(r"^[#*\-\d.\s]+", "", lines[0]).strip()

    if len(first_line) > 80:
        first_line = first_line[:77] + "..."

    return first_line or f"Chunk {chunk_index}"
