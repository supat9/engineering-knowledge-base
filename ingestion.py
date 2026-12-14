"""Extract searchable passages and persist completed uploads."""

from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
from zipfile import ZipFile

from ocr import read_pages


STORE = Path(__file__).resolve().parent / ".kb-data" / "documents.sqlite3"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_CHUNKS = 300
CHUNK_SIZE = 1800
OVERLAP = 180


@dataclass(frozen=True)
class Section:
    source: str
    heading: str
    passage: str


class UploadError(ValueError):
    """The uploaded document cannot be indexed as supplied."""


def pdf_blocks(data, ocr_pages):
    from pypdf import PdfReader

    if b"%PDF-" not in data[:1024]:
        raise UploadError("This file does not contain a PDF header.")
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise UploadError("Upload an unlocked PDF.")
    if len(reader.pages) > MAX_CHUNKS:
        raise UploadError(f"Split the PDF into files of up to {MAX_CHUNKS} pages.")
    for label, text, recognized in read_pages(data, reader):
        if recognized:
            ocr_pages.append(label)
        yield label, text


def docx_blocks(data):
    from docx import Document
    from docx.table import Table

    with ZipFile(BytesIO(data)) as package:
        if "word/document.xml" not in package.namelist():
            raise UploadError("Choose a valid Word document in DOCX format.")
        if sum(item.file_size for item in package.infolist()) > 64 * 1024 * 1024:
            raise UploadError("The expanded Word document exceeds 64 MB. Split it into smaller files.")

    heading = "Document"
    paragraphs = []
    for block in Document(BytesIO(data)).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                paragraphs.append(" | ".join(cell.text.strip() for cell in row.cells))
        elif block.text.strip():
            style = block.style.name if block.style else ""
            if style.startswith("Heading ") or style == "Title":
                if paragraphs:
                    yield heading, "\n".join(paragraphs)
                heading = block.text.strip()
                paragraphs = []
            else:
                paragraphs.append(block.text.strip())
    if paragraphs:
        yield heading, "\n".join(paragraphs)


def markdown_blocks(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UploadError("Save the Markdown file as UTF-8 and try again.") from exc
    if "\0" in text or data.startswith((b"%PDF-", b"PK\x03\x04")):
        raise UploadError("Choose a plain-text Markdown file.")
    heading = "Document"
    lines = []
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
        title = re.match(r"^ {0,3}#{1,6}\s+(.+)", line) if not fence else None
        if title:
            if lines:
                yield heading, "\n".join(lines)
            heading = title[1].strip()
            lines = []
        else:
            lines.append(line)
    if lines:
        yield heading, "\n".join(lines)


def split_passage(text):
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            # Prefer a paragraph or word boundary near the end of this passage.
            lower_bound = end - CHUNK_SIZE // 3
            boundary = text.rfind("\n", lower_bound, end)
            if boundary < 0:
                boundary = text.rfind(" ", lower_bound, end)
            if boundary >= 0:
                end = boundary
        passage = text[start:end].strip()
        if passage:
            yield passage
        if end == len(text):
            break
        start = end - OVERLAP


def extract_document(name, data):
    extension = Path(name).suffix.lower()
    ocr_pages = []
    readers = {".pdf": lambda raw: pdf_blocks(raw, ocr_pages), ".docx": docx_blocks,
               ".md": markdown_blocks, ".markdown": markdown_blocks}
    if extension not in readers:
        raise UploadError("Choose a PDF, DOCX, or Markdown file.")
    path = "uploads/" + name.replace("%", "%25").replace("#", "%23")
    sections = []
    skipped_pages = []
    try:
        for heading, text in readers[extension](data):
            text = text.replace("\x00", "").strip()
            if not text and extension == ".pdf":
                skipped_pages.append(heading)
            for part, passage in enumerate(split_passage(text), 1):
                if len(sections) >= MAX_CHUNKS:
                    raise UploadError(f"This file exceeds {MAX_CHUNKS} passages. Split it into smaller files.")
                label = heading[:200] if part == 1 else f"{heading[:200]} · Part {part}"
                sections.append(Section(f"{path}#section-{len(sections) + 1}", label, passage))
    except (UploadError, RuntimeError):
        raise
    except ImportError as exc:
        raise RuntimeError("Install the document readers with python -m pip install -r requirements.txt.") from exc
    except Exception as exc:
        # The PDF and Office parsers can raise several types of malformed-file errors.
        raise UploadError("Unable to read this file. Check its format and try exporting it again.") from exc
    if not sections:
        raise UploadError("No readable text found. Check for blank pages or upload a clearer scan.")
    return {"path": path, "title": name, "sections": sections,
            "skipped_pages": skipped_pages, "ocr_pages": ocr_pages}


def serialize_document(document):
    return {**document, "sections": [asdict(section) for section in document["sections"]]}


def unpack_document(serialized, digest):
    document = json.loads(serialized)
    document["id"] = digest
    document["sections"] = [Section(**section) for section in document["sections"]]
    return document


def load_uploads():
    if not STORE.exists():
        return []
    with closing(sqlite3.connect(STORE)) as database:
        if not database.execute("SELECT 1 FROM sqlite_master WHERE name = 'documents'").fetchone():
            return []
        rows = database.execute("SELECT document, digest FROM documents ORDER BY rowid DESC")
        return [unpack_document(*row) for row in rows]


def mark_indexed(document):
    document["indexed_at"] = datetime.now(timezone.utc).isoformat()


def ingest(name, data, index_document):
    if not name or len(name) > 255 or re.search(r"[/\\\x00-\x1f]", name):
        raise UploadError("Choose a valid filename without a folder path.")
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise UploadError("Choose a non-empty file up to 10 MB.")
    digest = sha256(data).hexdigest()
    STORE.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(STORE)) as database:
        database.execute(
            "CREATE TABLE IF NOT EXISTS documents "
            "(digest TEXT PRIMARY KEY, filename TEXT UNIQUE NOT NULL, document TEXT NOT NULL)"
        )
        existing = database.execute("SELECT document FROM documents WHERE digest = ?", (digest,)).fetchone()
        if existing:
            previous = unpack_document(existing[0], digest)
            if "ocr_pages" in previous or not previous.get("skipped_pages"):
                return previous, False
            # Older uploads have no saved PDF bytes. Reprocess them on re-upload.
            name = previous["title"]
        elif database.execute("SELECT 1 FROM documents WHERE filename = ?", (name.casefold(),)).fetchone():
            raise UploadError("A different file already uses this name. Rename the new file and try again.")
        document = extract_document(name, data)
        document.update(id=digest, size_bytes=len(data))
        index_document([document])
        mark_indexed(document)
        # Publish only after all embeddings are ready, including on concurrent retries.
        with database:
            if existing:
                database.execute(
                    "UPDATE documents SET document = ? WHERE digest = ?",
                    (json.dumps(serialize_document(document), ensure_ascii=False), digest),
                )
                return document, False
            inserted = database.execute(
                "INSERT OR IGNORE INTO documents VALUES (?, ?, ?)",
                (digest, name.casefold(), json.dumps(serialize_document(document), ensure_ascii=False)),
            )
            if inserted.rowcount:
                return document, True
            existing = database.execute("SELECT document FROM documents WHERE digest = ?", (digest,)).fetchone()
            if existing:
                return unpack_document(existing[0], digest), False
            raise UploadError("A different file already uses this name. Rename the new file and try again.")
