"""Deterministic, versioned entity resolution with context disambiguation."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from packages.core.contracts import ResolutionStatus, utc_now

MAPPING_VERSION = "sec-cik-registry-v2"
MAPPING_SOURCE = "static:sec-cik-registry"


class EntityMappingEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ticker: str
    company_name: str
    cik: str | None = None
    aliases: tuple[str, ...]
    version: str = MAPPING_VERSION
    source: str = MAPPING_SOURCE
    ambiguous_aliases: tuple[str, ...] = ()
    case_sensitive_aliases: tuple[str, ...] = ()


class ResolvedEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str
    company_name: str
    cik: str | None = None
    mapping_source: str = MAPPING_SOURCE
    mapping_version: str = MAPPING_VERSION
    match_reason: str
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)


class EntityCorrection(BaseModel):
    """Append-only manual correction record; never mutates prior resolutions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    correction_id: str
    alias: str
    tickers: list[str]
    actor_id: str
    reason: str
    version: str
    created_at: datetime = Field(default_factory=utc_now)


class EntityResolutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ResolutionStatus
    entities: list[ResolvedEntity] = Field(default_factory=list)
    tickers: list[str] = Field(default_factory=list)
    ambiguous_candidates: list[str] = Field(default_factory=list)
    unresolved_mentions: list[str] = Field(default_factory=list)
    mapping_version: str = MAPPING_VERSION
    resolution_kind: Literal["issuer", "macro", "manual_override", "none"] = "none"


