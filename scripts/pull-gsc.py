#!/usr/bin/env python3
"""Pull keyword and page data from Google Search Console API.

Fetches searchAnalytics data with query, page, clicks, impressions, ctr,
and position. Uses a 16-month lookback with 50K row limit. Segments results
into: no-dedicated-page, striking-distance (pos 10-20), and low-ctr buckets.
Filters out brand terms from config.

Output: data/snapshots/gsc-{date}.json
"""

import argparse
import base64
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


LOOKBACK_DAYS = 16 * 30  # ~16 months
ROW_LIMIT = 50000
LOW_CTR_THRESHOLD = 0.02
STRIKING_DISTANCE_MIN = 10
STRIKING_DISTANCE_MAX = 20


def load_gsc_service():
    """Initialize the GSC API service from env credentials."""
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    raw = os.environ.get("GSC_SERVICE_ACCOUNT_JSON")
    if not raw:
        print("ERROR: GSC_SERVICE_ACCOUNT_JSON environment variable is not set.")
        sys.exit(1)

    try:
        creds_json = json.loads(base64.b64decode(raw))
    except Exception as e:
        print(f"ERROR: Failed to decode GSC_SERVICE_ACCOUNT_JSON: {e}")
        sys.exit(1)

    credentials = service_account.Credentials.from_service_account_info(
        creds_json,
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
    )
    service = build("webmasters", "v3", credentials=credentials)
    return service


def fetch_search_analytics(service, site_url, start_date, end_date, start_row=0):
    """Fetch a batch of searchAnalytics rows from GSC."""
    request_body = {
        "startDate": start_date,
        "endDate": end_date,
        "dimensions": ["query", "page", "date"],
        "rowLimit": ROW_LIMIT,
        "startRow": start_row,
        "dimensionFilterGroups": [],
    }

    response = service.searchanalytics().query(
        siteUrl=site_url, body=request_body
    ).execute()

    return response.get("rows", [])


def parse_gsc_rows(raw_rows):
    """Parse GSC API response rows into structured dicts."""
    parsed = []
    for row in raw_rows:
        keys = row.get("keys", [])
        parsed.append({
            "query": keys[0] if len(keys) > 0 else "",
            "page": keys[1] if len(keys) > 1 else "",
            "date": keys[2] if len(keys) > 2 else "",
            "clicks": row.get("clicks", 0),
            "impressions": row.get("impressions", 0),
            "ctr": round(row.get("ctr", 0.0), 4),
            "position": round(row.get("position", 0.0), 1),
        })
    return parsed


def filter_brand_terms(rows, brand_terms):
    """Remove rows where the query contains a brand term."""
    if not brand_terms:
        return rows

    brand_lower = [term.lower() for term in brand_terms]
    filtered = []
    brand_filtered_count = 0

    for row in rows:
        query_lower = row["query"].lower()
        is_brand = any(term in query_lower for term in brand_lower)
        if is_brand:
            brand_filtered_count += 1
        else:
            filtered.append(row)

    print(f"  Filtered {brand_filtered_count} brand term rows.")
    return filtered


def aggregate_by_query(rows):
    """Aggregate rows by query to compute overall metrics per keyword."""
    query_map = {}
    for row in rows:
        q = row["query"]
        if q not in query_map:
            query_map[q] = {
                "query": q,
                "pages": set(),
                "total_clicks": 0,
                "total_impressions": 0,
                "positions": [],
            }
        query_map[q]["pages"].add(row["page"])
        query_map[q]["total_clicks"] += row["clicks"]
        query_map[q]["total_impressions"] += row["impressions"]
        query_map[q]["positions"].append(row["position"])

    aggregated = []
    for q, data in query_map.items():
        avg_pos = sum(data["positions"]) / len(data["positions"]) if data["positions"] else 0
        total_imp = data["total_impressions"]
        total_clicks = data["total_clicks"]
        aggregated.append({
            "query": q,
            "pages": list(data["pages"]),
            "page_count": len(data["pages"]),
            "total_clicks": total_clicks,
            "total_impressions": total_imp,
            "avg_ctr": round(total_clicks / total_imp, 4) if total_imp > 0 else 0.0,
            "avg_position": round(avg_pos, 1),
        })

    return aggregated


