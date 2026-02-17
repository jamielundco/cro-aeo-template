#!/usr/bin/env python3
"""Pull keyword and page traffic data from Bing Webmaster Tools API.

Fetches keyword-level data and page traffic statistics using the
Bing WMT REST API. Requires BING_WMT_API_KEY environment variable.

Output: data/snapshots/bing-{date}.json
"""

import argparse
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


BING_WMT_BASE_URL = "https://ssl.bing.com/webmaster/api.svc/json"
DEFAULT_LOOKBACK_DAYS = 30


def get_api_key():
    """Retrieve Bing WMT API key from environment."""
    api_key = os.environ.get("BING_WMT_API_KEY")
    if not api_key:
        print("ERROR: BING_WMT_API_KEY environment variable is not set.")
        sys.exit(1)
    return api_key


def fetch_keyword_data(api_key, site_url):
    """Fetch keyword data from Bing WMT API."""
    url = f"{BING_WMT_BASE_URL}/GetQueryStats"
    params = {
        "apikey": api_key,
        "siteUrl": site_url,
    }

    print("  Requesting keyword stats...")
    response = requests.get(url, params=params, timeout=60)
    response.raise_for_status()

    data = response.json()
    # Bing WMT returns data in a 'd' wrapper in some API versions
    results = data.get("d", data) if isinstance(data, dict) else data

    if isinstance(results, dict):
        results = results.get("Results", results.get("results", []))

    return results if isinstance(results, list) else []


def fetch_page_stats(api_key, site_url):
    """Fetch page traffic statistics from Bing WMT API."""
    url = f"{BING_WMT_BASE_URL}/GetPageStats"
    params = {
        "apikey": api_key,
        "siteUrl": site_url,
    }

    print("  Requesting page stats...")
    response = requests.get(url, params=params, timeout=60)
    response.raise_for_status()

    data = response.json()
    results = data.get("d", data) if isinstance(data, dict) else data

    if isinstance(results, dict):
        results = results.get("Results", results.get("results", []))

    return results if isinstance(results, list) else []


def fetch_rank_and_traffic(api_key, site_url):
    """Fetch rank and traffic data from Bing WMT API."""
    url = f"{BING_WMT_BASE_URL}/GetRankAndTrafficStats"
    params = {
        "apikey": api_key,
        "siteUrl": site_url,
    }

    print("  Requesting rank and traffic stats...")
    response = requests.get(url, params=params, timeout=60)
    response.raise_for_status()

    data = response.json()
    results = data.get("d", data) if isinstance(data, dict) else data

    if isinstance(results, dict):
        results = results.get("Results", results.get("results", []))

    return results if isinstance(results, list) else []


def normalize_keyword_data(raw_keywords):
    """Normalize keyword data into consistent format."""
    normalized = []
    for item in raw_keywords:
        if isinstance(item, dict):
            normalized.append({
                "query": item.get("Query", item.get("query", "")),
                "impressions": item.get("Impressions", item.get("impressions", 0)),
                "clicks": item.get("Clicks", item.get("clicks", 0)),
                "position": item.get("AvgClickPosition", item.get("position", 0)),
                "avg_impression_position": item.get(
                    "AvgImpressionPosition",
                    item.get("avg_impression_position", 0),
                ),
                "date": item.get("Date", item.get("date", "")),
            })
    return normalized


def normalize_page_stats(raw_pages):
    """Normalize page stats into consistent format."""
    normalized = []
    for item in raw_pages:
        if isinstance(item, dict):
            normalized.append({
                "url": item.get("Url", item.get("url", "")),
                "impressions": item.get("Impressions", item.get("impressions", 0)),
                "clicks": item.get("Clicks", item.get("clicks", 0)),
                "avg_click_position": item.get(
                    "AvgClickPosition", item.get("avg_click_position", 0)
                ),
                "avg_impression_position": item.get(
                    "AvgImpressionPosition",
                    item.get("avg_impression_position", 0),
                ),
                "crawled_pages": item.get("CrawledPages", item.get("crawled_pages", 0)),
            })
    return normalized


def compute_summary_stats(keywords, pages):
    """Compute high-level summary statistics."""
    total_clicks = sum(k.get("clicks", 0) for k in keywords)
    total_impressions = sum(k.get("impressions", 0) for k in keywords)
    avg_position = 0.0

    positions = [k.get("position", 0) for k in keywords if k.get("position", 0) > 0]
    if positions:
        avg_position = round(sum(positions) / len(positions), 1)

    return {
        "total_keywords": len(keywords),
        "total_pages": len(pages),
        "total_clicks": total_clicks,
        "total_impressions": total_impressions,
        "avg_ctr": round(total_clicks / total_impressions, 4) if total_impressions > 0 else 0.0,
        "avg_position": avg_position,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Pull keyword and page data from Bing Webmaster Tools API"
    )
    parser.add_argument(
        "--config", default=None,
        help="Path to site config file (default: auto-detect)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print what would be fetched without making API calls"
    )
    args = parser.parse_args()

    # Load site configuration
    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
        site_url = config.get("site_url")
        if not site_url:
            # Fall back to gsc_site_url
            site_url = config.get("gsc_site_url", "")
        if not site_url:
            print("ERROR: site_url not found in site config.")
            sys.exit(1)
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    api_key = get_api_key()

    print(f"Bing WMT Pull: site={site_url}")

    if args.dry_run:
        print("DRY RUN: No API calls made.")
        return

    # Fetch keyword data
    raw_keywords = []
    try:
        raw_keywords = fetch_keyword_data(api_key, site_url)
        print(f"  Retrieved {len(raw_keywords)} keyword rows.")
    except requests.exceptions.HTTPError as e:
        print(f"WARNING: Failed to fetch keyword data: {e}")
    except Exception as e:
        print(f"WARNING: Unexpected error fetching keyword data: {e}")

    # Fetch page stats
    raw_pages = []
    try:
        raw_pages = fetch_page_stats(api_key, site_url)
        print(f"  Retrieved {len(raw_pages)} page rows.")
    except requests.exceptions.HTTPError as e:
        print(f"WARNING: Failed to fetch page stats: {e}")
    except Exception as e:
        print(f"WARNING: Unexpected error fetching page stats: {e}")

    # Fetch rank and traffic
    rank_traffic = []
    try:
        rank_traffic = fetch_rank_and_traffic(api_key, site_url)
        print(f"  Retrieved {len(rank_traffic)} rank/traffic rows.")
    except requests.exceptions.HTTPError as e:
        print(f"WARNING: Failed to fetch rank/traffic data: {e}")
    except Exception as e:
        print(f"WARNING: Unexpected error fetching rank/traffic: {e}")

    # Normalize data
    keywords = normalize_keyword_data(raw_keywords)
    pages = normalize_page_stats(raw_pages)
    summary = compute_summary_stats(keywords, pages)

    print(f"Summary: {summary['total_keywords']} keywords, {summary['total_pages']} pages")

    # Assemble output
    output = {
        "metadata": {
            "site_url": site_url,
            "pulled_at": today.isoformat(),
            "summary": summary,
        },
        "keywords": keywords,
        "page_stats": pages,
        "rank_traffic": rank_traffic,
    }

    # Save to data/snapshots/
    output_dir = PROJECT_ROOT / "data" / "snapshots"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"bing-{today.isoformat()}.json"

    try:
        with open(output_file, "w") as f:
            json.dump(output, f, indent=2, default=str)
        print(f"Saved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save output: {e}")
        sys.exit(1)

    print("Bing WMT pull complete.")


if __name__ == "__main__":
    main()
