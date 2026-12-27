"""Free, terms-clean government RSS/Atom news ingestion CLI.

Wires the existing SafeRssNewsProvider (allowlisted HTTPS, SSRF guard,
defusedxml XXE protection) to:
  - Federal Reserve Press Releases RSS (www.federalreserve.gov)
  - SEC EDGAR Current 8-K Filings Atom (www.sec.gov)

Usage:
  uv run python -m tools.ingest_news --once
  uv run python -m tools.ingest_news --interval-seconds 900
"""

from __future__ import annotations

import argparse
import hashlib
import os
import time
from dataclasses import dataclass

from dotenv import load_dotenv

from packages.core.contracts import utc_now
from packages.core.ingest import ingest_text
from packages.data.news import SafeRssNewsProvider
from packages.db.repository import stats

load_dotenv()


@dataclass(frozen=True)
class FeedSpec:
    source_id: str
    source_label: str
    url: str
    allowed_hosts: tuple[str, ...]
    needs_sec_ua: bool = False


PUBLIC_FEEDS: tuple[FeedSpec, ...] = (
    FeedSpec(
        source_id="rss:fed-press",
        source_label="Federal Reserve Press Releases",
        url="https://www.federalreserve.gov/feeds/press_all.xml",
        allowed_hosts=("www.federalreserve.gov",),
        needs_sec_ua=False,
    ),
    FeedSpec(
        source_id="rss:sec-8k",
        source_label="SEC EDGAR RSS",
        url="https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&owner=exclude&count=20&output=atom",
        allowed_hosts=("www.sec.gov",),
        needs_sec_ua=True,
    ),
)


def ingest_feeds(
    feeds: tuple[FeedSpec, ...] = PUBLIC_FEEDS,
    *,
    limit_per_feed: int = 15,
) -> list[dict]:
    sec_ua = os.getenv("SEC_USER_AGENT", "").strip()
    results: list[dict] = []

    for spec in feeds:
        headers = {"User-Agent": sec_ua} if (spec.needs_sec_ua and sec_ua) else None
        if spec.needs_sec_ua and (not sec_ua or "@" not in sec_ua):
            print(f"{spec.source_id}: SEC_USER_AGENT missing contact email, skipped")
            results.append({"feed": spec.source_id, "status": "skipped_no_ua", "ingested": 0})
            continue
        provider = SafeRssNewsProvider(
            spec.url,
            allowed_hosts=spec.allowed_hosts,
            source_id=spec.source_id,
            headers=headers,
        )
        try:
            events = provider.fetch_events(limit=limit_per_feed)
        except Exception as exc:  # noqa: BLE001 -- fail-open per feed
            print(f"{spec.source_id}: ERROR {type(exc).__name__}: {exc}")
            results.append({"feed": spec.source_id, "status": f"error:{type(exc).__name__}", "ingested": 0})
            continue

        ingested = 0
        unchanged = 0
        for ev in events:
            digest = hashlib.sha256(
                f"{spec.source_id}|{ev.headline}|{ev.source_url or ''}".encode("utf-8")
            ).hexdigest()[:16]
            published_iso = ev.timestamp.isoformat()
            res = ingest_text(
                source_id=f"{spec.source_id}:{digest}",
                title=f"{spec.source_label}: {ev.headline}"[:512],
                source_type="news",
                raw_text=f"# {ev.headline}\n\nSource: {spec.source_label}\nPublished: {published_iso}\nURL: {ev.source_url or 'n/a'}\n",
                url=ev.source_url,
                published_at=ev.timestamp,
                metadata={
                    "source": spec.source_label,
                    "feed_url": spec.url,
                    "published_at": published_iso,
                    "retrieved_at": utc_now().isoformat(),
                },
            )
            if res["status"] == "ingested":
                ingested += 1
            else:
                unchanged += 1
        print(f"{spec.source_id} ({spec.source_label}): fetched={len(events)} ingested={ingested} unchanged={unchanged}")
        results.append(
            {
                "feed": spec.source_id,
                "source": spec.source_label,
                "fetched": len(events),
                "ingested": ingested,
                "unchanged": unchanged,
            }
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Free public government RSS/Atom news ingestion")
    parser.add_argument("--limit", type=int, default=15, help="Max items per feed (default: 15)")
    parser.add_argument(
        "--interval-seconds",
        type=int,
        default=0,
        help="Optional polling interval in seconds (0 = run once and exit)",
    )
    args = parser.parse_args()

    if args.interval_seconds <= 0:
        ingest_feeds(limit_per_feed=args.limit)
        print("DB stats:", stats())
        return

    print(f"Starting RSS polling loop every {args.interval_seconds}s (Ctrl+C to stop)")
    while True:
        ingest_feeds(limit_per_feed=args.limit)
        time.sleep(max(60, args.interval_seconds))


if __name__ == "__main__":
    main()
