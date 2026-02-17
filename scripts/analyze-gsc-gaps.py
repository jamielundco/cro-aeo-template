#!/usr/bin/env python3
"""Analyze GSC data for content gaps and SEO opportunities.

Reads the latest GSC snapshot and classifies keywords into three gap
buckets: no_dedicated_page, striking_distance, and low_ctr. Calculates
opportunity scores based on impressions, position, and CTR potential.

Output: data/analysis/gsc-gaps-{date}.json
"""

import argparse
import glob
import json
import math
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


# Thresholds for gap classification
STRIKING_DISTANCE_MIN = 10
STRIKING_DISTANCE_MAX = 20
LOW_CTR_THRESHOLD = 0.02
LOW_CTR_MIN_IMPRESSIONS = 50
NO_DEDICATED_PAGE_MIN_PAGES = 3

# Expected CTR by position (used for opportunity scoring)
EXPECTED_CTR_BY_POSITION = {
    1: 0.30, 2: 0.18, 3: 0.12, 4: 0.08, 5: 0.06,
    6: 0.05, 7: 0.04, 8: 0.03, 9: 0.025, 10: 0.02,
}


def find_latest_snapshot(snapshots_dir, prefix):
    """Find the most recent snapshot file with the given prefix."""
    pattern = str(snapshots_dir / f"{prefix}-*.json")
    files = sorted(glob.glob(pattern), reverse=True)
    if not files:
        return None
    return files[0]


def load_snapshot(filepath):
    """Load and return a JSON snapshot file."""
    with open(filepath, "r") as f:
        return json.load(f)


def classify_no_dedicated_page(aggregated_queries):
    """Find queries ranking across too many pages (no single authority)."""
    results = []
    for item in aggregated_queries:
        page_count = item.get("page_count", len(item.get("pages", [])))
        if page_count >= NO_DEDICATED_PAGE_MIN_PAGES:
            opportunity = calculate_no_page_opportunity(item)
            results.append({
                "query": item["query"],
                "page_count": page_count,
                "pages": item.get("pages", []),
                "total_clicks": item.get("total_clicks", 0),
                "total_impressions": item.get("total_impressions", 0),
                "avg_position": item.get("avg_position", 0),
                "avg_ctr": item.get("avg_ctr", 0),
                "gap_type": "no_dedicated_page",
                "opportunity_score": opportunity,
            })

    results.sort(key=lambda x: x["opportunity_score"], reverse=True)
    return results


def classify_striking_distance(aggregated_queries):
    """Find queries in positions 10-20 (page 2, easy wins)."""
    results = []
    for item in aggregated_queries:
        avg_pos = item.get("avg_position", 0)
        if STRIKING_DISTANCE_MIN <= avg_pos <= STRIKING_DISTANCE_MAX:
            opportunity = calculate_striking_distance_opportunity(item)
            results.append({
                "query": item["query"],
                "pages": item.get("pages", []),
                "total_clicks": item.get("total_clicks", 0),
                "total_impressions": item.get("total_impressions", 0),
                "avg_position": avg_pos,
                "avg_ctr": item.get("avg_ctr", 0),
                "gap_type": "striking_distance",
                "opportunity_score": opportunity,
                "estimated_clicks_if_page1": estimate_page1_clicks(item),
            })

    results.sort(key=lambda x: x["opportunity_score"], reverse=True)
    return results


def classify_low_ctr(aggregated_queries):
    """Find queries with CTR below expected for their position."""
    results = []
    for item in aggregated_queries:
        avg_ctr = item.get("avg_ctr", 0)
        avg_pos = item.get("avg_position", 0)
        impressions = item.get("total_impressions", 0)

        if impressions < LOW_CTR_MIN_IMPRESSIONS:
            continue

        expected_ctr = get_expected_ctr(avg_pos)
        if avg_ctr < expected_ctr * 0.5:  # Less than half expected CTR
            opportunity = calculate_low_ctr_opportunity(item, expected_ctr)
            results.append({
                "query": item["query"],
                "pages": item.get("pages", []),
                "total_clicks": item.get("total_clicks", 0),
                "total_impressions": impressions,
                "avg_position": avg_pos,
                "avg_ctr": avg_ctr,
                "expected_ctr": expected_ctr,
                "ctr_gap": round(expected_ctr - avg_ctr, 4),
                "gap_type": "low_ctr",
                "opportunity_score": opportunity,
                "estimated_additional_clicks": estimate_ctr_improvement_clicks(
                    item, expected_ctr
                ),
            })

    results.sort(key=lambda x: x["opportunity_score"], reverse=True)
    return results


def get_expected_ctr(position):
    """Get expected CTR for a given position."""
    pos_int = max(1, min(10, round(position)))
    return EXPECTED_CTR_BY_POSITION.get(pos_int, 0.01)


def calculate_no_page_opportunity(item):
    """Score opportunity for queries without a dedicated page."""
    impressions = item.get("total_impressions", 0)
    page_count = item.get("page_count", 1)
    # Higher score for more impressions and more page fragmentation
    fragmentation_factor = min(page_count / 3.0, 3.0)
    return round(math.log1p(impressions) * fragmentation_factor, 2)


