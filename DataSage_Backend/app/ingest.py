"""Document ingestion: text extraction, chunking, embedding, storage.

Supported files: PDF (per-page text via pypdf), .txt and .md. A form feed
character in a text file starts a new page.

Each upload creates a document_version. Uploading to an existing
document_id adds version N+1; searches then use only the newest version.
Re-uploading identical bytes as the latest version is detected by checksum.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from pathlib import Path

from . import config, db, embeddings

logger = logging.getLogger("datasage.ingest")

CHUNK_CHARS = 1000
OVERLAP_CHARS = 150
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
SUPPORTED = {".pdf", ".txt", ".md"}


class IngestError(ValueError):
    pass


def _clean(text: str) -> str:
    text = text.replace("\x00", " ")  # PostgreSQL text cannot store NUL
    text = re.sub(r"-\n(?=[a-z])", "", text)  # re-join words hyphenated across lines
    return re.sub(r"\s+", " ", text).strip()


def extract_pages(filename: str, data: bytes) -> list[tuple[int, str]]:
    """Return [(page_no, text)] with 1-based page numbers, skipping empty pages."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED:
        raise IngestError(f"Unsupported file type {suffix or '(none)'}; use PDF, TXT or MD.")
    if suffix == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                reader.decrypt("")
            raw_pages = [page.extract_text() or "" for page in reader.pages]
        except (PdfReadError, ValueError, KeyError) as exc:
            raise IngestError(f"Could not read PDF: {exc}") from exc
    else:
        text = data.decode("utf-8", errors="replace")
        raw_pages = text.split("\f")
    return [(i, cleaned) for i, raw in enumerate(raw_pages, start=1) if (cleaned := _clean(raw))]


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


def _units(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Split pages into sentence-sized units no longer than CHUNK_CHARS."""
    units = []
    for page_no, text in pages:
        for sentence in _SENTENCE_END.split(text):
            while len(sentence) > CHUNK_CHARS:
                cut = sentence.rfind(" ", 0, CHUNK_CHARS)
                cut = cut if cut > CHUNK_CHARS // 2 else CHUNK_CHARS
                units.append((page_no, sentence[:cut].strip()))
                sentence = sentence[cut:].strip()
            if sentence:
                units.append((page_no, sentence))
    return units


def chunk_pages(pages: list[tuple[int, str]]) -> list[dict]:
    """Greedy sentence packing into ~CHUNK_CHARS chunks with ~OVERLAP_CHARS overlap."""
    units = _units(pages)
    chunks: list[dict] = []
    current: list[tuple[int, str]] = []
    size = 0

    def flush():
        chunks.append({
            "content": " ".join(t for _, t in current),
            "page_start": current[0][0],
            "page_end": current[-1][0],
        })

    i = 0
    while i < len(units):
        page_no, text = units[i]
        if current and size + 1 + len(text) > CHUNK_CHARS:
            flush()
            # Carry trailing sentences forward as overlap, but always make progress.
            carry, carry_size = [], 0
            for unit in reversed(current[1:]):
                if carry_size + len(unit[1]) > OVERLAP_CHARS:
                    break
                carry.insert(0, unit)
                carry_size += len(unit[1]) + 1
            current, size = carry, carry_size
            continue
        current.append((page_no, text))
        size += len(text) + 1
        i += 1
    if current:
        flush()
    for index, chunk in enumerate(chunks):
        chunk["chunk_index"] = index
    return chunks


def ingest(conn, *, collection_id: int, filename: str, data: bytes, title: str | None = None,
           document_id: int | None = None, source_url: str | None = None,
           license: str | None = None, user_id: int | None = None) -> dict:
    """Store a file as a new document (or a new version of document_id) inside conn's transaction."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED:
        raise IngestError(f"Unsupported file type {suffix or '(none)'}; use PDF, TXT or MD.")
    if not data:
        raise IngestError("The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise IngestError(f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    user_id = user_id or config.demo_user_id()
    checksum = hashlib.sha256(data).hexdigest()

    if not conn.execute("SELECT 1 FROM datasage.collection WHERE collection_id = %s", (collection_id,)).fetchone():
        raise IngestError("Collection not found.")

    if document_id is not None:
        doc = conn.execute(
            "SELECT document_id, collection_id, title FROM datasage.document WHERE document_id = %s FOR UPDATE",
            (document_id,),
        ).fetchone()
        if not doc:
            raise IngestError("Document not found.")
        if doc["collection_id"] != collection_id:
            raise IngestError("That document belongs to a different collection.")
        latest = conn.execute(
            "SELECT version_no, checksum FROM datasage.document_version WHERE document_id = %s "
            "ORDER BY version_no DESC LIMIT 1",
            (document_id,),
        ).fetchone()
        if latest and latest["checksum"] == checksum:
            return {"document_id": document_id, "version_no": latest["version_no"], "duplicate": True,
                    "chunks": 0, "parse_status": "parsed", "title": doc["title"]}
        version_no = (latest["version_no"] if latest else 0) + 1
        title = doc["title"]
    else:
        title = (title or Path(filename).stem.replace("_", " ").replace("-", " ")).strip()[:300] or "Untitled document"
        document_id = conn.execute(
            """
            INSERT INTO datasage.document (collection_id, uploaded_by_user_id, title, source_url, license)
            VALUES (%s, %s, %s, %s, %s) RETURNING document_id
            """,
            (collection_id, user_id, title, source_url or None, license or None),
        ).fetchone()["document_id"]
        version_no = 1

    # A file that cannot be parsed is still recorded, as a 'failed' version.
    pages: list[tuple[int, str]] = []
    try:
        pages = extract_pages(filename, data)
        chunks = chunk_pages(pages)
        error = None if chunks else "No extractable text (scanned PDFs need OCR first)."
    except IngestError as exc:
        chunks, error = [], str(exc)

    status = "parsed" if chunks else "failed"
    version_id = conn.execute(
        """
        INSERT INTO datasage.document_version (document_id, version_no, checksum, parse_status)
        VALUES (%s, %s, %s, %s) RETURNING version_id
        """,
        (document_id, version_no, checksum, status),
    ).fetchone()["version_id"]

    if chunks:
        vectors = embeddings.embed_passages([c["content"] for c in chunks])
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO datasage.document_chunk
                    (version_id, chunk_index, content, page_start, page_end, embedding)
                VALUES (%s, %s, %s, %s, %s, %s::vector)
                """,
                [(version_id, c["chunk_index"], c["content"], c["page_start"], c["page_end"], db.vector_literal(v))
                 for c, v in zip(chunks, vectors)],
            )
        # First chunks in an empty database define which model the vectors come from.
        if db.stored_embedding_tag(conn) is None:
            others = conn.execute(
                "SELECT COUNT(*)::integer AS n FROM datasage.document_chunk WHERE version_id <> %s", (version_id,)
            ).fetchone()["n"]
            if others == 0:
                db.set_stored_embedding_tag(conn, config.embedding_tag())

    logger.info("Ingested %s as document %s v%s: %d chunks (%s)", filename, document_id, version_no, len(chunks), status)
    return {"document_id": document_id, "version_no": version_no, "title": title, "parse_status": status,
            "chunks": len(chunks), "pages": len(pages), "error": error, "duplicate": False}
