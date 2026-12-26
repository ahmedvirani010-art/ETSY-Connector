"""Unit tests verifying read-only enforcement, secret redaction, analytics, and CLI."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from urllib.request import Request

from etsy_connector import (
    EtsyAuthError,
    EtsyConfig,
    EtsyRateLimitError,
    MissingCredentialsError,
    ReadOnlyEtsyClient,
    ReadOnlyViolationError,
    UntrustedHostError,
    audit_listing_compliance,
    parse_etsy_money,
    research_keywords,
    sync_shop_catalog,
)


def _json_response(payload: dict, status: int = 200, headers: dict | None = None):
    return status, (headers or {"content-type": "application/json"}), json.dumps(payload).encode("utf-8")


class TestReadOnlyEtsyClient(unittest.TestCase):
    def setUp(self) -> None:
        self.config = EtsyConfig(api_key="testkey123:testsecret456")

    def test_from_env_requires_api_key(self) -> None:
        with self.assertRaises(MissingCredentialsError):
            EtsyConfig.from_env({})

    def test_from_env_combines_keystring_and_shared_secret(self) -> None:
        cfg = EtsyConfig.from_env({"ETSY_API_KEY": "abc", "ETSY_SHARED_SECRET": "xyz"})
        self.assertEqual(cfg.api_key, "abc:xyz")

    def test_from_env_preserves_combined_key(self) -> None:
        cfg = EtsyConfig.from_env({"ETSY_API_KEY": "abc:xyz"})
        self.assertEqual(cfg.api_key, "abc:xyz")

    def test_blocks_all_non_get_methods(self) -> None:
        called = False

        def transport(_req: Request, _timeout: float):
            nonlocal called
            called = True
            return _json_response({})

        client = ReadOnlyEtsyClient(self.config, transport=transport)
        for verb in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(verb=verb):
                with self.assertRaises(ReadOnlyViolationError):
                    client.request(verb, "/shops/1/listings")
        self.assertFalse(called, "Network transport must never be invoked for non-GET methods.")

    def test_blocks_non_https_and_untrusted_hosts(self) -> None:
        with self.assertRaises(UntrustedHostError):
            ReadOnlyEtsyClient(EtsyConfig(api_key="k:s", base_url="http://openapi.etsy.com/v3/application"))
        with self.assertRaises(UntrustedHostError):
            ReadOnlyEtsyClient(EtsyConfig(api_key="k:s", base_url="https://evil.example.com/v3/application"))

    def test_sends_x_api_key_header_and_redacts_on_auth_error(self) -> None:
        seen_headers: dict[str, str] = {}

        def transport(req: Request, _timeout: float):
            seen_headers.update({k.lower(): v for k, v in req.headers.items()})
            return _json_response(
                {"error": "Invalid key testkey123:testsecret456"},
                status=401,
            )

        client = ReadOnlyEtsyClient(self.config, transport=transport)
        with self.assertRaises(EtsyAuthError) as ctx:
            client.ping()
        self.assertEqual(seen_headers.get("x-api-key"), "testkey123:testsecret456")
        self.assertNotIn("testsecret456", str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))

    def test_retries_429_then_succeeds(self) -> None:
        calls = {"count": 0}
        sleeps: list[float] = []

        def transport(_req: Request, _timeout: float):
            calls["count"] += 1
            if calls["count"] == 1:
                return _json_response({"error": "rate limited"}, status=429, headers={"retry-after": "0.5"})
            return _json_response({"application_id": 999})

        client = ReadOnlyEtsyClient(self.config, transport=transport, sleep_fn=sleeps.append)
        res = client.ping()
        self.assertEqual(res["application_id"], 999)
        self.assertEqual(calls["count"], 2)
        self.assertEqual(sleeps, [0.5])

    def test_exhausts_429_retries_and_raises_rate_limit_error(self) -> None:
        sleeps: list[float] = []

        def transport(_req: Request, _timeout: float):
            return _json_response({"error": "too many requests"}, status=429)

        client = ReadOnlyEtsyClient(
            EtsyConfig(api_key="k:s", max_retries=1),
            transport=transport,
            sleep_fn=sleeps.append,
        )
        with self.assertRaises(EtsyRateLimitError):
            client.ping()
        self.assertEqual(len(sleeps), 1)


class TestAnalyticsAndCompliance(unittest.TestCase):
    def test_parse_etsy_money(self) -> None:
        self.assertEqual(parse_etsy_money({"amount": 499, "divisor": 100, "currency_code": "USD"}), (4.99, "USD"))
        self.assertEqual(parse_etsy_money(None), (None, None))

    def test_audit_listing_compliance_flags_ufli_and_seo(self) -> None:
        bad = {
            "listing_id": 101,
            "title": "Short A CVC Worksheets UFLI Aligned Printable PDF Packet for Kindergarten First Grade Reading Centers Homeschool",
            "tags": ["ufli phonics", "this tag is definitely way too long for etsy"],
        }
        res = audit_listing_compliance(bad)
        self.assertFalse(res["ufliCompliant"])
        self.assertFalse(res["passedAllChecks"])
        self.assertEqual(len(res["overlongTags"]), 1)
        self.assertGreaterEqual(len(res["issues"]), 4)

    def test_audit_listing_compliance_passes_clean_listing(self) -> None:
        clean = {
            "listing_id": 102,
            "title": "Short A CVC Blending Cards Printable Phonics Kit",
            "tags": [f"tag {i}" for i in range(13)],
        }
        res = audit_listing_compliance(clean)
        self.assertTrue(res["ufliCompliant"])
        self.assertTrue(res["passedAllChecks"])

    def test_research_keywords_computes_non_star_median_and_tags(self) -> None:
        listings = [
            {
                "listing_id": i,
                "shop_id": 500 + i,
                "title": f"CVC Kit {i}",
                "price": {"amount": 300 + i * 100, "divisor": 100, "currency_code": "USD"},
                "num_favorers": i * 10,
                "views": i * 50,
                "is_digital": True,
                "tags": ["cvc words", "phonics printable"],
                "taxonomy_id": 2078,
                "url": f"https://www.etsy.com/listing/{i}",
            }
            for i in range(1, 11)
        ]

        def transport(_req: Request, _timeout: float):
            return _json_response({"count": 420, "results": listings})

        client = ReadOnlyEtsyClient(EtsyConfig(api_key="k:s"), transport=transport)
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "research.json"
            report = research_keywords(client, "short a cvc", output_path=out_file)
            self.assertTrue(out_file.exists())
            data = report["verifiedApiData"]
            self.assertEqual(data["totalResultsEstimate"], 420)
            self.assertEqual(data["sampleSize"], 10)
            self.assertEqual(data["medianPriceUsd"], 8.5)
            # Top 10% favorers listing ($13.00) excluded for Stage 1 non-star median
            self.assertEqual(data["nonStarMedianPriceUsd"], 8.0)
            self.assertEqual(data["digitalListingSharePct"], 100.0)
            self.assertEqual(data["topObservedTags"][0]["tag"], "cvc words")

    def test_sync_shop_catalog_paginates_and_audits(self) -> None:
        def transport(req: Request, _timeout: float):
            url = req.full_url
            if "/shops?" in url:
                return _json_response(
                    {"count": 1, "results": [{"shop_id": 77, "shop_name": "PhonicsPlanet", "listing_active_count": 2}]}
                )
            if "/shops/77/sections" in url:
                return _json_response(
                    {"results": [{"shop_section_id": 10, "title": "CVC Kits", "rank": 1, "active_listing_count": 2}]}
                )
            if "/shops/77/listings/active" in url:
                return _json_response(
                    {
                        "count": 2,
                        "results": [
                            {
                                "listing_id": 1,
                                "title": "Short A CVC Cards Printable",
                                "state": "active",
                                "price": {"amount": 499, "divisor": 100, "currency_code": "USD"},
                                "quantity": 999,
                                "num_favorers": 12,
                                "views": 80,
                                "is_digital": True,
                                "shop_section_id": 10,
                                "taxonomy_id": 2078,
                                "tags": [f"cvc {i}" for i in range(13)],
                                "url": "https://www.etsy.com/listing/1",
                            },
                            {
                                "listing_id": 2,
                                "title": "Digraph UFLI Cards",
                                "state": "active",
                                "price": {"amount": 599, "divisor": 100, "currency_code": "USD"},
                                "quantity": 999,
                                "num_favorers": 5,
                                "views": 40,
                                "is_digital": True,
                                "shop_section_id": 10,
                                "taxonomy_id": 2078,
                                "tags": ["digraph cards"],
                                "url": "https://www.etsy.com/listing/2",
                            },
                        ],
                    }
                )
            return _json_response({"error": f"Unexpected URL: {url}"}, status=404)

        client = ReadOnlyEtsyClient(EtsyConfig(api_key="k:s"), transport=transport)
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "shop-snapshot.json"
            snap = sync_shop_catalog(client, shop_name="PhonicsPlanet", output_path=out_file)
            self.assertTrue(out_file.exists())
            self.assertEqual(snap["shop"]["shopId"], 77)
            self.assertEqual(snap["catalogSummary"]["totalSyncedActiveListings"], 2)
            self.assertEqual(snap["catalogSummary"]["criticalUfliViolations"], 1)
            self.assertEqual(snap["catalogSummary"]["listingsWithSeoOrPolicyFlags"], 1)
            self.assertEqual(snap["listings"][0]["shopSectionTitle"], "CVC Kits")


if __name__ == "__main__":
    unittest.main()
