# Phase 2: Analysis (Tuesday)

## Overview

The Tuesday analysis phase processes the raw data collected on Monday to identify actionable opportunities. The output is a scored list of opportunities that feeds into the decision engine.

## GSC Gap Analysis

The core of the analysis is a three-segment classification of GSC keyword data.

### Segment 1: No Dedicated Page

Keywords receiving impressions but lacking a dedicated landing page.

```python
# Identification criteria
- Query has >= 50 impressions in trailing 28 days
- No page on the site targets this query as primary keyword
- Current ranking page (if any) targets a different primary keyword
```

These represent content creation opportunities. The system checks existing page titles, H1 tags, and URL slugs to determine if a dedicated page already exists.

### Segment 2: Striking Distance

Keywords ranking in positions 5-20 that could reach page 1 with optimization.

```python
# Identification criteria
- Average position between 5.0 and 20.0
- Minimum 100 impressions in trailing 28 days
- CTR below position-expected CTR curve
- Page exists but may need content refresh or CRO work
```

Position-expected CTR curve:

| Position | Expected CTR |
|----------|-------------|
| 1        | 28-32%      |
| 2        | 15-18%      |
| 3        | 10-12%      |
| 4-5      | 5-8%        |
| 6-10     | 2-4%        |
| 11-20    | 0.5-1.5%    |

### Segment 3: Low CTR

Pages ranking well but underperforming on CTR, indicating poor SERP presentation.

```python
# Identification criteria
- Average position <= 5.0
- Actual CTR < 60% of position-expected CTR
- Minimum 200 impressions in trailing 28 days
```

Low CTR pages are candidates for meta tag rewriting (titles and descriptions) and schema markup improvements.

## Bing AI Citation Gap Analysis

The system compares Bing AI grounding queries against existing site content:

```python
def analyze_citation_gaps(grounding_data, site_pages):
    gaps = []
    for query in grounding_data:
        if query.citation_url not in site_pages:
            # Competitor is being cited, not us
            gaps.append({
                "query": query.query,
                "competitor_url": query.citation_url,
                "impressions": query.impressions,
                "gap_type": "missing_citation"
            })
        elif query.clicks == 0 and query.impressions > 10:
            # We are cited but getting no clicks
            gaps.append({
                "query": query.query,
                "our_url": query.citation_url,
                "impressions": query.impressions,
                "gap_type": "zero_click_citation"
            })
    return gaps
```

## Opportunity Scoring Formula

Each identified opportunity receives a composite score:

```
score = traffic_potential * conversion_likelihood * gap_severity
```

### Traffic Potential (0-100)

```python
traffic_potential = min(100, (
    impressions_28d * 0.4 +
    estimated_monthly_search_volume * 0.3 +
    trend_momentum * 0.3
))
```

### Conversion Likelihood (0-1.0)

```python
conversion_likelihood = (
    page_conversion_rate * 0.5 +        # Historical conversion rate for the page
    keyword_commercial_intent * 0.3 +    # Inferred from query modifiers
    funnel_position_score * 0.2          # Based on page type/template
)
```

Commercial intent signals: "buy", "price", "best", "review", "vs", "compare", "deal", "discount"

### Gap Severity (1-5)

| Score | Meaning                              |
|-------|--------------------------------------|
| 5     | No page exists, high-volume keyword  |
| 4     | Page exists but severe underperformance |
| 3     | Striking distance, moderate volume   |
| 2     | Low CTR with decent position         |
| 1     | Minor optimization opportunity       |

## Cannibalization Detection

Multiple pages competing for the same keyword dilute ranking signals.

```python
def detect_cannibalization(gsc_data):
    query_page_map = defaultdict(list)
    for row in gsc_data:
        query_page_map[row.query].append({
            "page": row.page,
            "clicks": row.clicks,
            "position": row.position
        })

    cannibalized = []
    for query, pages in query_page_map.items():
        if len(pages) >= 2:
            positions = [p["position"] for p in pages]
            if max(positions) - min(positions) < 10:
                cannibalized.append({
                    "query": query,
                    "pages": pages,
                    "severity": len(pages)  # More pages = worse
                })
    return cannibalized
```

## Cross-Referencing GA4 and GSC Data

The analysis joins GA4 page-level conversion data with GSC keyword-level data:

```python
def cross_reference(ga4_pages, gsc_pages):
    enriched = []
    for page in gsc_pages:
        ga4_match = ga4_pages.get(page.url)
        if ga4_match:
            page.conversion_rate = ga4_match.conversions_28d / max(ga4_match.sessions_28d, 1)
            page.engagement_rate = ga4_match.engagement_rate_7d
            page.ai_referral_pct = ga4_match.ai_referral_sessions_7d / max(ga4_match.sessions_7d, 1)
        enriched.append(page)
    return enriched
```

## Output

The analysis phase produces:

```
data/snapshots/YYYY-WXX/
├── analysis-gaps.json          # All identified gaps with scores
├── analysis-cannibalization.json  # Cannibalization instances
├── analysis-citations.json     # AI citation gaps
└── analysis-summary.json       # Aggregate stats and top opportunities
```
