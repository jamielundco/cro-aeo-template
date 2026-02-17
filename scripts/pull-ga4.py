#!/usr/bin/env python3
"""Pull page-level data from GA4 Data API.

Fetches sessions, conversions (add_to_cart, begin_checkout, purchase),
engagement rate by pagePath, sessionDefaultChannelGroup, and date.
Also identifies AI referral traffic using ai-referral-patterns.json.

Output: data/snapshots/ga4-{date}.json
"""

import argparse
import base64
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


def load_ga4_client():
    """Initialize the GA4 BetaAnalyticsDataClient from env credentials."""
    from google.analytics.data_v1beta import BetaAnalyticsDataClient
    from google.oauth2 import service_account

    raw = os.environ.get("GA4_SERVICE_ACCOUNT_JSON")
    if not raw:
        print("ERROR: GA4_SERVICE_ACCOUNT_JSON environment variable is not set.")
        sys.exit(1)

    try:
        creds_json = json.loads(base64.b64decode(raw))
    except Exception as e:
        print(f"ERROR: Failed to decode GA4_SERVICE_ACCOUNT_JSON: {e}")
        sys.exit(1)

    credentials = service_account.Credentials.from_service_account_info(
        creds_json,
        scopes=["https://www.googleapis.com/auth/analytics.readonly"],
    )
    client = BetaAnalyticsDataClient(credentials=credentials)
    return client


def load_ai_referral_patterns():
    """Load AI referral source patterns from config."""
    patterns_file = PROJECT_ROOT / "config" / "ai-referral-patterns.json"
    if not patterns_file.exists():
        print(f"WARNING: {patterns_file} not found, skipping AI referral detection.")
        return []

    try:
        with open(patterns_file, "r") as f:
            data = json.load(f)
        # Expect a list of pattern objects with 'source' and optional 'medium' keys
        return data if isinstance(data, list) else data.get("patterns", [])
    except Exception as e:
        print(f"WARNING: Could not parse ai-referral-patterns.json: {e}")
        return []


def build_page_report_request(property_id, start_date, end_date):
    """Build the RunReportRequest for page-level metrics."""
    from google.analytics.data_v1beta.types import (
        DateRange,
        Dimension,
        Metric,
        RunReportRequest,
    )

    return RunReportRequest(
        property=f"properties/{property_id}",
        dimensions=[
            Dimension(name="pagePath"),
            Dimension(name="sessionDefaultChannelGroup"),
            Dimension(name="date"),
        ],
        metrics=[
            Metric(name="sessions"),
            Metric(name="engagementRate"),
            Metric(name="eventCount"),
            Metric(name="conversions"),
        ],
        date_ranges=[
            DateRange(start_date=start_date, end_date=end_date),
        ],
        limit=100000,
    )


def build_conversion_event_request(property_id, start_date, end_date, event_name):
    """Build a RunReportRequest for a specific conversion event."""
    from google.analytics.data_v1beta.types import (
        DateRange,
        Dimension,
        FilterExpression,
        Filter,
        Metric,
        RunReportRequest,
    )

    return RunReportRequest(
        property=f"properties/{property_id}",
        dimensions=[
            Dimension(name="pagePath"),
            Dimension(name="date"),
        ],
        metrics=[
            Metric(name="eventCount"),
        ],
        date_ranges=[
            DateRange(start_date=start_date, end_date=end_date),
        ],
        dimension_filter=FilterExpression(
            filter=Filter(
                field_name="eventName",
                string_filter=Filter.StringFilter(
                    value=event_name,
                    match_type=Filter.StringFilter.MatchType.EXACT,
                ),
            )
        ),
        limit=100000,
    )


def parse_report_rows(response):
    """Parse GA4 RunReportResponse into list of dicts."""
    rows = []
    for row in response.rows:
        dims = [dv.value for dv in row.dimension_values]
        mets = [mv.value for mv in row.metric_values]
        rows.append({
            "page_path": dims[0] if len(dims) > 0 else "",
            "channel_group": dims[1] if len(dims) > 1 else "",
            "date": dims[2] if len(dims) > 2 else "",
            "sessions": int(mets[0]) if len(mets) > 0 else 0,
            "engagement_rate": float(mets[1]) if len(mets) > 1 else 0.0,
            "event_count": int(mets[2]) if len(mets) > 2 else 0,
            "conversions": int(mets[3]) if len(mets) > 3 else 0,
        })
    return rows


