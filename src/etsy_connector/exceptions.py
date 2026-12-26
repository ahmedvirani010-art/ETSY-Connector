"""Typed exceptions for ETSY-Connector with automatic credential redaction."""

from __future__ import annotations


def redact_secret(text: str, *secrets: str | None) -> str:
    """Replace any non-empty secret substrings in *text* with `[REDACTED]`."""
    cleaned = text
    for secret in secrets:
        if secret and secret.strip():
            cleaned = cleaned.replace(secret, "[REDACTED]")
            cleaned = cleaned.replace(secret.strip(), "[REDACTED]")
    return cleaned


class EtsyConnectorError(Exception):
    """Base error for all ETSY-Connector exceptions."""


class ReadOnlyViolationError(EtsyConnectorError):
    """Raised whenever a non-GET HTTP method is attempted."""


class UntrustedHostError(EtsyConnectorError):
    """Raised when a target URL does not use HTTPS or an official Etsy API host."""


class MissingCredentialsError(EtsyConnectorError):
    """Raised when ETSY_API_KEY is missing or empty."""


class EtsyApiError(EtsyConnectorError):
    """Raised when Etsy Open API v3 returns a non-2xx HTTP status."""

    def __init__(self, status_code: int, message: str, endpoint: str = "") -> None:
        self.status_code = status_code
        self.endpoint = endpoint
        super().__init__(f"Etsy API HTTP {status_code} ({endpoint}): {message}")


class EtsyAuthError(EtsyApiError):
    """Raised on HTTP 401/403 authentication or x-api-key format errors."""


class EtsyRateLimitError(EtsyApiError):
    """Raised on HTTP 429 rate-limit responses after retries are exhausted."""
