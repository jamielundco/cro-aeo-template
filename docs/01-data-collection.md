# Phase 1: Data Collection (Monday)

## Overview

Every Monday at 6 AM UTC, the `01-collect.yml` workflow pulls performance data from all configured sources. This data forms the foundation for all subsequent analysis and decision-making.

## GA4 Data API Setup

### Service Account Configuration

Create a Google Cloud service account with the **Viewer** role on your GA4 property.

```bash
# Required GitHub Secrets
GA4_PROPERTY_ID=properties/123456789
GA4_SERVICE_ACCOUNT_JSON=<base64-encoded service account key>
```

### Metrics Pulled

The collection script requests the following metrics for the trailing 7-day and 28-day windows:

| Metric                    | API Name                          | Window  |
|---------------------------|-----------------------------------|---------|
| Sessions                  | `sessions`                        | 7d, 28d |
| Conversions               | `conversions`                     | 7d, 28d |
| Engagement rate            | `engagementRate`                  | 7d, 28d |
| Average engagement time   | `averageSessionDuration`          | 7d, 28d |
| Bounce rate               | `bounceRate`                      | 7d, 28d |
| AI referral sessions      | `sessions` (filtered by source)   | 7d, 28d |

Data is broken down by `pagePath` and `sessionSource` dimensions to enable page-level and source-level analysis.

## GSC API Setup

### Authentication

Google Search Console uses the same service account as GA4. Ensure the account has been added as a user in GSC with **Full** permission.

```bash
# Required GitHub Secrets
GSC_SITE_URL=sc-domain:example.com
```

### Search Analytics Query

```python
# scripts/lib/gsc_client.py
request_body = {
    "startDate": start_date,    # 16 months ago
    "endDate": end_date,        # yesterday
    "dimensions": ["query", "page"],
    "rowLimit": 50000,
    "dataState": "final"
}
```

- **Lookback window**: 16 months (maximum available)
- **Row limit**: 50,000 rows per request (paginated if needed)
- **Dimensions**: query + page for full keyword-to-URL mapping
- **Metrics returned**: clicks, impressions, CTR, position

### GSC Data Uses

- Keyword gap analysis (queries with impressions but no dedicated page)
- Striking distance identification (positions 5-20)
- CTR anomaly detection (low CTR vs. position-expected CTR)
- Cannibalization detection (multiple pages ranking for same query)

## Bing Webmaster Tools API (Optional)

If configured, the system also pulls search data from Bing WMT.

```bash
# Optional GitHub Secrets
BING_WMT_API_KEY=<api-key>
BING_SITE_URL=https://example.com
```

The Bing API provides similar query/page performance data for Bing search results, useful for diversifying traffic analysis beyond Google.

## Bing AI Grounding Queries

Bing provides a CSV export of queries where your content was used to ground AI responses (Copilot, Bing Chat). This file can be manually uploaded or fetched via API.

```
data/snapshots/YYYY-WXX/bing-ai-grounding.csv
```

Fields: `query`, `impressions`, `clicks`, `citation_url`, `date`

## AI Referral Detection Patterns

The traffic-logger Cloudflare Worker identifies AI referral traffic using these source patterns:

```python
AI_REFERRAL_PATTERNS = [
    r"chatgpt\.com",
    r"chat\.openai\.com",
    r"perplexity\.ai",
    r"copilot\.microsoft\.com",
    r"gemini\.google\.com",
    r"claude\.ai",
    r"you\.com",
    r"phind\.com"
]
```

AI referral sessions logged in KV are pulled during collection and merged with GA4 data for a complete picture.

## Data Storage Format

All collected data is stored as JSON snapshots organized by ISO week:

```
data/snapshots/
├── 2026-W07/
│   ├── ga4-pages.json
│   ├── ga4-sources.json
│   ├── gsc-queries.json
│   ├── gsc-pages.json
│   ├── bing-wmt.json
│   ├── bing-ai-grounding.csv
│   └── ai-referrals.json
└── 2026-W08/
    └── ...
```

Each snapshot is committed to the repo after collection, providing a full historical record and enabling week-over-week comparisons.

```json
// Example: ga4-pages.json entry
{
  "page_path": "/products/widget-pro",
  "sessions_7d": 342,
  "sessions_28d": 1580,
  "conversions_7d": 18,
  "conversions_28d": 72,
  "engagement_rate_7d": 0.64,
  "ai_referral_sessions_7d": 23
}
```

## Workflow Configuration

```yaml
# .github/workflows/01-collect.yml
name: "Phase 1: Data Collection"
on:
  schedule:
    - cron: '0 6 * * 1'
  workflow_dispatch: {}

jobs:
  collect:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - run: pip install -r requirements.txt
      - run: python scripts/collect_ga4.py
      - run: python scripts/collect_gsc.py
      - run: python scripts/collect_bing.py || true
      - run: python scripts/collect_ai_referrals.py
      - run: |
          git add data/snapshots/
          git commit -m "data: collect week $(date +%G-W%V)"
          git push
```