DEFAULT_ENTRIES: tuple[EntityMappingEntry, ...] = (
    EntityMappingEntry(
        ticker="AAPL",
        company_name="Apple Inc.",
        cik="0000320193",
        aliases=("apple", "aapl", "iphone", "macbook"),
    ),
    EntityMappingEntry(
        ticker="TSLA",
        company_name="Tesla, Inc.",
        cik="0001318605",
        aliases=("tesla", "tsla", "gigafactory"),
    ),
    EntityMappingEntry(
        ticker="MSFT",
        company_name="Microsoft Corporation",
        cik="0000789019",
        aliases=("microsoft", "msft"),
    ),
    EntityMappingEntry(
        ticker="NVDA",
        company_name="NVIDIA Corporation",
        cik="0001045810",
        aliases=("nvidia", "nvda"),
    ),
    EntityMappingEntry(
        ticker="AMZN",
        company_name="Amazon.com, Inc.",
        cik="0001018724",
        aliases=("amazon", "amzn", "aws"),
    ),
    EntityMappingEntry(
        ticker="GOOGL",
        company_name="Alphabet Inc.",
        cik="0001652044",
        aliases=("alphabet", "google", "googl", "goog"),
    ),
    EntityMappingEntry(
        ticker="META",
        company_name="Meta Platforms, Inc.",
        cik="0001326801",
        aliases=("meta platforms", "facebook", "meta"),
        ambiguous_aliases=("meta",),
    ),
    # Expanded major-issuer registry (CIK omitted where not locally pinned).
    EntityMappingEntry(ticker="AMD", company_name="Advanced Micro Devices, Inc.", aliases=("advanced micro devices", "amd")),
    EntityMappingEntry(ticker="INTC", company_name="Intel Corporation", aliases=("intel", "intc")),
    EntityMappingEntry(ticker="QCOM", company_name="QUALCOMM Incorporated", aliases=("qualcomm", "qcom")),
    EntityMappingEntry(ticker="AVGO", company_name="Broadcom Inc.", aliases=("broadcom", "avgo")),
    EntityMappingEntry(ticker="ORCL", company_name="Oracle Corporation", aliases=("oracle corporation", "oracle corp", "orcl"), ambiguous_aliases=("oracle",)),
    EntityMappingEntry(ticker="CRM", company_name="Salesforce, Inc.", aliases=("salesforce", "crm")),
    EntityMappingEntry(ticker="ADBE", company_name="Adobe Inc.", aliases=("adobe", "adbe")),
    EntityMappingEntry(ticker="IBM", company_name="International Business Machines Corporation", aliases=("ibm",)),
    EntityMappingEntry(ticker="CSCO", company_name="Cisco Systems, Inc.", aliases=("cisco", "csco")),
    EntityMappingEntry(ticker="NFLX", company_name="Netflix, Inc.", aliases=("netflix", "nflx")),
    EntityMappingEntry(ticker="JPM", company_name="JPMorgan Chase & Co.", aliases=("jpmorgan", "jp morgan", "jpm")),
    EntityMappingEntry(ticker="BAC", company_name="Bank of America Corporation", aliases=("bank of america", "bofa", "bac")),
    EntityMappingEntry(ticker="WFC", company_name="Wells Fargo & Company", aliases=("wells fargo", "wfc")),
    EntityMappingEntry(ticker="GS", company_name="The Goldman Sachs Group, Inc.", aliases=("goldman sachs", "goldman"), case_sensitive_aliases=("GS",)),
    EntityMappingEntry(ticker="MS", company_name="Morgan Stanley", aliases=("morgan stanley",), case_sensitive_aliases=("MS",)),
    EntityMappingEntry(ticker="C", company_name="Citigroup Inc.", aliases=("citigroup", "citibank")),
    EntityMappingEntry(ticker="BLK", company_name="BlackRock, Inc.", aliases=("blackrock", "blk")),
    EntityMappingEntry(ticker="V", company_name="Visa Inc.", aliases=("visa inc", "visa corp"), case_sensitive_aliases=("V",)),
    EntityMappingEntry(ticker="MA", company_name="Mastercard Incorporated", aliases=("mastercard",), case_sensitive_aliases=("MA",)),
    EntityMappingEntry(ticker="PYPL", company_name="PayPal Holdings, Inc.", aliases=("paypal", "pypl")),
    EntityMappingEntry(ticker="XOM", company_name="Exxon Mobil Corporation", aliases=("exxon", "exxonmobil", "exxon mobil", "xom")),
    EntityMappingEntry(ticker="CVX", company_name="Chevron Corporation", aliases=("chevron", "cvx")),
    EntityMappingEntry(ticker="JNJ", company_name="Johnson & Johnson", aliases=("johnson & johnson", "johnson and johnson", "jnj")),
    EntityMappingEntry(ticker="PFE", company_name="Pfizer Inc.", aliases=("pfizer", "pfe")),
    EntityMappingEntry(ticker="UNH", company_name="UnitedHealth Group Incorporated", aliases=("unitedhealth", "unh")),
    EntityMappingEntry(ticker="WMT", company_name="Walmart Inc.", aliases=("walmart", "wmt")),
    EntityMappingEntry(ticker="COST", company_name="Costco Wholesale Corporation", aliases=("costco",), case_sensitive_aliases=("COST",)),
    EntityMappingEntry(ticker="HD", company_name="The Home Depot, Inc.", aliases=("home depot",), case_sensitive_aliases=("HD",)),
    EntityMappingEntry(ticker="DIS", company_name="The Walt Disney Company", aliases=("disney", "walt disney"), case_sensitive_aliases=("DIS",)),
    EntityMappingEntry(ticker="BA", company_name="The Boeing Company", aliases=("boeing",), case_sensitive_aliases=("BA",)),
    EntityMappingEntry(ticker="LMT", company_name="Lockheed Martin Corporation", aliases=("lockheed martin", "lockheed", "lmt")),
    EntityMappingEntry(ticker="RTX", company_name="RTX Corporation", aliases=("raytheon", "rtx")),
    EntityMappingEntry(ticker="CAT", company_name="Caterpillar Inc.", aliases=("caterpillar",), case_sensitive_aliases=("CAT",)),
    EntityMappingEntry(ticker="GE", company_name="GE Aerospace", aliases=("general electric", "ge aerospace"), case_sensitive_aliases=("GE",)),
    EntityMappingEntry(ticker="GM", company_name="General Motors Company", aliases=("general motors",), case_sensitive_aliases=("GM",)),
    EntityMappingEntry(ticker="F", company_name="Ford Motor Company", aliases=("ford motor",), case_sensitive_aliases=("F",)),
    EntityMappingEntry(ticker="NKE", company_name="NIKE, Inc.", aliases=("nike", "nke")),
    EntityMappingEntry(ticker="KO", company_name="The Coca-Cola Company", aliases=("coca-cola", "coca cola"), case_sensitive_aliases=("KO",)),
    EntityMappingEntry(ticker="PEP", company_name="PepsiCo, Inc.", aliases=("pepsico", "pepsi", "pep")),
    EntityMappingEntry(ticker="MCD", company_name="McDonald's Corporation", aliases=("mcdonald's", "mcdonalds", "mcd")),
    EntityMappingEntry(ticker="SBUX", company_name="Starbucks Corporation", aliases=("starbucks", "sbux")),
    EntityMappingEntry(ticker="UBER", company_name="Uber Technologies, Inc.", aliases=("uber technologies", "uber")),
    EntityMappingEntry(ticker="DAL", company_name="Delta Air Lines, Inc.", aliases=("delta air lines", "delta airlines", "dal"), ambiguous_aliases=("delta",)),
    EntityMappingEntry(ticker="XYZ", company_name="Block, Inc.", aliases=("block, inc", "block inc", "square inc"), ambiguous_aliases=("block", "square")),
    EntityMappingEntry(ticker="TGT", company_name="Target Corporation", aliases=("target corporation", "target corp", "tgt"), ambiguous_aliases=("target",)),
)

