"""Market research, shop catalog sync, and Phonics Planet compliance analytics."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from statistics import median
from typing import Any, Mapping

from .client import ReadOnlyEtsyClient
from .exceptions import EtsyConnectorError

MAX_ETSY_TAG_CHARS = 20
TARGET_ETSY_TAG_COUNT = 13
MAX_RECOMMENDED_TITLE_WORDS = 14  # Phonics Planet SEO rule: <15 words


def parse_etsy_money(price_obj: Mapping[str, Any] | None) -> tuple[float | None, str | None]:
    """Convert an Etsy Money payload (`{amount, divisor, currency_code}`) into `(value, currency)`."""
    if not price_obj or not isinstance(price_obj, Mapping):
        return None, None
    amount = price_obj.get("amount")
    divisor = price_obj.get("divisor")
    currency = price_obj.get("currency_code")
    if amount is None or not divisor:
        return None, str(currency) if currency else None
    try:
        val = round(float(amount) / float(divisor), 2)
    except (TypeError, ValueError, ZeroDivisionError):
        return None, str(currency) if currency else None
    return val, str(currency) if currency else "USD"


def _percentile(sorted_vals: list[float], pct: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    idx = (len(sorted_vals) - 1) * pct
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(sorted_vals[lo], 2)
    weight = idx - lo
    return round(sorted_vals[lo] * (1.0 - weight) + sorted_vals[hi] * weight, 2)


def audit_listing_compliance(listing: Mapping[str, Any]) -> dict[str, Any]:
    """Audit a single Etsy listing against Phonics Planet Phase 1 SEO & UFLI rules."""
    title = str(listing.get("title") or "").strip()
    tags = [str(t).strip() for t in (listing.get("tags") or []) if str(t).strip()]
    words = [w for w in title.split() if w]

    ufli_in_title = "ufli" in title.lower()
    ufli_tags = [t for t in tags if "ufli" in t.lower()]
    overlong_tags = [t for t in tags if len(t) > MAX_ETSY_TAG_CHARS]

    issues: list[str] = []
    if ufli_in_title:
        issues.append("CRITICAL: Forbidden 'UFLI' term found in listing title.")
    if ufli_tags:
        issues.append(f"CRITICAL: Forbidden 'UFLI' term found in tags: {ufli_tags}.")
    if len(tags) < TARGET_ETSY_TAG_COUNT:
        issues.append(f"SEO: Only {len(tags)}/{TARGET_ETSY_TAG_COUNT} Etsy tags populated.")
    if overlong_tags:
        issues.append(f"SEO: Tags exceeding {MAX_ETSY_TAG_CHARS} characters: {overlong_tags}.")
    if len(words) > MAX_RECOMMENDED_TITLE_WORDS:
        issues.append(f"SEO: Title length is {len(words)} words (Phonics Planet target is <15 words).")

    return {
        "listingId": listing.get("listing_id"),
        "title": title,
        "titleWordCount": len(words),
        "tagCount": len(tags),
        "ufliCompliant": not (ufli_in_title or bool(ufli_tags)),
        "overlongTags": overlong_tags,
        "issues": issues,
        "passedAllChecks": len(issues) == 0,
    }


def research_keywords(
    client: ReadOnlyEtsyClient,
    query: str,
    *,
    limit: int = 100,
    min_price: float | None = None,
    max_price: float | None = None,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    """Perform strictly read-only Etsy keyword, tag, and non-star pricing research.

    Separates `verifiedApiData` (observed directly from Etsy Open API v3) from
    `evidenceGovernance` notes so search volume is never fabricated.
    """
    clean_query = (query or "").strip()
    if not clean_query:
        raise EtsyConnectorError("Research keyword query cannot be empty.")

    payload = client.search_active_listings(
        clean_query,
        limit=min(max(limit, 1), 100),
        min_price=min_price,
        max_price=max_price,
    )
    results: list[dict[str, Any]] = list(payload.get("results") or [])
    total_estimate = int(payload.get("count") or len(results))

    usd_prices: list[float] = []
    priced_rows: list[tuple[int, float]] = []
    tag_counter: Counter[str] = Counter()
    taxonomy_counter: Counter[int] = Counter()
    digital_count = 0

    sample_listings: list[dict[str, Any]] = []
    for idx, item in enumerate(results):
        price_val, currency = parse_etsy_money(item.get("price"))
        favs = int(item.get("num_favorers") or 0)
        views = int(item.get("views") or 0)
        is_digital = bool(
            item.get("is_digital")
            or str(item.get("listing_type") or "").lower() == "download"
        )
        if is_digital:
            digital_count += 1

        if price_val is not None and (currency in (None, "USD")):
            usd_prices.append(price_val)
            priced_rows.append((favs, price_val))

        for raw_tag in item.get("tags") or []:
            norm_tag = str(raw_tag).strip().lower()
            if norm_tag:
                tag_counter[norm_tag] += 1

        tax_id = item.get("taxonomy_id")
        if isinstance(tax_id, int):
            taxonomy_counter[tax_id] += 1

        if idx < 25:
            sample_listings.append(
                {
                    "rank": idx + 1,
                    "listingId": item.get("listing_id"),
                    "shopId": item.get("shop_id"),
                    "title": item.get("title"),
                    "price": price_val,
                    "currency": currency,
                    "numFavorers": favs,
                    "views": views,
                    "isDigital": is_digital,
                    "tagCount": len(item.get("tags") or []),
                    "tags": item.get("tags") or [],
                    "url": item.get("url"),
                }
            )

    sorted_prices = sorted(usd_prices)
    med_price = round(float(median(sorted_prices)), 2) if sorted_prices else None

    # Phonics Planet Stage 1 commercial-first triage: discount top 10% star-outlier listings
    non_star_median: float | None = None
    if priced_rows:
        by_favs = sorted(priced_rows, key=lambda pair: pair[0])
        cutoff = max(1, int(math.floor(len(by_favs) * 0.9)))
        non_star_prices = sorted(p for _, p in by_favs[:cutoff])
        non_star_median = round(float(median(non_star_prices)), 2)

    top20 = results[:20]
    avg_favs_top20 = (
        round(sum(int(x.get("num_favorers") or 0) for x in top20) / len(top20), 2)
        if top20
        else 0.0
    )

    top_tags = [
        {
            "tag": tag,
            "observedCount": count,
            "charLength": len(tag),
            "fits20CharLimit": len(tag) <= MAX_ETSY_TAG_CHARS,
            "containsForbiddenUfli": "ufli" in tag.lower(),
        }
        for tag, count in tag_counter.most_common(30)
    ]

    report: dict[str, Any] = {
        "schemaVersion": "1.0.0",
        "generatedAtUtc": datetime.now(timezone.utc).isoformat(),
        "query": clean_query,
        "verifiedApiData": {
            "totalResultsEstimate": total_estimate,
            "sampleSize": len(results),
            "medianPriceUsd": med_price,
            "nonStarMedianPriceUsd": non_star_median,
            "p25PriceUsd": _percentile(sorted_prices, 0.25),
            "p75PriceUsd": _percentile(sorted_prices, 0.75),
            "minPriceUsd": sorted_prices[0] if sorted_prices else None,
            "maxPriceUsd": sorted_prices[-1] if sorted_prices else None,
            "avgFavoritesTop20": avg_favs_top20,
            "digitalListingSharePct": (
                round((digital_count / len(results)) * 100.0, 1) if results else 0.0
            ),
            "topTaxonomyIds": [
                {"taxonomyId": tid, "count": cnt} for tid, cnt in taxonomy_counter.most_common(5)
            ],
            "topObservedTags": top_tags,
            "sampleListings": sample_listings,
        },
        "evidenceGovernance": {
            "source": "Etsy Open API v3 (GET /v3/application/listings/active)",
            "policy": "Strictly Read-Only HTTP GET",
            "searchVolumeDisclaimer": (
                "Etsy Open API v3 does not expose buyer search volume. "
                "totalResultsEstimate measures active competing supply; avgFavoritesTop20 "
                "is an engagement proxy, not direct monthly unit sales."
            ),
        },
    }

    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def resolve_shop_id(
    client: ReadOnlyEtsyClient,
    *,
    shop_id: int | None = None,
    shop_name: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Resolve an Etsy shop's numeric `shop_id` and public shop record."""
    effective_id = shop_id or client.config.default_shop_id
    if effective_id:
        shop_data = client.get_shop(effective_id)
        return int(effective_id), shop_data

    effective_name = (shop_name or client.config.default_shop_name or "").strip()
    if not effective_name:
        raise EtsyConnectorError(
            "Provide --shop (shop name) or --shop-id (or set ETSY_SHOP_NAME / ETSY_SHOP_ID)."
        )

    found = client.find_shops(effective_name, limit=25)
    candidates: list[dict[str, Any]] = list(found.get("results") or [])
    if not candidates:
        raise EtsyConnectorError(f"No public Etsy shop found matching '{effective_name}'.")

    exact = next(
        (c for c in candidates if str(c.get("shop_name") or "").lower() == effective_name.lower()),
        candidates[0],
    )
    resolved_id = int(exact["shop_id"])
    return resolved_id, exact