def calculate_striking_distance_opportunity(item):
    """Score opportunity for striking distance queries."""
    impressions = item.get("total_impressions", 0)
    position = item.get("avg_position", 15)
    # Closer to page 1 = higher opportunity
    proximity_factor = max(0, (STRIKING_DISTANCE_MAX - position) / 10.0)
    return round(math.log1p(impressions) * (1 + proximity_factor), 2)


def calculate_low_ctr_opportunity(item, expected_ctr):
    """Score opportunity for low CTR queries."""
    impressions = item.get("total_impressions", 0)
    actual_ctr = item.get("avg_ctr", 0)
    ctr_gap = expected_ctr - actual_ctr
    return round(impressions * ctr_gap, 2)


def estimate_page1_clicks(item):
    """Estimate additional clicks if query moved to page 1."""
    impressions = item.get("total_impressions", 0)
    current_clicks = item.get("total_clicks", 0)
    # Assume position 5 CTR if moved to page 1
    estimated = int(impressions * 0.06)
    return max(0, estimated - current_clicks)


def estimate_ctr_improvement_clicks(item, expected_ctr):
    """Estimate additional clicks from CTR improvement."""
    impressions = item.get("total_impressions", 0)
    current_clicks = item.get("total_clicks", 0)
    expected_clicks = int(impressions * expected_ctr)
    return max(0, expected_clicks - current_clicks)


def compute_analysis_summary(no_dedicated, striking, low_ctr):
    """Compute aggregate summary statistics."""
    all_gaps = no_dedicated + striking + low_ctr

    total_impression_opportunity = sum(g.get("total_impressions", 0) for g in all_gaps)
    total_click_opportunity = (
        sum(g.get("estimated_clicks_if_page1", 0) for g in striking) +
        sum(g.get("estimated_additional_clicks", 0) for g in low_ctr)
    )

    return {
        "total_gap_queries": len(all_gaps),
        "no_dedicated_page_count": len(no_dedicated),
        "striking_distance_count": len(striking),
        "low_ctr_count": len(low_ctr),
        "total_impression_opportunity": total_impression_opportunity,
        "estimated_additional_clicks": total_click_opportunity,
        "top_opportunities": [
            g["query"] for g in sorted(
                all_gaps, key=lambda x: x["opportunity_score"], reverse=True
            )[:20]
        ],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Analyze GSC data for content gaps and opportunities"
    )
    parser.add_argument(
        "--config", default=None,
        help="Path to site config file (default: auto-detect)"
    )
    parser.add_argument(
        "--snapshot", default=None,
        help="Path to specific GSC snapshot file (default: latest)"
    )
    args = parser.parse_args()

    # Load site configuration
    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    snapshots_dir = PROJECT_ROOT / "data" / "snapshots"

    # Find GSC snapshot
    if args.snapshot:
        snapshot_file = args.snapshot
    else:
        snapshot_file = find_latest_snapshot(snapshots_dir, "gsc")
        if not snapshot_file:
            print(f"ERROR: No GSC snapshot found in {snapshots_dir}")
            sys.exit(1)

    print(f"Analyzing GSC snapshot: {snapshot_file}")

    # Load snapshot data
    try:
        snapshot = load_snapshot(snapshot_file)
    except Exception as e:
        print(f"ERROR: Failed to load snapshot: {e}")
        sys.exit(1)

    aggregated_queries = snapshot.get("aggregated_queries", [])
    if not aggregated_queries:
        print("ERROR: No aggregated_queries found in snapshot.")
        sys.exit(1)

    print(f"Loaded {len(aggregated_queries)} aggregated queries.")

    # Classify gaps
    print("Classifying content gaps...")

    no_dedicated = classify_no_dedicated_page(aggregated_queries)
    print(f"  No dedicated page: {len(no_dedicated)} queries")

    striking = classify_striking_distance(aggregated_queries)
    print(f"  Striking distance: {len(striking)} queries")

    low_ctr = classify_low_ctr(aggregated_queries)
    print(f"  Low CTR: {len(low_ctr)} queries")

    # Compute summary
    summary = compute_analysis_summary(no_dedicated, striking, low_ctr)
    print(f"Total gap queries: {summary['total_gap_queries']}")
    print(f"Estimated additional clicks: {summary['estimated_additional_clicks']}")

    # Assemble output
    output = {
        "metadata": {
            "analyzed_at": today.isoformat(),
            "source_snapshot": str(snapshot_file),
            "summary": summary,
        },
        "gaps": {
            "no_dedicated_page": no_dedicated,
            "striking_distance": striking,
            "low_ctr": low_ctr,
        },
    }

    # Save to data/analysis/
    output_dir = PROJECT_ROOT / "data" / "analysis"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"gsc-gaps-{today.isoformat()}.json"

    try:
        with open(output_file, "w") as f:
            json.dump(output, f, indent=2, default=str)
        print(f"Saved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save output: {e}")
        sys.exit(1)

    print("GSC gap analysis complete.")


if __name__ == "__main__":
    main()
