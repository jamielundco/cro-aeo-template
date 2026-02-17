# CRO/AEO System — New Project Setup

## Quick Start

1. Edit `config/site-config.json` with your site details
2. Run `python scripts/setup/validate-config.py` to check config
3. Add GitHub Secrets (see below)
4. Run `python scripts/setup/init-data-dirs.py` to create data structure
5. Trigger weekly-cycle.yml manually to test data collection
6. Follow the gradual rollout plan in docs/08-GITHUB-ACTIONS.md

## Required Config Fields
- site_name, domain, platform
- ga4.property_id
- gsc.site_url
- Platform-specific block (shopify, wordpress, or custom)

## Required Secrets (All Platforms)
- `GA4_PROPERTY_ID` — GA4 property identifier
- `GA4_SERVICE_ACCOUNT_JSON` — Google service account with Viewer access to GA4
- `GSC_SERVICE_ACCOUNT_JSON` — Google service account with Full access in Search Console

## Platform-Specific Secrets

### Shopify
- `SHOPIFY_STORE_URL` — your-store.myshopify.com
- `SHOPIFY_ADMIN_API_TOKEN` — Admin API token with read/write pages, blogs, metafields, themes

### WordPress
- `WP_APPLICATION_PASSWORD` — Application password for REST API access

### Custom
- `CUSTOM_API_TOKEN` — Bearer token for your custom API

## Optional Secrets
- `BING_WMT_API_KEY` — Bing Webmaster Tools API key
- `CLOUDFLARE_ACCOUNT_ID` — Cloudflare account ID (if using Workers)
- `CLOUDFLARE_API_TOKEN` — Cloudflare API token with Workers and KV permissions
- `CLOUDFLARE_ZONE_ID` — Cloudflare zone ID for your domain
- `INDEXNOW_API_KEY` — IndexNow verification key

## Gradual Rollout Plan
- **Week 1:** Data collection only (comment out execution stages in weekly-cycle.yml)
- **Week 2:** Enable analysis — review decisions WITHOUT executing
- **Week 3:** Enable CRO execution (metafield changes only)
- **Week 4:** Enable content pipeline (1 new page max)
- **Week 5+:** Full system with normal weekly caps
