# Phase 4: CRO Execution (Wednesday)

## Overview

The Wednesday CRO execution phase applies conversion rate optimization changes identified in the weekly plan. All changes are tracked with before/after snapshots to enable measurement and rollback.

## Meta Tag Optimization

### Title Tags

Title rewrites target pages with low CTR relative to their position. The system generates optimized titles following proven patterns:

```python
TITLE_PATTERNS = {
    "commercial": "{Primary Keyword} - {Benefit} | {Brand}",
    "comparison": "Best {Category} {Year}: {Product} vs {Competitor}",
    "informational": "{Question}? {Short Answer} | {Brand}",
    "transactional": "{Product} - {Price Signal} {CTA} | {Brand}"
}
```

Example transformation:

```
Before: "Widget Pro - Our Products - Example Store"
After:  "Widget Pro: #1 Rated for Small Business (2026) | Example Store"
```

### Meta Descriptions

Descriptions are rewritten to improve click-through with clear value propositions and calls to action:

```python
def generate_meta_description(page_data, keyword_data):
    return {
        "url": page_data.url,
        "before": page_data.current_description,
        "after": build_description(
            keyword=keyword_data.primary_keyword,
            usp=page_data.unique_selling_point,
            cta=page_data.conversion_action,
            max_length=155
        )
    }
```

## Schema Markup Updates

The system adds or updates structured data to improve rich result eligibility.

### Supported Schema Types

| Schema Type  | When Applied                            | Expected SERP Feature    |
|--------------|----------------------------------------|--------------------------|
| Product      | Product/service pages with pricing     | Price, rating, availability |
| FAQPage      | Pages with Q&A content sections        | FAQ accordion in SERP    |
| HowTo        | Tutorial and guide pages               | Step-by-step rich result |
| BreadcrumbList | All pages with breadcrumb navigation | Breadcrumb trail in SERP |

### Schema Generation

```python
def generate_product_schema(page_data):
    return {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": page_data.product_name,
        "description": page_data.short_description,
        "image": page_data.primary_image,
        "offers": {
            "@type": "Offer",
            "price": page_data.price,
            "priceCurrency": page_data.currency,
            "availability": "https://schema.org/InStock"
        },
        "aggregateRating": {
            "@type": "AggregateRating",
            "ratingValue": page_data.avg_rating,
            "reviewCount": page_data.review_count
        }
    }
```

## Experiment Tracking

Every CRO change is recorded as an experiment with full before/after state.

```json
{
  "experiment_id": "2026-W08-META-003",
  "type": "meta_rewrite",
  "url": "/products/widget-pro",
  "created_at": "2026-02-18T10:00:00Z",
  "status": "active",
  "before": {
    "title": "Widget Pro - Our Products - Example Store",
    "description": "Check out Widget Pro from Example Store.",
    "snapshot_path": "data/snapshots/2026-W08/experiments/META-003-before.json"
  },
  "after": {
    "title": "Widget Pro: #1 Rated for Small Business (2026) | Example Store",
    "description": "Widget Pro saves small businesses 40% on operations. Free trial available. Rated 4.8/5 by 2,300+ users."
  },
  "baseline_metrics": {
    "sessions_7d": 342,
    "ctr": 0.034,
    "conversions_7d": 18,
    "position": 3.2
  },
  "evaluation_dates": {
    "early_warning": "2026-02-25",
    "primary": "2026-03-04",
    "long_term": "2026-03-18"
  }
}
```

## Platform Adapter Deployment

Changes are applied through platform-specific adapters.

### Shopify Adapter

```python
class ShopifyAdapter:
    def update_meta_tags(self, url, title, description):
        """Update via Shopify Admin API metafields."""
        page = self.find_page_by_url(url)
        self.client.put(f"/admin/api/2024-01/pages/{page.id}/metafields.json", {
            "metafield": {
                "namespace": "seo",
                "key": "title",
                "value": title,
                "type": "single_line_text_field"
            }
        })

    def update_schema(self, url, schema_json):
        """Write schema to theme section via Asset API."""
        self.client.put(f"/admin/api/2024-01/themes/{self.theme_id}/assets.json", {
            "asset": {
                "key": f"snippets/schema-{slugify(url)}.liquid",
                "value": render_schema_liquid(schema_json)
            }
        })
```

### WordPress Adapter

```python
class WordPressAdapter:
    def update_meta_tags(self, url, title, description):
        """Update via WP REST API post meta (Yoast/RankMath fields)."""
        post = self.find_post_by_url(url)
        self.client.post(f"/wp-json/wp/v2/posts/{post.id}", json={
            "meta": {
                "_yoast_wpseo_title": title,
                "_yoast_wpseo_metadesc": description
            }
        })
```

## A/B Split Testing via Cloudflare Workers

For high-traffic pages, the system can run A/B tests using the variant-server worker.

```javascript
// workers/variant-server/src/index.js
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const experiment = await env.EXPERIMENTS_KV.get(url.pathname, "json");

    if (!experiment || experiment.status !== "active") {
      return fetch(request);
    }

    const variant = assignVariant(request, experiment.id);
    if (variant === "control") {
      return fetch(request);
    }

    // Apply variant modifications at the edge
    const response = await fetch(request);
    return applyVariant(response, experiment.variants[variant]);
  }
};
```

Traffic is split 50/50 by default using a cookie-based sticky assignment to ensure consistent user experience.
