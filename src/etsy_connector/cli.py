"""Command-line interface for Phonics Planet's strictly read-only Etsy connector."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from .analytics import research_keywords, sync_shop_catalog
from .client import ReadOnlyEtsyClient
from .exceptions import EtsyConnectorError
from .reports import export_research_pdf


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="etsy-connector",
        description="Strictly read-only (HTTP GET-only) Etsy Open API v3 research & shop sync CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("ping", help="Verify ETSY_API_KEY connectivity via GET /openapi-ping.")

    p_research = sub.add_parser(
        "research",
        help="Research active Etsy listings, non-star pricing corridors, and competitor tags.",
    )
    p_research.add_argument("query", help="Search keyword phrase (e.g. 'short a cvc worksheets').")
    p_research.add_argument("--limit", type=int, default=100, help="Max listings to sample (1-100).")
    p_research.add_argument("--min-price", type=float, default=None, help="Optional min USD price filter.")
    p_research.add_argument("--max-price", type=float, default=None, help="Optional max USD price filter.")
    p_research.add_argument(
        "--out",
        default="catalog/research/latest-research.json",
        help="Output JSON snapshot path.",
    )
    p_research.add_argument(
        "--pdf",
        default=None,
        help="Optional path to also render a branded Phonics Planet PDF brief.",
    )

    p_sync = sub.add_parser(
        "sync",
        help="Sync live shop catalog read-only and audit SEO + zero-'UFLI' compliance.",
    )
    p_sync.add_argument("--shop", default=None, help="Etsy shop name (defaults to ETSY_SHOP_NAME).")
    p_sync.add_argument("--shop-id", type=int, default=None, help="Numeric Etsy shop_id.")
    p_sync.add_argument(
        "--out",
        default="catalog/shop-sync/shop-snapshot.json",
        help="Output JSON snapshot path.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        client = ReadOnlyEtsyClient()

        if args.command == "ping":
            result = client.ping()
            print(json.dumps({"ok": True, "ping": result}, indent=2))
            return 0

        if args.command == "research":
            report = research_keywords(
                client,
                args.query,
                limit=args.limit,
                min_price=args.min_price,
                max_price=args.max_price,
                output_path=args.out,
            )
            data = report["verifiedApiData"]
            summary = {
                "ok": True,
                "query": report["query"],
                "outputJson": args.out,
                "totalResultsEstimate": data["totalResultsEstimate"],
                "sampleSize": data["sampleSize"],
                "medianPriceUsd": data["medianPriceUsd"],
                "nonStarMedianPriceUsd": data["nonStarMedianPriceUsd"],
                "avgFavoritesTop20": data["avgFavoritesTop20"],
                "top5ObservedTags": [t["tag"] for t in data["topObservedTags"][:5]],
            }
            if args.pdf:
                pdf_path = export_research_pdf(report, args.pdf)
                summary["outputPdf"] = str(pdf_path)
            print(json.dumps(summary, indent=2))
            return 0

        if args.command == "sync":
            snapshot = sync_shop_catalog(
                client,
                shop_name=args.shop,
                shop_id=args.shop_id,
                output_path=args.out,
            )
            summary = {
                "ok": True,
                "shopName": snapshot["shop"]["shopName"],
                "shopId": snapshot["shop"]["shopId"],
                "outputJson": args.out,
                "totalSyncedActiveListings": snapshot["catalogSummary"]["totalSyncedActiveListings"],
                "medianPriceUsd": snapshot["catalogSummary"]["medianPriceUsd"],
                "listingsWithSeoOrPolicyFlags": snapshot["catalogSummary"]["listingsWithSeoOrPolicyFlags"],
                "criticalUfliViolations": snapshot["catalogSummary"]["criticalUfliViolations"],
            }
            print(json.dumps(summary, indent=2))
            return 0

        parser.error(f"Unknown command: {args.command}")
        return 2

    except EtsyConnectorError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
