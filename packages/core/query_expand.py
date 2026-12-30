"""Deterministic, grounded financial terminology expansion for retrieval (finalai.md §4.3).

Expands an event headline with conservative SEC Item 1A risk-factor synonyms
ONLY when matching trigger concepts actually appear in the headline.
Zero LLM calls, zero unrelated entities, 100% reproducible.
"""

from __future__ import annotations

import re

# (trigger regex, concise SEC 10-K Item 1A expansion terms)
_DOMAIN_EXPANSIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b(?:cyber|ransomware|breach|hack(?:ed|ing)?|phishing|malware|data\s+leak|outage)\b", re.IGNORECASE),
        "information security cybersecurity incident unauthorized access business continuity systems disruption",
    ),
    (
        re.compile(r"\b(?:supply\s+chain|shortage|supplier|factory|manufacturing|shipment|chip|semiconductor|foundry)\b", re.IGNORECASE),
        "third-party suppliers manufacturing concentration components logistics operations interruption",
    ),
    (
        re.compile(r"\b(?:tariff|sanction|export|embargo|trade\s+war|customs|restriction|ban)\b", re.IGNORECASE),
        "international trade regulations export controls tariffs geopolitical government restrictions",
    ),
    (
        re.compile(r"\b(?:lawsuit|litigation|sued|antitrust|subpoena|probe|investigation|fine|penalty|doj|ftc|sec)\b", re.IGNORECASE),
        "legal proceedings regulatory enforcement litigation claims fines government investigations",
    ),
    (
        re.compile(r"\b(?:rate\s+hike|interest\s+rate|fed|federal\s+reserve|inflation|monetary|treasury|yield)\b", re.IGNORECASE),
        "interest rates macroeconomic inflation monetary policy borrowing costs credit markets",
    ),
    (
        re.compile(r"\b(?:fx|currency|exchange\s+rate|dollar|euro|yen|yuan)\b", re.IGNORECASE),
        "foreign currency exchange rate fluctuations international revenue translation hedging",
    ),
    (
        re.compile(r"\b(?:liquidity|default|downgrade|debt|refinanc|covenant|bankrupt|credit\s+rating)\b", re.IGNORECASE),
        "liquidity indebtedness credit ratings debt covenants capital resources cash flows",
    ),
    (
        re.compile(r"\b(?:ai|artificial\s+intelligence|model|privacy|gdpr|copyright|bias)\b", re.IGNORECASE),
        "artificial intelligence data privacy regulatory compliance intellectual property liability",
    ),
    (
        re.compile(r"\b(?:recall|defect|safety|crash|autopilot|battery|fire)\b", re.IGNORECASE),
        "product defects recalls safety liability warranty claims regulatory actions",
    ),
)


def expand_financial_query(query: str, *, max_extra_terms: int = 12) -> str:
    """Return `query` plus grounded SEC Item 1A terminology matching the headline."""
    clean = query.strip()
    if not clean:
        return ""
    existing = set(re.findall(r"[a-z0-9]{2,}", clean.lower()))
    extras: list[str] = []
    seen: set[str] = set()
    for pattern, terms in _DOMAIN_EXPANSIONS:
        if pattern.search(clean):
            for tok in terms.split():
                low = tok.lower()
                if low not in existing and low not in seen:
                    seen.add(low)
                    extras.append(tok)
                    if len(extras) >= max_extra_terms:
                        return f"{clean} {' '.join(extras)}"
    if not extras:
        return clean
    return f"{clean} {' '.join(extras)}"


def matched_expansion_groups(query: str) -> list[str]:
    """Return compact diagnostic labels for which expansion rules matched."""
    labels = [
        "cyber", "supply_chain", "trade", "legal", "macro_rates",
        "fx", "credit_liquidity", "ai_privacy", "product_safety",
    ]
    return [
        label
        for label, (pat, _) in zip(labels, _DOMAIN_EXPANSIONS)
        if pat.search(query)
    ]
