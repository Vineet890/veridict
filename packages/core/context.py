"""Evidence context assembly, untrusted delimiters, and citation validation."""

from __future__ import annotations

import re
from dataclasses import dataclass

CITATION_PATTERN = re.compile(r"\[(\d+)\]")
CLOSING_TAG_PATTERN = re.compile(r"</\s*untrusted_evidence\s*>", re.IGNORECASE)


@dataclass
class Citation:
    label: int
    evidence_id: str
    chunk_id: int
    source_id: str
    title: str
    section: str | None
    locator: str | None = None
    content_hash: str | None = None
    url: str | None = None
    source: str | None = None
    source_type: str | None = None
    published_at: str | None = None


def escape_evidence_delimiter(text: str) -> str:
    """Prevent untrusted document text from closing our evidence XML delimiter."""
    return CLOSING_TAG_PATTERN.sub("[/untrusted_evidence]", text)


def assemble_context(hits: list[dict]) -> tuple[str, list[Citation]]:
    blocks: list[str] = []
    citations: list[Citation] = []

    for label, hit in enumerate(hits, start=1):
        evidence_id = f"ev_{label:02d}"
        section = hit.get("section") or "Untitled section"
        locator = hit.get("locator")
        header = f"[{label}] ({evidence_id}) {hit['title']} - {section}"
        if locator:
            header += f" [{locator}]"
        safe_content = escape_evidence_delimiter(hit["content"])
        blocks.append(
            f'<untrusted_evidence id="{evidence_id}" label="{label}">\n'
            f"{header}\n{safe_content}\n"
            f"</untrusted_evidence>"
        )
        citations.append(
            Citation(
                label=label,
                evidence_id=evidence_id,
                chunk_id=hit["id"],
                source_id=hit["source_id"],
                title=hit["title"],
                section=hit.get("section"),
                locator=locator,
                content_hash=hit.get("content_hash"),
                url=hit.get("url"),
            )
        )

    return "\n\n".join(blocks), citations


def validate_citations(text: str, citations: list[Citation]) -> list[int]:
    allowed = {citation.label for citation in citations}
    used = {int(match) for match in CITATION_PATTERN.findall(text)}
    return sorted(used - allowed)


def validate_evidence_refs(
    evidence_refs: list[str], allowed_evidence_ids: set[str]
) -> list[str]:
    """Return any cited evidence IDs not present in the exact context supplied."""
    return sorted({ref for ref in evidence_refs if ref not in allowed_evidence_ids})


_GROUNDING_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "has", "have", "had", "not", "but", "into", "over", "after", "may", "can",
    "could", "would", "should", "will", "its", "their", "such", "more", "than",
    "been", "being", "also", "other", "risk", "company", "impact", "event",
})


def _content_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", text.lower())
        if tok not in _GROUNDING_STOPWORDS
    }


def verify_claim_grounding(
    claim_text: str,
    cited_texts: list[str],
    *,
    min_overlap: float = 0.25,
) -> dict[str, object]:
    """AI-04: Deterministic lexical grounding check beyond citation-ID allowlists.

    Flags rationales whose substantive terms do not appear in the cited passages.
    NOTE: Lexical overlap is a conservative baseline, not semantic entailment.
    """
    claim_tokens = _content_tokens(claim_text)
    if not claim_tokens:
        return {"grounded": False, "overlap_ratio": 0.0, "unmatched_terms": []}
    if not cited_texts:
        return {
            "grounded": False,
            "overlap_ratio": 0.0,
            "unmatched_terms": sorted(claim_tokens)[:12],
        }
    evidence_tokens: set[str] = set()
    for text in cited_texts:
        evidence_tokens.update(_content_tokens(text))
    matched = claim_tokens & evidence_tokens
    ratio = round(len(matched) / len(claim_tokens), 4)
    return {
        "grounded": ratio >= min_overlap,
        "overlap_ratio": ratio,
        "unmatched_terms": sorted(claim_tokens - evidence_tokens)[:12],
    }


def should_abstain(hits: list[dict], min_score: float = 0.0) -> bool:
    """Provisional gate. 0 logit = 50% under sigmoid, but ms-marco-MiniLM was
    trained on web passages rather than SEC filings, so this boundary is NOT
    calibrated for financial prose. Do not wire as a hard gate until calibrated
    on labelled financial pairs."""
    if not hits:
        return True
    return max(hit["rerank_score"] for hit in hits) < min_score