def sync_shop_catalog(
    client: ReadOnlyEtsyClient,
    *,
    shop_name: str | None = None,
    shop_id: int | None = None,
    output_path: str | Path = "catalog/shop-sync/shop-snapshot.json",
) -> dict[str, Any]:
    """Read-only sync of Phonics Planet's live Etsy shop catalog and compliance audit."""
    resolved_id, shop_meta = resolve_shop_id(client, shop_id=shop_id, shop_name=shop_name)
    sections_resp = client.get_shop_sections(resolved_id)
    sections = list(sections_resp.get("results") or [])
    section_map = {
        int(s["shop_section_id"]): str(s.get("title") or "")
        for s in sections
        if s.get("shop_section_id") is not None
    }

    listings = list(client.iter_all_active_shop_listings(resolved_id))
    normalized_listings: list[dict[str, Any]] = []
    compliance_issues_count = 0
    ufli_violations_count = 0
    prices_usd: list[float] = []
    tag_counter: Counter[str] = Counter()

    for item in listings:
        price_val, currency = parse_etsy_money(item.get("price"))
        if price_val is not None and currency in (None, "USD"):
            prices_usd.append(price_val)

        tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
        for t in tags:
            tag_counter[t.lower()] += 1

        audit = audit_listing_compliance(item)
        if not audit["passedAllChecks"]:
            compliance_issues_count += 1
        if not audit["ufliCompliant"]:
            ufli_violations_count += 1

        sec_id = item.get("shop_section_id")
        normalized_listings.append(
            {
                "listingId": item.get("listing_id"),
                "title": item.get("title"),
                "state": item.get("state"),
                "price": price_val,
                "currency": currency,
                "quantity": item.get("quantity"),
                "numFavorers": int(item.get("num_favorers") or 0),
                "views": int(item.get("views") or 0),
                "isDigital": bool(
                    item.get("is_digital")
                    or str(item.get("listing_type") or "").lower() == "download"
                ),
                "shopSectionId": sec_id,
                "shopSectionTitle": section_map.get(int(sec_id)) if isinstance(sec_id, int) else None,
                "taxonomyId": item.get("taxonomy_id"),
                "tags": tags,
                "url": item.get("url"),
                "complianceAudit": audit,
            }
        )

    sorted_prices = sorted(prices_usd)
    snapshot: dict[str, Any] = {
        "schemaVersion": "1.0.0",
        "syncedAtUtc": datetime.now(timezone.utc).isoformat(),
        "policy": "Strictly Read-Only HTTP GET",
        "shop": {
            "shopId": resolved_id,
            "shopName": shop_meta.get("shop_name"),
            "title": shop_meta.get("title"),
            "currencyCode": shop_meta.get("currency_code"),
            "listingActiveCount": shop_meta.get("listing_active_count", len(normalized_listings)),
            "transactionSoldCount": shop_meta.get("transaction_sold_count"),
            "reviewCount": shop_meta.get("review_count"),
            "reviewAverage": shop_meta.get("review_average"),
            "numFavorers": shop_meta.get("num_favorers"),
            "url": shop_meta.get("url"),
        },
        "sections": [
            {
                "shopSectionId": s.get("shop_section_id"),
                "title": s.get("title"),
                "rank": s.get("rank"),
                "activeListingCount": s.get("active_listing_count"),
            }
            for s in sections
        ],
        "catalogSummary": {
            "totalSyncedActiveListings": len(normalized_listings),
            "medianPriceUsd": round(float(median(sorted_prices)), 2) if sorted_prices else None,
            "minPriceUsd": sorted_prices[0] if sorted_prices else None,
            "maxPriceUsd": sorted_prices[-1] if sorted_prices else None,
            "listingsPassingAllSeoAndPolicyChecks": len(normalized_listings) - compliance_issues_count,
            "listingsWithSeoOrPolicyFlags": compliance_issues_count,
            "criticalUfliViolations": ufli_violations_count,
            "topShopTags": [
                {"tag": tag, "count": count} for tag, count in tag_counter.most_common(25)
            ],
        },
        "listings": normalized_listings,
    }

    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")

    return snapshot
