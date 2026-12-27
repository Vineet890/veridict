"""Multi-issuer SEC EDGAR 10-K Item 1A ingestion CLI.

Resolves CIKs dynamically via https://www.sec.gov/files/company_tickers.json
(cached in memory, throttled <= 2 req/s, requires SEC_USER_AGENT with contact
email in .env) and ingests latest 10-K Item 1A risk factors with full provenance.

Usage:
  uv run python -m tools.ingest_edgar
  uv run python -m tools.ingest_edgar --tickers AAPL,TSLA,NVDA,MSFT,AMZN
  uv run python -m tools.ingest_edgar --all
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone

from packages.core.entities import DEFAULT_ENTRIES
from packages.core.ingest import ingest_text
from packages.data.sec_edgar import (
    SecEdgarProvider,
    extract_risk_factors,
    resolve_ciks_from_sec,
    to_document,
)
from packages.db.repository import stats

# Default real-world corpus leaves several supported registry issuers unloaded
# (e.g. NKE, SBUX) so abstain-on-missing-evidence remains demonstrably testable.
DEFAULT_CORPUS_TICKERS = (
    "AAPL",
    "TSLA",
    "NVDA",
    "MSFT",
    "AMZN",
    "GOOGL",
    "META",
    "JPM",
)


def ingest_issuers(tickers: list[str], *, dry_run: bool = False) -> list[dict]:
    cik_map = resolve_ciks_from_sec(tickers)
    provider = SecEdgarProvider()
    results: list[dict] = []

    for ticker in tickers:
        sym = ticker.strip().upper()
        cik = cik_map.get(sym)
        if not cik:
            print(f"{sym}: CIK not found in SEC company_tickers.json, skipped")
            results.append({"ticker": sym, "status": "cik_missing", "chunks_written": 0})
            continue
        if dry_run:
            print(f"{sym}: resolved CIK {cik} (dry-run)")
            results.append({"ticker": sym, "cik": cik, "status": "dry_run", "chunks_written": 0})
            continue
        try:
            filing = provider.fetch_latest_10k(cik)
            body = extract_risk_factors(filing["html"])
            if not body:
                print(f"{sym} ({cik}): no Item 1A found, skipped")
                results.append({"ticker": sym, "cik": cik, "status": "no_item_1a", "chunks_written": 0})
                continue
            res = ingest_text(
                source_id=f"sec:{filing['accession']}",
                title=f"{filing['company']} 10-K {filing['filing_date']} - Item 1A",
                source_type="sec_10k",
                raw_text=to_document(body),
                url=filing["url"],
                published_at=datetime.fromisoformat(filing["filing_date"]).replace(
                    tzinfo=timezone.utc
                ),
                metadata={
                    "source": "SEC EDGAR",
                    "ticker": sym,
                    "cik": cik.zfill(10),
                    "form": "10-K",
                    "accession": filing["accession"],
                    "filed_date": filing["filing_date"],
                    "retrieved_at": filing["retrieved_at"],
                    "raw_html_hash": filing["raw_html_hash"],
                },
                raw_content_hash=filing["raw_html_hash"],
            )
            print(f"{sym} ({cik}): {res}")
            results.append({"ticker": sym, "cik": cik, "accession": filing["accession"], "filed_date": filing["filing_date"], **res})
        except Exception as exc:  # noqa: BLE001 -- continue remaining issuers on single failure
            print(f"{sym} ({cik}): ERROR {type(exc).__name__}: {exc}")
            results.append({"ticker": sym, "cik": cik, "status": f"error:{type(exc).__name__}", "chunks_written": 0})

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-issuer SEC EDGAR 10-K Item 1A ingestion")
    parser.add_argument("--tickers", help="Comma-separated tickers (default: curated 8-issuer basket)")
    parser.add_argument("--all", action="store_true", help="Ingest all supported issuers in entity registry")
    parser.add_argument("--dry-run", action="store_true", help="Resolve CIKs only; do not download filings")
    args = parser.parse_args()

    if args.all:
        tickers = [e.ticker for e in DEFAULT_ENTRIES]
    elif args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    else:
        tickers = list(DEFAULT_CORPUS_TICKERS)

    ingest_issuers(tickers, dry_run=args.dry_run)
    if not args.dry_run:
        print("DB stats:", stats())


if __name__ == "__main__":
    main()
