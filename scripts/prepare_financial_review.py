"""Export unscored, source-backed candidates for independent annotation."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

from packages.db.connection import pooled_connection

SCENARIOS = ("answerable", "unanswerable", "contradictory", "historical", "ambiguous")
ISSUER_SPLIT = {
    "AAPL": "development", "AMZN": "development", "GOOGL": "development", "JPM": "development",
    "META": "calibration", "MSFT": "calibration", "NVDA": "held_out", "TSLA": "held_out",
}


def export_candidates() -> list[dict]:
    with pooled_connection() as conn:
        rows = conn.execute("""
            SELECT d.source_id, d.url, d.published_at, d.content_hash, d.metadata->>'ticker',
                   c.chunk_index, c.content_hash, c.content, c.metadata->>'locator'
            FROM documents d JOIN chunks c ON c.document_id = d.id
            WHERE d.source_type = 'sec_10k' AND d.metadata->>'ticker' = ANY(%s)
            ORDER BY d.source_id, c.chunk_index
        """, (list(ISSUER_SPLIT),)).fetchall()
    count: Counter = Counter()
    seen: set[str] = set()
    result = []
    for source, url, published, document_hash, ticker, index, chunk_hash, text, locator in rows:
        # Sample separated parents to reduce duplication from overlapping chunks.
        if index % 3 or count[ticker] >= 16 or not url or not published:
            continue
        eligible = [p.strip() for p in text.split("\n\n") if len(p.split()) >= 35]
        excerpt = next((p for p in eligible if p[0].isupper() and p.endswith(".")), None)
        if not excerpt:
            continue
        digest = hashlib.sha256(" ".join(excerpt.split()).encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        kind = SCENARIOS[count[ticker] % len(SCENARIOS)]
        count[ticker] += 1
        result.append({
            "id": f"review:{source}#chunk-{index}", "split": ISSUER_SPLIT[ticker],
            "issuer": ticker, "candidate_scenario": kind, "provenance": "programmatic_candidate",
            "source": {"id": source, "url": url, "published_at": published.isoformat(),
                       "document_hash": document_hash, "chunk_index": index, "chunk_hash": chunk_hash,
                       "locator": locator, "excerpt": excerpt, "normalized_excerpt_sha256": digest},
            "review": {"status": "pending", "headlines_or_claims": None, "label": None,
                       "relevant_evidence_ids": None, "as_of": None, "reviewer": None,
                       "reviewed_at": None, "rationale": None},
        })
    return result


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    candidates = export_candidates()
    with args.output.open("x", encoding="utf-8") as stream:
        for row in candidates:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"candidates": len(candidates), "by_split": Counter(c["split"] for c in candidates)}))