# Strong monetary-policy phrases always indicate macro news.
_STRONG_MACRO_PATTERN = re.compile(
    r"\b(federal\s+reserve|fomc|interest\s+rates?|central\s+bank|monetary\s+policy|rate\s+(?:hike|cut))\b",
    re.IGNORECASE,
)
# Standalone "Fed" must NOT appear in idiomatic non-macro uses ("fed up", "well fed", "fed cattle").
_FED_IDIOM_PATTERN = re.compile(
    r"\b(?:fed\s+up|fed\s+cattle|fed\s+livestock|fed\s+into|fed\s+the|"
    r"well[- ]fed|breast[- ]fed|hand[- ]fed|spoon[- ]fed|force[- ]fed|overfed|underfed|"
    r"(?:have|has|had|was|were|been|being|are|is|be|they|we|he|she|who)\s+fed)\b",
    re.IGNORECASE,
)
_FED_FINANCE_CONTEXT = re.compile(
    r"\b(?:rate|rates|bps|basis\s+points?|hike|hikes|cut|cuts|chair|powell|"
    r"inflation|minutes|hawkish|dovish|tightening|easing|treasury|qt|qe|"
    r"monetary|policy|pause|decision|meeting|balance\s+sheet)\b",
    re.IGNORECASE,
)

# Common-word collisions that should NOT resolve to a listed company unless
# corporate or financial context is present.
_NON_COMPANY_CONTEXT: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    "apple": (
        re.compile(
            r"\b(?:harvest|orchard|pie|cider|fruit|juice|tree|trees|picking|sauce|"
            r"vinegar|crop|crops|farm|farmer|farmers|grower|growers|bushel|gala|"
            r"honeycrisp|granny\s+smith|seed|seeds|peel|baking|recipe)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:inc|corp|aapl|stock|shares|earnings|iphone|macbook|ipad|ios|"
            r"sec|10-k|tariff|sanctions?|supply\s+chain|litigation|antitrust|"
            r"quarter|quarterly|revenue|margin|cupertino|tim\s+cook|dividend)\b",
            re.IGNORECASE,
        ),
    ),
    "amazon": (
        re.compile(
            r"\b(?:rainforest|river|basin|jungle|deforestation|ecosystem|biodiversity|"
            r"wildlife|brazil|peru|colombia|tributary|forest|canopy|indigenous|tribe|"
            r"species|wetland|drought)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"\b(?:inc|com|amzn|aws|prime|stock|shares|earnings|retail|e-commerce|"
            r"warehouse|fulfillment|cloud|quarter|quarterly|revenue|jassy|bezos)\b",
            re.IGNORECASE,
        ),
    ),
}

_AMBIGUOUS_TERMS: dict[str, tuple[str, ...]] = {
    "meta": ("META",),
    "delta": ("DAL",),
    "square": ("XYZ",),
    "block": ("XYZ",),
    "oracle": ("ORCL",),
    "target": ("TGT",),
}
# Macro events default to the original tracked demonstration universe when no
# portfolio ticker universe is supplied, preserving existing test expectations.
DEFAULT_MACRO_UNIVERSE: tuple[str, ...] = ("AAPL", "TSLA")

