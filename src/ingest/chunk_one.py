import hashlib
from docling.document_converter import DocumentConverter
from docling_core.transforms.chunker.hierarchical_chunker import HierarchicalChunker

from db.client import connect

source = "data/raw/1baa0b89fc554c15b465b6a974be0a63b08124bf5d5987d34e0965fbafea4a2e"
doc_id = "NIST SP 800-12r1"
version = 1

document = DocumentConverter().convert(source).document
chunker = HierarchicalChunker()

with connect() as conn:
    conn.execute(
        "DELETE FROM chunks WHERE document_id = %s AND version = %s",
        (doc_id, version),
    )
    saved = 0
    seen = set()
    for piece in chunker.chunk(document):
        text = piece.text.strip()
        if not text:
            continue
        headings = piece.meta.headings or ["document"]
        section_path = " / ".join(headings)
        pages = [
            prov.page_no
            for item in piece.meta.doc_items
            for prov in item.prov or []
        ]
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        chunk_id = hashlib.sha256(f"{doc_id}:{version}:{text_hash}".encode()).hexdigest()
        if chunk_id in seen:
            continue
        seen.add(chunk_id)

        conn.execute(
            """
            INSERT INTO chunks (
            id, document_id, version, section_path,
            page_start, page_end, text, token_count, text_hash
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                chunk_id,
                doc_id,
                version,
                section_path,
                min(pages) if pages else None,
                max(pages) if pages else None,
                text,
                len(text.split()),
                text_hash,
            ),
        )
        saved += 1
    conn.commit()

print("chunks:", saved)