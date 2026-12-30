"""Strictly read-only (HTTP GET-only) Etsy Open API v3 client."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import time
from typing import Any, Callable, Iterator, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from .exceptions import (
    EtsyApiError,
    EtsyAuthError,
    EtsyConnectorError,
    EtsyRateLimitError,
    MissingCredentialsError,
    ReadOnlyViolationError,
    UntrustedHostError,
    redact_secret,
)

ALLOWED_ETSY_HOSTS = frozenset({"openapi.etsy.com", "api.etsy.com"})
DEFAULT_BASE_URL = "https://openapi.etsy.com/v3/application"
TransportFn = Callable[[Request, float], tuple[int, Mapping[str, str], bytes]]


@dataclass(frozen=True)
class EtsyConfig:
    """Configuration for ReadOnlyEtsyClient."""

    api_key: str
    base_url: str = DEFAULT_BASE_URL
    timeout_seconds: float = 20.0
    max_retries: int = 2
    default_shop_name: str | None = "PhonicsPlanet"
    default_shop_id: int | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "EtsyConfig":
        env = environ if environ is not None else os.environ
        raw_key = (
            env.get("ETSY_RAW_API_KEY")
            or env.get("ETSY_API_KEY")
            or env.get("ETSY_OPENAPI_KEY")
            or ""
        ).strip()
        raw_secret = (env.get("ETSY_SHARED_SECRET") or "").strip()

        if not raw_key:
            raise MissingCredentialsError(
                "ETSY_API_KEY is not set. Provide your Etsy keystring:shared_secret "
                "via ETSY_RAW_API_KEY or ETSY_API_KEY."
            )

        # Preserve opaque proxy-swapped tokens untouched when ETSY_SHARED_SECRET is unset.
        if raw_secret and ":" not in raw_key:
            combined_key = f"{raw_key}:{raw_secret}"
        else:
            combined_key = raw_key

        base_url = (env.get("ETSY_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
        timeout_raw = (env.get("ETSY_TIMEOUT_SECONDS") or "20").strip()
        shop_name = (env.get("ETSY_SHOP_NAME") or "PhonicsPlanet").strip() or None
        shop_id_raw = (env.get("ETSY_SHOP_ID") or "").strip()
        shop_id = int(shop_id_raw) if shop_id_raw.isdigit() else None

        return cls(
            api_key=combined_key,
            base_url=base_url,
            timeout_seconds=float(timeout_raw),
            default_shop_name=shop_name,
            default_shop_id=shop_id,
        )


def _default_transport(req: Request, timeout: float) -> tuple[int, Mapping[str, str], bytes]:
    with urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        headers = {k.lower(): v for k, v in resp.headers.items()}
        body = resp.read()
        return status, headers, body


class ReadOnlyEtsyClient:
    """HTTP GET-only client for Etsy Open API v3.

    Enforces two non-bypassable Phase 1 guardrails:
    1. Only HTTP GET requests are allowed (`POST`, `PUT`, `PATCH`, `DELETE` raise `ReadOnlyViolationError`).
    2. Only `https://` URLs targeting `openapi.etsy.com` or `api.etsy.com` are permitted.
    """

    def __init__(
        self,
        config: EtsyConfig | None = None,
        *,
        transport: TransportFn | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config or EtsyConfig.from_env()
        if not self.config.api_key or not self.config.api_key.strip():
            raise MissingCredentialsError("ETSY_API_KEY cannot be empty.")
        self._validate_base_url(self.config.base_url)
        self._transport = transport or _default_transport
        self._sleep = sleep_fn

    @staticmethod
    def _validate_base_url(url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme.lower() != "https":
            raise UntrustedHostError(f"Etsy API requests must use HTTPS (got scheme '{parsed.scheme}').")
        host = (parsed.hostname or "").lower()
        if host not in ALLOWED_ETSY_HOSTS:
            raise UntrustedHostError(
                f"Host '{host}' is not an allowed official Etsy API host ({sorted(ALLOWED_ETSY_HOSTS)})."
            )

    def request(
        self,
        method: str,
        path: str,
        params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a validated read-only GET request against Etsy Open API v3."""
        normalized_method = (method or "").strip().upper()
        if normalized_method != "GET":
            raise ReadOnlyViolationError(
                f"Blocked HTTP {normalized_method} to '{path}': ETSY-Connector enforces "
                "a strict read-only (GET-only) policy. Live or draft store mutations are prohibited."
            )

        clean_path = "/" + path.lstrip("/")
        url = f"{self.config.base_url.rstrip('/')}{clean_path}"
        if params:
            filtered = {
                k: (str(v).lower() if isinstance(v, bool) else v)
                for k, v in params.items()
                if v is not None and v != ""
            }
            if filtered:
                url = f"{url}?{urlencode(filtered, doseq=True)}"

        self._validate_base_url(url)

        req = Request(
            url=url,
            method="GET",
            headers={
                "x-api-key": self.config.api_key,
                "Accept": "application/json",
                "User-Agent": "PhonicsPlanet-ETSY-Connector/1.0 (ReadOnly)",
            },
        )

        attempts = 0
        while True:
            attempts += 1
            try:
                status, headers, raw_body = self._transport(req, self.config.timeout_seconds)
                if 200 <= status < 300:
                    if not raw_body:
                        return {}
                    decoded = json.loads(raw_body.decode("utf-8"))
                    return decoded if isinstance(decoded, dict) else {"results": decoded}
                self._raise_for_status(status, headers, raw_body, clean_path, attempts)
            except HTTPError as exc:
                err_body = exc.read() if hasattr(exc, "read") else b""
                err_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
                self._raise_for_status(exc.code, err_headers, err_body, clean_path, attempts)
            except URLError as exc:
                safe_reason = redact_secret(str(exc.reason), self.config.api_key)
                if attempts <= self.config.max_retries:
                    self._sleep(0.5 * attempts)
                    continue
                raise EtsyConnectorError(f"Network error calling Etsy '{clean_path}': {safe_reason}") from None

    def _raise_for_status(
        self,
        status: int,
        headers: Mapping[str, str],
        raw_body: bytes,
        endpoint: str,
        attempts: int,
    ) -> None:
        text = raw_body.decode("utf-8", errors="replace").strip()
        try:
            payload = json.loads(text) if text else {}
            detail = payload.get("error") or payload.get("message") or text
        except json.JSONDecodeError:
            detail = text or f"HTTP {status}"
        safe_detail = redact_secret(str(detail), self.config.api_key)

        if status in (401, 403):
            hint = (
                " Verify that ETSY_API_KEY uses Etsy's required 'keystring:shared_secret' format "
                "and that your Etsy app is active."
            )
            raise EtsyAuthError(status, safe_detail + hint, endpoint=endpoint)

        if status == 429:
            retry_after_raw = headers.get("retry-after", "1")
            try:
                wait_seconds = min(max(float(retry_after_raw), 0.5), 10.0)
            except ValueError:
                wait_seconds = 1.0
            if attempts <= self.config.max_retries:
                self._sleep(wait_seconds)
                return
            raise EtsyRateLimitError(status, safe_detail, endpoint=endpoint)

        if status in (502, 503, 504) and attempts <= self.config.max_retries:
            self._sleep(0.5 * attempts)
            return

        raise EtsyApiError(status, safe_detail, endpoint=endpoint)

    # ------------------------------------------------------------------
    # Public Read-Only Etsy Open API v3 Endpoints
    # ------------------------------------------------------------------

    def ping(self) -> dict[str, Any]:
        """Verify x-api-key connectivity (`GET /openapi-ping`)."""
        return self.request("GET", "/openapi-ping")

    def find_shops(self, shop_name: str, *, limit: int = 25, offset: int = 0) -> dict[str, Any]:
        """Search public Etsy shops by name (`GET /shops`)."""
        return self.request(
            "GET",
            "/shops",
            params={"shop_name": shop_name, "limit": min(max(limit, 1), 100), "offset": max(offset, 0)},
        )

    def get_shop(self, shop_id: int) -> dict[str, Any]:
        """Fetch public metadata for a specific Etsy shop (`GET /shops/{shop_id}`)."""
        return self.request("GET", f"/shops/{int(shop_id)}")

    def get_shop_sections(self, shop_id: int) -> dict[str, Any]:
        """Fetch public sections for an Etsy shop (`GET /shops/{shop_id}/sections`)."""
        return self.request("GET", f"/shops/{int(shop_id)}/sections")

    def get_active_listings_by_shop(
        self,
        shop_id: int,
        *,
        limit: int = 100,
        offset: int = 0,
        sort_on: str = "created",
        sort_order: str = "desc",
        keywords: str | None = None,
    ) -> dict[str, Any]:
        """Fetch active listings for a shop (`GET /shops/{shop_id}/listings/active`)."""
        return self.request(
            "GET",
            f"/shops/{int(shop_id)}/listings/active",
            params={
                "limit": min(max(limit, 1), 100),
                "offset": max(offset, 0),
                "sort_on": sort_on,
                "sort_order": sort_order,
                "keywords": keywords,
            },
        )

    def iter_all_active_shop_listings(
        self,
        shop_id: int,
        *,
        page_size: int = 100,
        max_listings: int = 2000,
    ) -> Iterator[dict[str, Any]]:
        """Iterate across all active listings in an Etsy shop using safe pagination."""
        step = min(max(page_size, 1), 100)
        offset = 0
        yielded = 0
        while offset <= 12000 and yielded < max_listings:
            page = self.get_active_listings_by_shop(shop_id, limit=step, offset=offset)
            results = page.get("results") or []
            if not results:
                break
            for item in results:
                yield item
                yielded += 1
                if yielded >= max_listings:
                    return
            total_count = int(page.get("count") or 0)
            offset += len(results)
            if len(results) < step or (total_count and offset >= total_count):
                break

    def get_listing(self, listing_id: int, *, includes: list[str] | None = None) -> dict[str, Any]:
        """Fetch a single public listing (`GET /listings/{listing_id}`)."""
        params: dict[str, Any] = {}
        if includes:
            params["includes"] = ",".join(includes)
        return self.request("GET", f"/listings/{int(listing_id)}", params=params)

    def get_listing_images(self, listing_id: int) -> dict[str, Any]:
        """Fetch public images for a listing (`GET /listings/{listing_id}/images`)."""
        return self.request("GET", f"/listings/{int(listing_id)}/images")

    def get_reviews_by_shop(
        self,
        shop_id: int,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Fetch public reviews for a shop (`GET /shops/{shop_id}/reviews`)."""
        return self.request(
            "GET",
            f"/shops/{int(shop_id)}/reviews",
            params={"limit": min(max(limit, 1), 100), "offset": max(offset, 0)},
        )

    def get_reviews_by_listing(
        self,
        listing_id: int,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Fetch public reviews for a listing (`GET /listings/{listing_id}/reviews`)."""
        return self.request(
            "GET",
            f"/listings/{int(listing_id)}/reviews",
            params={"limit": min(max(limit, 1), 100), "offset": max(offset, 0)},
        )

    def search_active_listings(
        self,
        keywords: str,
        *,
        limit: int = 100,
        offset: int = 0,
        min_price: float | None = None,
        max_price: float | None = None,
        sort_on: str = "score",
        sort_order: str = "desc",
        taxonomy_id: int | None = None,
    ) -> dict[str, Any]:
        """Search marketplace active listings (`GET /listings/active`)."""
        return self.request(
            "GET",
            "/listings/active",
            params={
                "keywords": keywords,
                "limit": min(max(limit, 1), 100),
                "offset": max(offset, 0),
                "min_price": min_price,
                "max_price": max_price,
                "sort_on": sort_on,
                "sort_order": sort_order,
                "taxonomy_id": taxonomy_id,
            },
        )

    def get_buyer_taxonomy_nodes(self) -> dict[str, Any]:
        """Fetch Etsy buyer category taxonomy nodes (`GET /buyer-taxonomy/nodes`)."""
        return self.request("GET", "/buyer-taxonomy/nodes")
