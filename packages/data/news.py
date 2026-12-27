"""Bounded, allowlist-only news/event ingestion providers."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Iterable

from defusedxml import ElementTree as DefusedET
from defusedxml.common import DefusedXmlException

from packages.core.contracts import SourceClass, utc_now
from packages.core.events import MarketEvent
from packages.core.net_security import fetch_allowlisted_bytes


class ManualNewsProvider:
    """In-memory / manual event adapter."""

    def __init__(self, events: list[MarketEvent] | None = None) -> None:
        self._events: list[MarketEvent] = list(events or [])

    def submit(self, event: MarketEvent) -> MarketEvent:
        self._events.append(event)
        return event

    def fetch_events(self, limit: int = 20) -> list[MarketEvent]:
        return list(self._events[: max(0, min(limit, 100))])


class SafeRssNewsProvider:
    """Allowlisted HTTPS RSS/Atom reader with SSRF protection and size/count caps."""

    def __init__(
        self,
        feed_url: str,
        allowed_hosts: Iterable[str],
        *,
        source_id: str = "rss-feed",
        max_bytes: int = 512_000,
        timeout_seconds: float = 15.0,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._feed_url = feed_url
        self._allowed_hosts = frozenset(h.lower() for h in allowed_hosts)
        self._source_id = source_id
        self._max_bytes = max_bytes
        self._timeout = timeout_seconds
        self._headers = dict(headers) if headers else None

    @staticmethod
    def _parse_ts(raw: str) -> datetime:
        raw = raw.strip()
        if not raw:
            return utc_now()
        try:
            return parsedate_to_datetime(raw).astimezone(timezone.utc)
        except (TypeError, ValueError):
            pass
        try:
            iso = raw.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except ValueError:
            return utc_now()

    def parse_xml(self, raw: bytes, limit: int = 20) -> list[MarketEvent]:
        """Parse RSS <item> or Atom <entry> XML bytes safely via defusedxml."""
        upper_raw = raw.upper()
        if b"<!ENTITY" in upper_raw or b"<!DOCTYPE" in upper_raw:
            raise ValueError("Refusing XML feed containing DOCTYPE or ENTITY declarations")
        try:
            root = DefusedET.fromstring(raw.decode("utf-8", errors="replace"))
        except DefusedXmlException as exc:
            raise ValueError(f"Unsafe XML feed rejected: {type(exc).__name__}") from exc

        events: list[MarketEvent] = []
        cap = max(1, min(limit, 50))
        items = root.findall(".//item")
        if items:
            for item in items[:cap]:
                title = (item.findtext("title") or "").strip()
                if not title:
                    continue
                link = (item.findtext("link") or "").strip() or None
                ts = self._parse_ts(item.findtext("pubDate") or "")
                events.append(
                    MarketEvent(
                        headline=title[:500],
                        timestamp=ts,
                        asset_class="Equities",
                        sentiment_score=0.0,
                        source_id=self._source_id,
                        source_type=SourceClass.NEWS,
                        source_url=link[:1024] if link else None,
                        data_origin="provider",
                    )
                )
            return events

        # Atom 1.0 <entry> fallback (used by SEC EDGAR current-filings Atom feed).
        atom_ns = "{http://www.w3.org/2005/Atom}"
        entries = root.findall(f".//{atom_ns}entry") or root.findall(".//entry")
        for entry in entries[:cap]:
            title = (entry.findtext(f"{atom_ns}title") or entry.findtext("title") or "").strip()
            if not title:
                continue
            link_el = entry.find(f"{atom_ns}link")
            if link_el is None:
                link_el = entry.find("link")
            link = (link_el.attrib.get("href") if link_el is not None else None) or None
            pub_raw = (
                entry.findtext(f"{atom_ns}updated")
                or entry.findtext(f"{atom_ns}published")
                or entry.findtext("updated")
                or entry.findtext("published")
                or ""
            )
            ts = self._parse_ts(pub_raw)
            events.append(
                MarketEvent(
                    headline=title[:500],
                    timestamp=ts,
                    asset_class="Equities",
                    sentiment_score=0.0,
                    source_id=self._source_id,
                    source_type=SourceClass.NEWS,
                    source_url=link[:1024] if link else None,
                    data_origin="provider",
                )
            )
        return events

    def fetch_events(self, limit: int = 20) -> list[MarketEvent]:
        raw, _, _ = fetch_allowlisted_bytes(
            self._feed_url,
            allowed_hosts=self._allowed_hosts,
            headers=self._headers,
            timeout_seconds=self._timeout,
            max_bytes=self._max_bytes,
            max_redirects=2,
        )
        return self.parse_xml(raw, limit=limit)
