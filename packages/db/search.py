"""Hybrid pgvector + PostgreSQL FTS retrieval with RRF fusion and embedding-space guard."""

from __future__ import annotations

import re
from datetime import datetime

from packages.core.embeddings import MODEL_NAME, embed_query
from packages.db.connection import pooled_connection

EXCLUDED_SOURCE_TYPES = ["fixture", "test"]
_LEXICAL_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "has", "have", "had", "not", "but", "into", "over", "after", "amid", "says",
    "will", "would", "could", "should", "about", "more", "than", "new",
})


def build_or_tsquery(query: str) -> str | None:
    """Build a safe OR-joined PostgreSQL tsquery string from a headline.

    Avoids websearch_to_tsquery's default AND semantics where one extra word
    in a news headline drops all matching 10-K chunks.
    """
    tokens = []
    seen = set()
    for raw in re.findall(r"[A-Za-z0-9]{2,}", query.lower()):
        if raw in _LEXICAL_STOPWORDS or raw in seen:
            continue
        seen.add(raw)
        tokens.append(raw)
        if len(tokens) >= 16:
            break
    if not tokens:
        return None
    return " | ".join(tokens)

VECTOR_SQL = """
    SELECT c.id, c.chunk_index, c.content, c.section, c.document_id, c.content_hash,
           c.embedding_model, c.metadata AS chunk_metadata,
           d.source_id, d.title, d.source_type, d.url, d.published_at, d.ingested_at,
           d.metadata,
           1 - (c.embedding <=> %(query)s::vector) AS score
    FROM chunks c
    JOIN documents d ON d.id = c.document_id
    WHERE (%(ticker)s::text IS NULL OR d.metadata->>'ticker' = %(ticker)s)
      AND c.embedding_model = %(embedding_model)s
      AND NOT (d.source_type = ANY(%(excluded)s))
      AND (%(as_of)s::timestamptz IS NULL OR (
          (d.published_at IS NULL OR d.published_at <= %(as_of)s::timestamptz)
          AND d.ingested_at <= %(as_of)s::timestamptz
      ))
    ORDER BY c.embedding <=> %(query)s::vector
    LIMIT %(limit)s
"""

LEXICAL_SQL = """
    SELECT c.id, c.chunk_index, c.content, c.section, c.document_id, c.content_hash,
           c.embedding_model, c.metadata AS chunk_metadata,
           d.source_id, d.title, d.source_type, d.url, d.published_at, d.ingested_at,
           d.metadata,
           ts_rank_cd(c.content_tsv, to_tsquery('english', %(q)s)) AS score
    FROM chunks c
    JOIN documents d ON d.id = c.document_id
    WHERE c.content_tsv @@ to_tsquery('english', %(q)s)
      AND (%(ticker)s::text IS NULL OR d.metadata->>'ticker' = %(ticker)s)
      AND NOT (d.source_type = ANY(%(excluded)s))
      AND (%(as_of)s::timestamptz IS NULL OR (
          (d.published_at IS NULL OR d.published_at <= %(as_of)s::timestamptz)
          AND d.ingested_at <= %(as_of)s::timestamptz
      ))
    ORDER BY score DESC
    LIMIT %(limit)s
"""


def _rows_to_dicts(cur) -> list[dict]:
    columns = [desc.name for desc in cur.description]
    out: list[dict] = []
    for row in cur.fetchall():
        item = dict(zip(columns, row))
        chunk_meta = item.pop("chunk_metadata", None) or {}
        if "locator" in chunk_meta and "locator" not in item:
            item["locator"] = chunk_meta["locator"]
        out.append(item)
    return out


def vector_search(
    query: str,
    limit: int = 20,
    ticker: str | None = None,
    *,
    as_of: datetime | None = None,
    conn=None,
) -> list[dict]:
    bounded = max(1, min(limit, 50))
    vector = embed_query(query)
    params = {
        "query": vector,
        "ticker": ticker,
        "limit": bounded,
        "embedding_model": MODEL_NAME,
        "excluded": EXCLUDED_SOURCE_TYPES,
        "as_of": as_of,
    }
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(VECTOR_SQL, params)
            return _rows_to_dicts(cur)
    with pooled_connection() as pooled:
        with pooled.cursor() as cur:
            cur.execute(VECTOR_SQL, params)
            return _rows_to_dicts(cur)


