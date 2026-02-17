# CRO/AEO Self-Optimizing System

A fully automated, closed-loop system that uses conversion data (GA4), search performance data (GSC + Bing Webmaster Tools), and AI citation data (Bing AI Performance) to continuously optimize a website for both conversion rate and search/AI visibility.

## How It Works

```
MONDAY:    Data Collection  → GA4, GSC, Bing WMT, Bing AI Performance
TUESDAY:   Analysis         → Long-tail gaps, AI citation gaps, conversion scoring
WEDNESDAY: CRO Execution    → Metafield updates, collection reordering, CTA optimization
THURSDAY:  Content + AEO    → New pages, schema, internal links, llms.txt
FRIDAY:    Deploy + Index   → Shopify deploy, IndexNow, sitemap ping
DAY 1-14:  Measurement      → Traffic logging, conversion tracking, position monitoring
DAY 15:    Evaluation       → Compare performance, detect cannibalization
DAY 16:    Action           → Keep, redirect, consolidate, or revert
DAY 30:    Validation       → Confirm decision was correct
```

## Quick Start

1. Create a new repo from this template ("Use this template" on GitHub)
2. Edit `config/site-config.json` with your site details
3. Run `python scripts/setup/validate-config.py` to check config
4. Add GitHub Secrets (see [Setup Guide](.github/TEMPLATE_SETUP.md))
5. Run `python scripts/setup/init-data-dirs.py` to initialize data structure
6. Trigger `weekly-cycle.yml` manually to test
7. Follow the gradual rollout plan in `docs/08-GITHUB-ACTIONS.md`

## Supported Platforms

- **Shopify** (Liquid themes, Admin API, metafields)
- **WordPress** (REST API, Yoast SEO integration)
- **Custom** (webhook-based, any platform with a REST API)

## System Components

| Layer | Components |
|-------|-----------|
| **Data** | GA4 Data API, GSC API, Bing WMT API, Bing AI Performance, Cloudflare edge logs |
| **Intelligence** | Long-tail gap finder, AI grounding gap finder, conversion scorer, cannibalization detector |
| **Execution** | CRO engine, content pipeline, schema engine, internal linking, llms.txt updater |
| **Infrastructure** | GitHub Actions, Cloudflare Workers (Edge Router, Traffic Logger, Variant Server, IndexNow) |
| **Safety** | 14-day measurement windows, auto-rollback, emergency rollback, manual review queue |

## Documentation

- [00 - System Overview](docs/00-SYSTEM-OVERVIEW.md)
- [01 - GA4 Data Pipeline](docs/01-GA4-DATA-PIPELINE.md)
- [02 - GSC Long-Tail Engine](docs/02-GSC-LONGTAIL-ENGINE.md)
- [03 - Bing AI Performance](docs/03-BING-AI-PERFORMANCE.md)
- [04 - Decision Engine](docs/04-DECISION-ENGINE.md)
- [05 - Cloudflare Workers](docs/05-CLOUDFLARE-WORKERS.md)
- [06 - Content Pipeline](docs/06-CONTENT-PIPELINE.md)
- [07 - Rollback System](docs/07-ROLLBACK-SYSTEM.md)
- [08 - GitHub Actions](docs/08-GITHUB-ACTIONS.md)
- [09 - Portability](docs/09-PORTABILITY.md)

## Directory Structure

```
├── .github/workflows/        # 5 automated workflows
├── config/                   # Site config, thresholds, redirect rules
├── data/                     # Snapshots, analysis, tracking, reports
├── docs/                     # Implementation phase briefs (00-09)
├── scripts/                  # All Python scripts
│   ├── lib/                  # Shared config loader
│   ├── platforms/            # Platform adapters (Shopify/WP/Custom)
│   └── setup/                # Validation and initialization
├── workers/                  # Cloudflare Worker code
└── llms.txt                  # AI-readable site map
```
