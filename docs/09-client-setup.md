# Phase 9: New Client Setup Guide

## Overview

This guide walks through setting up a new client on the CRO/AEO self-optimizing system, from forking the template to enabling the full weekly automation cycle.

## Step 1: Fork from Template

Create a new repository from the template for the client.

```bash
# Option A: GitHub CLI
gh repo create client-org/client-cro-aeo --template your-org/cro-aeo-template --private

# Option B: GitHub UI
# Navigate to the template repo → "Use this template" → "Create a new repository"
```

Clone the new repo locally for configuration:

```bash
git clone git@github.com:client-org/client-cro-aeo.git
cd client-cro-aeo
```

## Step 2: Edit site-config.json

Open `config/site-config.json` and fill in all required fields:

```json
{
  "site": {
    "domain": "clientsite.com",
    "name": "Client Site Name",
    "description": "Brief description for llms.txt",
    "platform": "shopify",
    "ga4_property_id": "properties/123456789",
    "gsc_site_url": "sc-domain:clientsite.com",
    "default_currency": "USD",
    "timezone": "America/New_York"
  },
  "platform_config": {
    "shopify": {
      "store_url": "clientsite.myshopify.com",
      "api_version": "2024-01"
    }
  },
  "capacity": {
    "new_pages": 3,
    "content_refreshes": 5,
    "meta_rewrites": 10,
    "schema_updates": 10,
    "cro_experiments": 15
  },
  "thresholds": {
    "catastrophic_traffic_drop_pct": 30,
    "catastrophic_conversion_drop_pct": 40,
    "measurement_window_days": 14,
    "statistical_confidence": 0.90,
    "min_impressions_for_gap": 50,
    "striking_distance_min": 5,
    "striking_distance_max": 20
  },
  "features": {
    "bing_wmt_enabled": false,
    "indexnow_enabled": true,
    "cloudflare_workers_enabled": true,
    "ab_testing_enabled": false,
    "llms_txt_enabled": true
  }
}
```

### Required Fields

| Field                | Description                          |
|---------------------|--------------------------------------|
| `site.domain`       | The client's primary domain          |
| `site.platform`     | One of: `shopify`, `wordpress`, `custom` |
| `site.ga4_property_id` | GA4 property in format `properties/XXXXXX` |
| `site.gsc_site_url` | GSC property in format `sc-domain:example.com` |

## Step 3: Set Up GitHub Secrets

Navigate to Settings > Secrets and variables > Actions in the client repo.

### Required Secrets

```
GA4_SERVICE_ACCOUNT_JSON    # Base64-encoded Google service account key
GA4_PROPERTY_ID             # GA4 property ID
GSC_SITE_URL                # Google Search Console site URL
```

### Platform-Specific Secrets

**Shopify:**
```
SHOPIFY_STORE_URL           # e.g., clientsite.myshopify.com
SHOPIFY_ACCESS_TOKEN        # Admin API access token
SHOPIFY_THEME_ID            # Active theme ID
```

**WordPress:**
```
WP_SITE_URL                 # e.g., https://clientsite.com
WP_APPLICATION_PASSWORD     # WordPress application password
WP_USERNAME                 # WordPress admin username
```

### Optional Secrets

```
CLOUDFLARE_ACCOUNT_ID       # For Workers deployment
CLOUDFLARE_API_TOKEN        # For Workers deployment
BING_WMT_API_KEY            # For Bing Webmaster Tools
INDEXNOW_API_KEY            # For IndexNow submission
SLACK_WEBHOOK_URL           # For alert notifications
```

## Step 4: Run validate-config.py

Validate the configuration before proceeding:

```bash
python scripts/setup/validate-config.py

# Expected output:
# ✓ site-config.json is valid JSON
# ✓ Required fields present
# ✓ Platform "shopify" adapter available
# ✓ GA4 property ID format valid
# ✓ GSC site URL format valid
# ✓ Capacity values within acceptable range
# ✓ Threshold values within acceptable range
# All checks passed.
```

Fix any errors before continuing. The validator checks for:

