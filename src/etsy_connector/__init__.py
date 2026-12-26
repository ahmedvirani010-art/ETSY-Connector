"""Phonics Planet strictly read-only Etsy Open API v3 connector."""

from .analytics import (
    audit_listing_compliance,
    parse_etsy_money,
    research_keywords,
    resolve_shop_id,
    sync_shop_catalog,
)
from .client import EtsyConfig, ReadOnlyEtsyClient
from .exceptions import (
    EtsyApiError,
    EtsyAuthError,
    EtsyConnectorError,
    EtsyRateLimitError,
    MissingCredentialsError,
    ReadOnlyViolationError,
    UntrustedHostError,
)
from .reports import export_research_pdf

__all__ = [
    "EtsyApiError",
    "EtsyAuthError",
    "EtsyConfig",
    "EtsyConnectorError",
    "EtsyRateLimitError",
    "MissingCredentialsError",
    "ReadOnlyEtsyClient",
    "ReadOnlyViolationError",
    "UntrustedHostError",
    "audit_listing_compliance",
    "export_research_pdf",
    "parse_etsy_money",
    "research_keywords",
    "resolve_shop_id",
    "sync_shop_catalog",
]

__version__ = "1.0.0"
