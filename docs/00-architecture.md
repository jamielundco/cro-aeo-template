# System Architecture Overview

## Template Repo Pattern

This repository is designed as a **fork-per-client template**. Each client gets their own copy of the repo, configured via a single `site-config.json` file. The template contains all automation workflows, scripts, and worker code needed to run the weekly optimization cycle.

```
Template Repo (cro-aeo-template)
    ├── Fork → Client A repo
    ├── Fork → Client B repo
    └── Fork → Client C repo
```

Updates to the template can be pulled downstream into client forks as needed.

## Config-Driven Design

All client-specific behavior is controlled by `config/site-config.json`. No script modifications are required per client.

```json
{
  "site": {
    "domain": "example.com",
    "platform": "shopify",
    "ga4_property_id": "properties/123456",
    "gsc_site_url": "sc-domain:example.com"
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
    "measurement_window_days": 14,
    "statistical_confidence": 0.90
  }
}
```

## Platform Adapter Pattern

The system supports multiple platforms through a unified adapter interface. Each adapter implements the same methods for reading and writing site content.

| Adapter    | Content Access           | Deployment Method         |
|------------|--------------------------|---------------------------|
| Shopify    | Admin API / Metafields   | Theme asset + metafield writes |
| WordPress  | REST API / Post Meta     | WP REST endpoints         |
| Custom     | File-based / API         | Git push or API calls     |

Adapters live in `scripts/platforms/` and are selected automatically based on `site.platform` in the config.

## Weekly Automation Cycle

```
Monday       Tuesday       Wednesday     Thursday      Friday
  │             │              │             │            │
  ▼             ▼              ▼             ▼            ▼
┌──────┐   ┌──────────┐   ┌─────────┐   ┌─────────┐  ┌──────────┐
│Collect│──▶│ Analyze  │──▶│CRO Exec │──▶│Content/ │─▶│Deploy &  │
│ Data  │   │ & Score  │   │         │   │  AEO    │  │  Index   │
└──────┘   └──────────┘   └─────────┘   └─────────┘  └──────────┘
                                                           │
                              ┌─────────────────────────────┘
                              ▼
                    ┌───────────────────┐
                    │  Measurement &    │
                    │  Evaluation       │──▶ Rollback if needed
                    │  (Day 7/14/30)    │
                    └───────────────────┘
```

## Data Flow

The system follows a six-stage pipeline each week:

1. **Collection** - Pull metrics from GA4, GSC, and Bing WMT APIs
2. **Analysis** - Identify gaps, opportunities, and cannibalization
3. **Decision** - Score and prioritize actions within capacity caps
4. **Execution** - Apply CRO changes and generate/publish content
5. **Measurement** - Track performance over 14-day windows
6. **Evaluation** - Classify results, trigger rollbacks for losers

## Directory Structure

```
cro-aeo-template/
├── .github/workflows/       # GitHub Actions for each phase
│   ├── 01-collect.yml
│   ├── 02-analyze.yml
│   ├── 03-decide.yml
│   ├── 04-cro-execute.yml
│   ├── 05-content-aeo.yml
│   ├── 06-deploy-index.yml
│   ├── 07-measure.yml
│   └── 08-rollback.yml
├── config/
│   └── site-config.json     # All client-specific configuration
├── scripts/
│   ├── lib/                 # Shared utilities and scoring logic
│   ├── platforms/           # Platform adapters (Shopify, WP, Custom)
│   └── setup/               # Init and validation scripts
├── workers/
│   ├── edge-router/         # Cloudflare Worker: routing + redirects
│   ├── traffic-logger/      # Cloudflare Worker: AI referral logging
│   └── variant-server/      # Cloudflare Worker: A/B test serving
├── data/
│   └── snapshots/           # Weekly data snapshots (JSON)
└── docs/                    # This documentation
```

## GitHub Actions Orchestration

Each phase runs as a scheduled GitHub Actions workflow. Workflows are triggered on a cron schedule aligned to the weekly cycle and can also be triggered manually via `workflow_dispatch`.

```yaml
# Example: Monday data collection
on:
  schedule:
    - cron: '0 6 * * 1'  # 6 AM UTC every Monday
  workflow_dispatch: {}
```

Workflows pass artifacts between phases using the `data/snapshots/` directory, committed back to the repo after each phase.

## Cloudflare Workers Edge Layer

Three Cloudflare Workers handle edge-level concerns:

- **edge-router** - Serves redirects, canonical enforcement, and routing rules pushed from CRO execution
- **traffic-logger** - Detects and logs AI referral traffic (ChatGPT, Perplexity, Copilot, Gemini) to a KV store for later collection
- **variant-server** - Serves A/B test variants at the edge, splitting traffic based on experiment configuration stored in KV

Workers are deployed via `wrangler` during the Friday deploy phase and read their configuration from Cloudflare KV namespaces.