- Valid JSON syntax
- All required fields present and correctly formatted
- Platform adapter exists for the specified platform
- Capacity values are positive integers within reasonable bounds
- Threshold percentages are between 0 and 100

## Step 5: Run init-data-dirs.py

Initialize the data directory structure:

```bash
python scripts/setup/init-data-dirs.py

# Creates:
# data/snapshots/          (weekly data storage)
# data/experiments/        (experiment tracking)
# data/rollbacks/          (rollback history)
# data/.gitkeep files      (ensures dirs are tracked)
```

## Step 6: Enable GitHub Actions Workflows

By default, workflows are disabled in forked repos. Enable them:

1. Navigate to Actions tab in the GitHub repo
2. Click "I understand my workflows, go ahead and enable them"
3. Verify all 8 workflows are listed:
   - `01-collect.yml` (Monday)
   - `02-analyze.yml` (Tuesday)
   - `03-decide.yml` (Tuesday)
   - `04-cro-execute.yml` (Wednesday)
   - `05-content-aeo.yml` (Thursday)
   - `06-deploy-index.yml` (Friday)
   - `07-measure.yml` (Daily)
   - `08-rollback.yml` (On-demand + automatic)

## Step 7 (Optional): Cloudflare Workers Setup

If using Cloudflare Workers for edge functionality:

```bash
# Install wrangler
npm install -g wrangler

# Authenticate
wrangler login

# Create KV namespaces
wrangler kv:namespace create "router-config"
wrangler kv:namespace create "traffic-log"
wrangler kv:namespace create "experiments"

# Update wrangler.toml files with namespace IDs
# Deploy workers
bash scripts/deploy-workers.sh
```

## Step 8 (Optional): Bing WMT API

Enable Bing Webmaster Tools integration:

1. Verify site in Bing Webmaster Tools
2. Generate an API key from the Bing WMT dashboard
3. Add `BING_WMT_API_KEY` to GitHub Secrets
4. Set `features.bing_wmt_enabled: true` in site-config.json

## Step 9 (Optional): IndexNow

Enable IndexNow for faster re-indexing:

1. Generate an IndexNow API key
2. Host the key file at `https://clientsite.com/{key}.txt`
3. Add `INDEXNOW_API_KEY` to GitHub Secrets
4. Set `features.indexnow_enabled: true` in site-config.json

## Gradual Rollout Plan

Do not enable full capacity from day one. Follow this 5-week ramp-up:

### Week 1: Data Collection Only

- Enable only `01-collect.yml`
- Verify GA4 and GSC data is flowing correctly
- Review snapshot data manually

### Week 2: Analysis + Decisions

- Enable `02-analyze.yml` and `03-decide.yml`
- Review the weekly plan manually before proceeding
- Set all capacity caps to 0 (observation mode)

### Week 3: CRO at 25% Capacity

- Enable `04-cro-execute.yml`
- Set capacity: `meta_rewrites: 3`, `schema_updates: 3`
- Monitor results closely

### Week 4: Content at 25% Capacity

- Enable `05-content-aeo.yml` and `06-deploy-index.yml`
- Set capacity: `new_pages: 1`, `content_refreshes: 2`
- Enable measurement workflow

### Week 5: Full Capacity

- Increase all capacity caps to target levels
- Enable `08-rollback.yml` for automatic rollbacks
- System is now fully autonomous

## Monitoring and Alerting

### Slack Notifications

If `SLACK_WEBHOOK_URL` is configured, the system sends alerts for:

- Weekly summary reports (every Friday)
- Catastrophic rollback triggers (immediate)
- Day 14 evaluation results (per experiment)
- Workflow failures (immediate)

### Dashboard

Review the system's performance via:

```bash
# Generate a summary report
python scripts/report.py --week 2026-W08

# View experiment status
python scripts/experiments.py --status active

# Check rollback history
python scripts/experiments.py --status rolled_back --since 2026-01-01
```

### Key Metrics to Monitor

- Total experiments run per week
- Winner/loser/inconclusive ratio (target: 40%+ winners)
- Rollback frequency (target: <15% of experiments)
- Cumulative traffic and conversion impact
- AI referral traffic growth
