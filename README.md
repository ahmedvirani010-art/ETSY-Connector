# ETSY-Connector — Strictly Read-Only Etsy Open API v3 Integration

Official read-only Etsy connector for **Phonics Planet** (`APR-2026-12-26-001`), supporting:
- **Area 01 (Strategizing):** Verified non-star competitor pricing corridors & marketplace supply counts.
- **Area 03 (Marketing):** Verified competitor tag extraction checked against Etsy's 20-character limit and Phonics Planet's zero-`"UFLI"` rule.
- **Area 04 (Monitoring):** Live read-only shop catalog sync and automated SEO / policy compliance flags.

## Phase 1 Safety Guardrails
1. **Strictly Read-Only (HTTP GET Only):** Any attempt to send `POST`, `PUT`, `PATCH`, or `DELETE` raises `ReadOnlyViolationError` before touching the network.
2. **Official Etsy Hosts Only:** Only `https://openapi.etsy.com` and `https://api.etsy.com` are permitted.
3. **Automatic Secret Redaction:** Your `ETSY_API_KEY` (`keystring:shared_secret`) is never logged or echoed in errors and is excluded from Git via `.gitignore`.
4. **Evidence Honesty:** `totalResultsEstimate` measures active competing supply and `avgFavoritesTop20` is an engagement proxy — search volume is never fabricated.

## Setup
Set your Etsy Open API v3 credentials in your environment (never commit `.env` files):

```bash
export ETSY_API_KEY="your_keystring:your_shared_secret"
export ETSY_SHOP_NAME="PhonicsPlanet"
```

## Commands

```bash
# 1. Verify API key connectivity
pnpm etsy:ping

# 2. Research active Etsy listings, non-star pricing, and competitor tags
pnpm etsy:research "short a cvc worksheets kindergarten"

# 3. Research and export a branded Phonics Planet PDF brief
PYTHONPATH=src python3 -m etsy_connector research "short a cvc worksheets" --pdf reports/cvc-research.pdf

# 4. Sync Phonics Planet's live Etsy shop catalog read-only
pnpm etsy:sync

# 5. Run unit tests (no live credentials required)
pnpm test
```

## Zero Dependencies Required for Core Client
The read-only API client and analytics engine use Python's standard library only (Python 3.10+). Optional PDF reporting uses `reportlab` (`pip install -e ".[reports]"`).