def lexical_search(
    query: str,
    limit: int = 20,
    ticker: str | None = None,
    *,
    as_of: datetime | None = None,
    conn=None,
) -> list[dict]:
    bounded = max(1, min(limit, 50))
    tsq = build_or_tsquery(query)
    if tsq is None:
        return []
    params = {
        "q": tsq,
        "ticker": ticker,
        "limit": bounded,
        "excluded": EXCLUDED_SOURCE_TYPES,
        "as_of": as_of,
    }
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(LEXICAL_SQL, params)
            return _rows_to_dicts(cur)
    with pooled_connection() as pooled:
        with pooled.cursor() as cur:
            cur.execute(LEXICAL_SQL, params)
            return _rows_to_dicts(cur)


def _jaccard_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", text.lower())
        if tok not in _LEXICAL_STOPWORDS
    }


def fuse_rrf(
    vector_hits: list[dict],
    lexical_hits: list[dict],
    k: int = 60,
    top_k: int = 5,
    *,
    vector_weight: float = 1.0,
    lexical_weight: float = 1.0,
    near_dup_jaccard: float | None = None,
) -> list[dict]:
    scores: dict[int, float] = {}
    payload: dict[int, dict] = {}
    ranks: dict[int, dict[str, int]] = {}

    for channel, hits, weight in (
        ("vector", vector_hits, vector_weight),
        ("lexical", lexical_hits, lexical_weight),
    ):
        for rank, hit in enumerate(hits, start=1):
            chunk_id = hit["id"]
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (k + rank)
            payload[chunk_id] = hit
            ranks.setdefault(chunk_id, {})[channel] = rank

    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)

    seen: set = set()
    kept_token_sets: list[set[str]] = []
    results: list[dict] = []
    for chunk_id, score in ordered:
        hit = payload[chunk_id]
        fingerprint = hit.get("content_hash") or chunk_id
        if fingerprint in seen:
            continue
        if near_dup_jaccard is not None:
            toks = _jaccard_tokens(str(hit.get("content") or ""))
            if toks and any(
                (len(toks & prev) / max(1, len(toks | prev))) >= near_dup_jaccard
                for prev in kept_token_sets
            ):
                continue
            kept_token_sets.append(toks)
        seen.add(fingerprint)
        results.append(
            {**hit, "rrf_score": score, "channel_ranks": ranks.get(chunk_id, {})}
        )
        if len(results) >= top_k:
            break
    return results


def hybrid_search(
    query: str,
    top_k: int = 5,
    ticker: str | None = None,
    candidates: int = 20,
    *,
    rrf_k: int = 60,
    vector_weight: float = 1.0,
    lexical_weight: float = 1.0,
    expand_query: bool = False,
    near_dup_jaccard: float | None = None,
    as_of: datetime | None = None,
) -> list[dict]:
    bounded_candidates = max(1, min(candidates, 50))
    bounded_top_k = max(1, min(top_k, 50))
    effective_query = query
    if expand_query:
        from packages.core.query_expand import expand_financial_query

        effective_query = expand_financial_query(query)
    with pooled_connection() as conn:
        vector_hits = vector_search(
            effective_query,
            limit=bounded_candidates,
            ticker=ticker,
            as_of=as_of,
            conn=conn,
        )
        lexical_hits = lexical_search(
            effective_query,
            limit=bounded_candidates,
            ticker=ticker,
            as_of=as_of,
            conn=conn,
        )
    return fuse_rrf(
        vector_hits,
        lexical_hits,
        k=rrf_k,
        top_k=bounded_top_k,
        vector_weight=vector_weight,
        lexical_weight=lexical_weight,
        near_dup_jaccard=near_dup_jaccard,
    )


if __name__ == "__main__":
    for probe in ["trade embargoes disrupt logistics", "embargoes", "gross margin"]:
        print(f"\n=== {probe!r} ===")
        for hit in hybrid_search(probe, top_k=2):
            print(
                f"[{hit['rrf_score']:.4f}] {hit['title'][:40]} / {hit['section']}: "
                f"{hit['content'][:80]}..."
            )