def segment_queries(aggregated):
    """Classify queries into gap segments."""
    segments = {
        "no_dedicated_page": [],
        "striking_distance": [],
        "low_ctr": [],
    }

    for item in aggregated:
        avg_pos = item["avg_position"]
        avg_ctr = item["avg_ctr"]

        # Striking distance: ranking positions 10-20 (page 2)
        if STRIKING_DISTANCE_MIN <= avg_pos <= STRIKING_DISTANCE_MAX:
            segments["striking_distance"].append(item)

        # Low CTR: below threshold with meaningful impressions
        if avg_ctr < LOW_CTR_THRESHOLD and item["total_impressions"] > 50:
            segments["low_ctr"].append(item)

        # No dedicated page: multiple pages ranking for same query
        # (indicates no single authoritative page)
        if item["page_count"] >= 3:
            segments["no_dedicated_page"].append(item)

    return segments


def main():
    parser = argparse.ArgumentParser(
        description="Pull keyword + page data from Google Search Console API"
    )
    parser.add_argument(
        "--config", default=None,
        help="Path to site config file (default: auto-detect)"
    )
    parser.add_argument(
        "--days", type=int, default=LOOKBACK_DAYS,
        help=f"Number of days to look back (default: {LOOKBACK_DAYS})"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be fetched without making API calls"
    )
    args = parser.parse_args()

    # Load site configuration
    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
        site_url = config.get("gsc_site_url")
        brand_terms = config.get("brand_terms", [])
        if not site_url:
            print("ERROR: gsc_site_url not found in site config.")
            sys.exit(1)
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    end_date = (today - timedelta(days=3)).isoformat()  # GSC has ~3-day delay
    start_date = (today - timedelta(days=args.days)).isoformat()

    print(f"GSC Pull: site={site_url}, range={start_date} to {end_date}")
    print(f"  Brand terms to filter: {brand_terms}")

    if args.dry_run:
        print("DRY RUN: No API calls made.")
        return

    # Initialize GSC service
    try:
        service = load_gsc_service()
    except Exception as e:
        print(f"ERROR: Failed to initialize GSC service: {e}")
        sys.exit(1)

    # Fetch all rows with pagination
    print("Fetching search analytics data...")
    all_raw_rows = []
    start_row = 0

    while True:
        try:
            batch = fetch_search_analytics(
                service, site_url, start_date, end_date, start_row
            )
            if not batch:
                break
            all_raw_rows.extend(batch)
            print(f"  Fetched {len(batch)} rows (total: {len(all_raw_rows)})")
            if len(batch) < ROW_LIMIT:
                break
            start_row += len(batch)
        except Exception as e:
            print(f"ERROR: Failed to fetch search analytics: {e}")
            sys.exit(1)

    print(f"Total raw rows fetched: {len(all_raw_rows)}")

    # Parse and process
    parsed_rows = parse_gsc_rows(all_raw_rows)
    print(f"Parsed {len(parsed_rows)} rows.")

    # Filter brand terms
    filtered_rows = filter_brand_terms(parsed_rows, brand_terms)
    print(f"Rows after brand filtering: {len(filtered_rows)}")

    # Aggregate by query
    aggregated = aggregate_by_query(filtered_rows)
    print(f"Unique queries: {len(aggregated)}")

    # Segment into buckets
    segments = segment_queries(aggregated)
    print(f"Segments:")
    for seg_name, seg_rows in segments.items():
        print(f"  {seg_name}: {len(seg_rows)} queries")

    # Assemble output
    output = {
        "metadata": {
            "site_url": site_url,
            "date_range": {"start": start_date, "end": end_date},
            "pulled_at": today.isoformat(),
            "total_raw_rows": len(all_raw_rows),
            "total_parsed_rows": len(parsed_rows),
            "total_filtered_rows": len(filtered_rows),
            "unique_queries": len(aggregated),
        },
        "raw_rows": filtered_rows,
        "aggregated_queries": aggregated,
        "segments": segments,
    }

    # Save to data/snapshots/
    output_dir = PROJECT_ROOT / "data" / "snapshots"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"gsc-{today.isoformat()}.json"

    try:
        with open(output_file, "w") as f:
            json.dump(output, f, indent=2, default=str)
        print(f"Saved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save output: {e}")
        sys.exit(1)

    print("GSC pull complete.")


if __name__ == "__main__":
    main()
