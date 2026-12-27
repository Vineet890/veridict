"""Idempotent seeder for tests/fixtures/edgar_ci_corpus.json.

Uses the shipped repository + embedding helpers (upsert_document,
embed_documents, replace_chunks) so CI integration tests exercise the exact
storage and embedding space used in runtime retrieval.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from packages.core.chunking import Chunk
from packages.core.embeddings import MODEL_NAME, embed_documents
from packages.db.repository import replace_chunks, upsert_document

CORPUS_PATH = Path(__file__).resolve().parent / "edgar_ci_corpus.json"


def seed(path: Path = CORPUS_PATH) -> tuple[int, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    docs = data.get("documents", [])
    doc_count = 0
    chunk_count = 0

    for doc in docs:
        chunk_rows = doc.get("chunks", [])
        if not chunk_rows:
            continue
        raw_text = "\n\n".join(str(c.get("content", "")) for c in chunk_rows)
        published_at = (
            datetime.fromisoformat(doc["published_at"])
            if doc.get("published_at")
            else None
        )
        document_id, _ = upsert_document(
            source_id=doc["source_id"],
            title=doc["title"],
            source_type=doc["source_type"],
            raw_text=raw_text,
            url=doc.get("url"),
            published_at=published_at,
            metadata=doc.get("metadata") or {},
        )
        chunks = [
            Chunk(
                index=idx,
                section=str(c.get("section") or "Item 1A"),
                text=str(c["content"]),
                token_count=max(1, len(str(c["content"]).split())),
                locator=(c.get("metadata") or {}).get("locator"),
            )
            for idx, c in enumerate(chunk_rows)
        ]
        vectors = embed_documents([c.text for c in chunks])
        chunk_count += replace_chunks(document_id, chunks, vectors, MODEL_NAME)
        doc_count += 1

    return doc_count, chunk_count


if __name__ == "__main__":
    n_docs, n_chunks = seed()
    print(f"Seeded CI EDGAR corpus: {n_docs} documents, {n_chunks} chunks ({MODEL_NAME})")
