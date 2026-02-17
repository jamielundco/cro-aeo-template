# Phase 3: Decision Engine

## Overview

The decision engine takes scored opportunities from the analysis phase and produces a concrete weekly action plan. It applies capacity constraints, resolves conflicts, and generates detailed briefs for each action.

## Unified Scoring

All opportunities are ranked using a single composite score:

```python
final_score = traffic_potential * conversion_likelihood * gap_severity
```

- **traffic_potential** (0-100): Based on impressions, search volume, and trend momentum
- **conversion_likelihood** (0-1.0): Based on historical conversion rate, commercial intent, and funnel position
- **gap_severity** (1-5): How large the gap is between current and potential performance

Scores are normalized to a 0-500 scale. Actions are sorted descending by score, then allocated within capacity caps.

## Weekly Capacity Caps

Each week has hard limits on the number of actions per type, configured in `site-config.json`:

```json
{
  "capacity": {
    "new_pages": 3,
    "content_refreshes": 5,
    "meta_rewrites": 10,
    "schema_updates": 10,
    "cro_experiments": 15
  }
}
```

The decision engine fills each bucket in priority order:

```python
def allocate_actions(scored_opportunities, capacity):
    plan = {action_type: [] for action_type in capacity}

    for opp in sorted(scored_opportunities, key=lambda x: x.score, reverse=True):
        action_type = opp.recommended_action_type
        if len(plan[action_type]) < capacity[action_type]:
            plan[action_type].append(opp)

    return plan
```

## Action Types and Prioritization

### Action Type Hierarchy

| Priority | Action Type        | Risk Level | Expected Impact |
|----------|--------------------|------------|-----------------|
| 1        | Meta rewrites      | Low        | Quick CTR wins  |
| 2        | Schema updates     | Low        | Rich result eligibility |
| 3        | CRO experiments    | Medium     | Conversion improvement |
| 4        | Content refreshes  | Medium     | Ranking recovery/growth |
| 5        | New pages          | High       | New keyword coverage |

Lower-risk actions are preferred when scores are close. A meta rewrite with score 200 will be prioritized over a new page with score 210.

### Action Type Mapping

```python
ACTION_TYPE_MAP = {
    "low_ctr":            "meta_rewrites",
    "missing_schema":     "schema_updates",
    "striking_distance":  "content_refreshes",
    "no_dedicated_page":  "new_pages",
    "cannibalization":    "content_refreshes",  # Consolidate content
    "citation_gap":       "content_refreshes",  # Optimize for AI
    "conversion_drop":    "cro_experiments"
}
```

## Content Brief Generation

For new pages and content refreshes, the engine generates detailed briefs:

```json
{
  "action_id": "2026-W08-NP-001",
  "action_type": "new_page",
  "target_keyword": "best widget for small business",
  "secondary_keywords": ["widget comparison", "affordable widgets"],
  "recommended_template": "comparison",
  "target_url": "/best-widget-for-small-business",
  "competing_pages": [
    "https://competitor.com/best-widgets"
  ],
  "content_requirements": {
    "min_word_count": 1500,
    "required_sections": ["intro", "comparison_table", "pros_cons", "verdict"],
    "schema_type": "FAQPage",
    "internal_links": ["/products/widget-pro", "/products/widget-lite"]
  },
  "score": 385,
  "expected_monthly_traffic": 450
}
```

## Cannibalization Resolution Strategies

When cannibalization is detected, the engine selects one of three strategies:

### 1. Consolidate

Merge two or more weak pages into a single strong page. Used when no single page has clear authority.

```python
if all(page.position > 10 for page in cannibalized_pages):
    strategy = "consolidate"
    target = select_best_url(cannibalized_pages)
    # Redirect others to target, merge content
```

### 2. Differentiate

Adjust content on secondary pages to target different keyword intents. Used when pages serve legitimately different purposes.

```python
if pages_serve_different_intents(cannibalized_pages):
    strategy = "differentiate"
    # Rewrite titles/content to disambiguate intent
```

### 3. Canonical + Redirect

Set a canonical on the weaker page pointing to the stronger one, or implement a 301 redirect.

```python
if one_page_clearly_stronger(cannibalized_pages):
    strategy = "redirect"
    source = weakest_page(cannibalized_pages)
    target = strongest_page(cannibalized_pages)
```

## Output Format: Weekly Plan JSON

The final output is a structured JSON plan:

```json
{
  "week": "2026-W08",
  "generated_at": "2026-02-17T12:00:00Z",
  "summary": {
    "total_actions": 28,
    "estimated_traffic_impact": 2400,
    "risk_profile": "moderate"
  },
  "actions": {
    "meta_rewrites": [...],
    "schema_updates": [...],
    "cro_experiments": [...],
    "content_refreshes": [...],
    "new_pages": [...]
  },
  "deferred": [
    {
      "reason": "capacity_exceeded",
      "opportunity": {...},
      "requeue_week": "2026-W09"
    }
  ]
}
```

The plan is saved to `data/snapshots/YYYY-WXX/weekly-plan.json` and committed to the repo. Deferred items are automatically re-scored in the next cycle.