_STOP_UPPER = {
    "US", "UK", "EU", "AI", "SEC", "GDP", "CPI", "CEO", "CFO", "COO", "IPO",
    "ETF", "USD", "EUR", "GBP", "JPY", "FX", "Q1", "Q2", "Q3", "Q4", "FY",
    "YOY", "QOQ", "BPS", "API", "IT", "TV", "PR", "HR", "UN", "OK", "IN",
    "ON", "AT", "TO", "OF", "NO", "OR", "AS", "BY", "IS", "BE", "AM", "PM",
}


def _is_macro_headline(text: str) -> bool:
    if _STRONG_MACRO_PATTERN.search(text):
        return True
    if not re.search(r"\bfed\b", text, re.IGNORECASE):
        return False
    # Strip known idiomatic uses first so "Fed up customers..." never triggers macro.
    scrubbed = _FED_IDIOM_PATTERN.sub(" ", text)
    if not re.search(r"\bfed\b", scrubbed, re.IGNORECASE):
        return False
    # Accept capitalized "Fed" or lowercase "fed" with monetary context.
    return bool(re.search(r"\bFed\b", scrubbed) or _FED_FINANCE_CONTEXT.search(scrubbed))


def _is_non_company_collision(alias: str, text: str) -> bool:
    rule = _NON_COMPANY_CONTEXT.get(alias)
    if rule is None:
        return False
    collision_pat, finance_pat = rule
    return bool(collision_pat.search(text) and not finance_pat.search(text))