def parse_event_rows(response, event_name):
    """Parse conversion event report into list of dicts."""
    rows = []
    for row in response.rows:
        dims = [dv.value for dv in row.dimension_values]
        mets = [mv.value for mv in row.metric_values]
        rows.append({
            "page_path": dims[0] if len(dims) > 0 else "",
            "date": dims[1] if len(dims) > 1 else "",
            "event_name": event_name,
            "event_count": int(mets[0]) if len(mets) > 0 else 0,
        })
    return rows


def identify_ai_referral_traffic(page_rows, patterns):
    """Tag rows that match AI referral patterns."""
    if not patterns:
        return []

    ai_rows = []
    pattern_sources = set()
    for p in patterns:
        src = p.get("source", "").lower() if isinstance(p, dict) else str(p).lower()
        if src:
            pattern_sources.add(src)

    for row in page_rows:
        channel = row.get("channel_group", "").lower()
        # Check if channel matches any AI referral pattern
        for src in pattern_sources:
            if src in channel:
                ai_rows.append({**row, "ai_referral_source": src})
                break

    return ai_rows


def main():
    parser = argparse.ArgumentParser(
        description="Pull page-level data from GA4 Data API"
    )
    parser.add_argument(
        "--config", default=None,
        help="Path to site config file (default: auto-detect)"
    )
    parser.add_argument(
        "--days", type=int, default=30,
        help="Number of days to look back (default: 30)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be fetched without making API calls"
    )
    args = parser.parse_args()

    # Load site configuration
    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
        property_id = config.get("ga4_property_id")
        if not property_id:
            print("ERROR: ga4_property_id not found in site config.")
            sys.exit(1)
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    end_date = today.isoformat()
    start_date = (today - timedelta(days=args.days)).isoformat()

    print(f"GA4 Pull: property={property_id}, range={start_date} to {end_date}")

    if args.dry_run:
        print("DRY RUN: No API calls made.")
        return

    # Initialize GA4 client
    try:
        client = load_ga4_client()
    except Exception as e:
        print(f"ERROR: Failed to initialize GA4 client: {e}")
        sys.exit(1)

    # Pull main page-level report
    print("Fetching page-level metrics...")
    try:
        request = build_page_report_request(property_id, start_date, end_date)
        response = client.run_report(request)
        page_rows = parse_report_rows(response)
        print(f"  Retrieved {len(page_rows)} page rows.")
    except Exception as e:
        print(f"ERROR: Failed to fetch page report: {e}")
        sys.exit(1)

    # Pull conversion events individually for granularity
    conversion_events = ["add_to_cart", "begin_checkout", "purchase"]
    all_conversion_rows = []

    for event_name in conversion_events:
        print(f"Fetching conversion event: {event_name}...")
        try:
            request = build_conversion_event_request(
                property_id, start_date, end_date, event_name
            )
            response = client.run_report(request)
            event_rows = parse_event_rows(response, event_name)
            all_conversion_rows.extend(event_rows)
            print(f"  Retrieved {len(event_rows)} rows for {event_name}.")
        except Exception as e:
            print(f"WARNING: Failed to fetch {event_name} events: {e}")

    # Identify AI referral traffic
    print("Checking AI referral patterns...")
    ai_patterns = load_ai_referral_patterns()
    ai_referral_rows = identify_ai_referral_traffic(page_rows, ai_patterns)
    print(f"  Found {len(ai_referral_rows)} AI referral rows.")

    # Assemble output
    output = {
        "metadata": {
            "property_id": property_id,
            "date_range": {"start": start_date, "end": end_date},
            "pulled_at": today.isoformat(),
            "total_page_rows": len(page_rows),
            "total_conversion_rows": len(all_conversion_rows),
            "total_ai_referral_rows": len(ai_referral_rows),
        },
        "page_metrics": page_rows,
        "conversion_events": all_conversion_rows,
        "ai_referral_traffic": ai_referral_rows,
    }

    # Save to data/snapshots/
    output_dir = PROJECT_ROOT / "data" / "snapshots"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"ga4-{today.isoformat()}.json"

    try:
        with open(output_file, "w") as f:
            json.dump(output, f, indent=2, default=str)
        print(f"Saved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save output: {e}")
        sys.exit(1)

    print("GA4 pull complete.")


if __name__ == "__main__":
    main()