class EntityMappingRegistry:
    def __init__(self, entries: tuple[EntityMappingEntry, ...] = DEFAULT_ENTRIES) -> None:
        self._entries: dict[str, EntityMappingEntry] = {e.ticker: e for e in entries}
        self._corrections: list[EntityCorrection] = []

    @property
    def corrections(self) -> list[EntityCorrection]:
        return list(self._corrections)

    def add_correction(self, correction: EntityCorrection) -> None:
        """Append a manual correction without erasing prior mapping history."""
        self._corrections.append(correction)

    def resolve(
        self,
        headline: str,
        *,
        universe: list[str] | None = None,
        disambiguator: Callable[[str, list[str]], list[str]] | None = None,
    ) -> EntityResolutionResult:
        text = headline.strip()
        if not text:
            return EntityResolutionResult(
                status=ResolutionStatus.UNRESOLVED,
                unresolved_mentions=["<empty headline>"],
            )

        lower = text.lower()
        found: dict[str, ResolvedEntity] = {}
        ambiguous: list[str] = []

        # Apply latest append-only manual corrections first if matching word boundary.
        for corr in reversed(self._corrections):
            pattern = re.compile(rf"\b{re.escape(corr.alias.lower())}\b")
            if pattern.search(lower):
                entities = [
                    ResolvedEntity(
                        ticker=t.upper(),
                        company_name=self._entries[t.upper()].company_name
                        if t.upper() in self._entries
                        else t.upper(),
                        cik=self._entries[t.upper()].cik
                        if t.upper() in self._entries
                        else None,
                        mapping_source=f"manual:{corr.actor_id}",
                        mapping_version=corr.version,
                        match_reason=f"manual_correction:{corr.correction_id}",
                        confidence=1.0,
                    )
                    for t in corr.tickers
                ]
                return EntityResolutionResult(
                    status=ResolutionStatus.RESOLVED,
                    entities=entities,
                    tickers=sorted({e.ticker for e in entities}),
                    mapping_version=corr.version,
                    resolution_kind="manual_override",
                )

        # Standalone ambiguous words when not disambiguated by full company name.
        full_name_present = {
            "meta": "meta platforms" in lower,
            "delta": "delta air" in lower,
            "square": "square inc" in lower,
            "block": "block inc" in lower or "block, inc" in lower,
            "oracle": "oracle corp" in lower or "oracle corporation" in lower,
            "target": "target corp" in lower or "target corporation" in lower,
        }
        for term, candidates in _AMBIGUOUS_TERMS.items():
            if re.search(rf"\b{re.escape(term)}\b", lower) and not full_name_present.get(term, False):
                ambiguous.extend(candidates)

        for entry in self._entries.values():
            matched = False
            for alias in entry.aliases:
                if alias in entry.ambiguous_aliases:
                    continue
                if re.search(rf"\b{re.escape(alias)}\b", lower):
                    if _is_non_company_collision(alias, text):
                        continue
                    found[entry.ticker] = ResolvedEntity(
                        ticker=entry.ticker,
                        company_name=entry.company_name,
                        cik=entry.cik,
                        mapping_source=entry.source,
                        mapping_version=entry.version,
                        match_reason=f"alias:{alias}",
                        confidence=1.0,
                    )
                    matched = True
                    break
            if matched:
                continue
            for cs_alias in entry.case_sensitive_aliases:
                if re.search(rf"\b{re.escape(cs_alias)}\b", text):
                    found[entry.ticker] = ResolvedEntity(
                        ticker=entry.ticker,
                        company_name=entry.company_name,
                        cik=entry.cik,
                        mapping_source=entry.source,
                        mapping_version=entry.version,
                        match_reason=f"ticker:{cs_alias}",
                        confidence=0.95,
                    )
                    break

        if ambiguous and not found and disambiguator is not None:
            chosen = [t.upper() for t in disambiguator(text, sorted(set(ambiguous))) if t.upper() in self._entries]
            if chosen:
                for ticker in chosen:
                    entry = self._entries[ticker]
                    found[ticker] = ResolvedEntity(
                        ticker=ticker,
                        company_name=entry.company_name,
                        cik=entry.cik,
                        mapping_source="disambiguator",
                        mapping_version=entry.version,
                        match_reason="disambiguator",
                        confidence=0.85,
                    )
                ambiguous = []

        if _is_macro_headline(text):
            macro_tickers = (
                sorted({t.upper() for t in universe})
                if universe
                else list(DEFAULT_MACRO_UNIVERSE)
            )
            for ticker in macro_tickers:
                if ticker not in found:
                    entry = self._entries.get(ticker)
                    found[ticker] = ResolvedEntity(
                        ticker=ticker,
                        company_name=entry.company_name if entry else ticker,
                        cik=entry.cik if entry else None,
                        mapping_source=MAPPING_SOURCE,
                        mapping_version=MAPPING_VERSION,
                        match_reason="macro:monetary_policy",
                        confidence=0.8,
                    )
            if ambiguous:
                return EntityResolutionResult(
                    status=ResolutionStatus.AMBIGUOUS,
                    entities=sorted(found.values(), key=lambda e: e.ticker),
                    tickers=sorted(found),
                    ambiguous_candidates=sorted(set(ambiguous)),
                    resolution_kind="macro",
                )
            return EntityResolutionResult(
                status=ResolutionStatus.RESOLVED,
                entities=sorted(found.values(), key=lambda e: e.ticker),
                tickers=sorted(found),
                resolution_kind="macro",
            )

        if ambiguous and not found:
            return EntityResolutionResult(
                status=ResolutionStatus.AMBIGUOUS,
                ambiguous_candidates=sorted(set(ambiguous)),
                resolution_kind="issuer",
            )

        if not found:
            unknown = sorted(set(re.findall(r"\b[A-Z]{2,5}\b", text)) - _STOP_UPPER)
            return EntityResolutionResult(
                status=ResolutionStatus.UNRESOLVED,
                unresolved_mentions=unknown or ["no_known_issuer"],
                resolution_kind="none",
            )

        status = ResolutionStatus.AMBIGUOUS if ambiguous else ResolutionStatus.RESOLVED
        return EntityResolutionResult(
            status=status,
            entities=sorted(found.values(), key=lambda e: e.ticker),
            tickers=sorted(found),
            ambiguous_candidates=sorted(set(ambiguous)),
            resolution_kind="issuer",
        )


DEFAULT_REGISTRY = EntityMappingRegistry()


def resolve_entities_detailed(
    headline: str, *, universe: list[str] | None = None
) -> EntityResolutionResult:
    return DEFAULT_REGISTRY.resolve(headline, universe=universe)


def resolve_entities(headline: str) -> list[str]:
    """Backwards-compatible wrapper returning sorted resolved tickers."""
    return DEFAULT_REGISTRY.resolve(headline).tickers
