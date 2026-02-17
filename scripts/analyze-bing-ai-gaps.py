#!/usr/bin/env python3
"""Analyze Bing AI citation gaps and cross-reference with GSC data.

Reads the latest Bing AI snapshot to identify queries where the site
is not cited or has low engagement. Cross-references with GSC data
to find overlapping opportunities and unique AI-only gaps.

Output: data/analysis/bing-ai-gaps-{date}.json
"""

import argparse
import glob
import json
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


MIN_IMPRESSIONS_FOR_ANALYSIS = 3
LOW_CTR_THRESHOLD = 0.02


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


def extract_bing_ai_queries(snapshot):
    """Extract all grounding queries from Bing AI snapshot."""
    queries = snapshot.get("grounding_queries", [])
    return queries


def extract_citation_gaps(snapshot):
    """Extract pre-identified citation gaps from the import."""
    return snapshot.get("citation_gaps", {})


def build_gsc_query_index(gsc_snapshot):
    """Build a lookup index from GSC aggregated queries."""
    index = {}
    aggregated = gsc_snapshot.get("aggregated_queries", [])
    for item in aggregated:
        query = item.get("query", "").lower().strip()
        if query:
            index[query] = {
                "total_clicks": item.get("total_clicks", 0),
                "total_impressions": item.get("total_impressions", 0),
                "avg_ctr": item.get("avg_ctr", 0),
                "avg_position": item.get("avg_position", 0),
                "pages": item.get("pages", []),
                "page_count": item.get("page_count", 0),
            }
    return index


def analyze_uncited_queries(bing_queries, gsc_index):
    """Identify queries where site appears in Bing AI but is not well-cited."""
    uncited = []
    for row in bing_queries:
        query = row.get("grounding_query", "").lower().strip()
        impressions = row.get("impressions", 0)
        clicks = row.get("clicks", 0)
        url = row.get("url", "")

        if impressions < MIN_IMPRESSIONS_FOR_ANALYSIS:
            continue

        ctr = clicks / impressions if impressions > 0 else 0

        # Query has impressions but no clicks or very low CTR
        if clicks == 0 or ctr < LOW_CTR_THRESHOLD:
            gsc_data = gsc_index.get(query, None)

            entry = {
                "grounding_query": row.get("grounding_query", ""),
                "url": url,
                "bing_ai_impressions": impressions,
                "bing_ai_clicks": clicks,
                "bing_ai_ctr": round(ctr, 4),
                "has_gsc_presence": gsc_data is not None,
            }

            if gsc_data:
                entry["gsc_clicks"] = gsc_data["total_clicks"]
                entry["gsc_impressions"] = gsc_data["total_impressions"]
                entry["gsc_avg_position"] = gsc_data["avg_position"]
                entry["gsc_pages"] = gsc_data["pages"]
                entry["overlap_type"] = "both_channels"
            else:
                entry["overlap_type"] = "ai_only"

            uncited.append(entry)

    return uncited


def find_overlapping_queries(bing_queries, gsc_index):
    """Find queries appearing in both Bing AI and GSC data."""
    overlaps = []
    seen_queries = set()

    for row in bing_queries:
        query = row.get("grounding_query", "").lower().strip()
        if not query or query in seen_queries:
            continue
        seen_queries.add(query)

        gsc_data = gsc_index.get(query)
        if gsc_data:
            overlaps.append({
                "query": row.get("grounding_query", ""),
                "bing_ai_impressions": row.get("impressions", 0),
                "bing_ai_clicks": row.get("clicks", 0),
                "bing_ai_url": row.get("url", ""),
                "gsc_clicks": gsc_data["total_clicks"],
                "gsc_impressions": gsc_data["total_impressions"],
                "gsc_avg_position": gsc_data["avg_position"],
                "gsc_avg_ctr": gsc_data["avg_ctr"],
                "gsc_pages": gsc_data["pages"],
                "combined_impressions": (
                    row.get("impressions", 0) + gsc_data["total_impressions"]
                ),
            })

    overlaps.sort(key=lambda x: x["combined_impressions"], reverse=True)
    return overlaps


def find_ai_only_queries(bing_queries, gsc_index):
    """Find queries that appear in Bing AI but NOT in GSC."""
    ai_only = []
    seen_queries = set()

    for row in bing_queries:
        query = row.get("grounding_query", "").lower().strip()
        if not query or query in seen_queries:
            continue
        seen_queries.add(query)

        if query not in gsc_index:
            ai_only.append({
                "query": row.get("grounding_query", ""),
                "bing_ai_impressions": row.get("impressions", 0),
                "bing_ai_clicks": row.get("clicks", 0),
                "bing_ai_url": row.get("url", ""),
                "gap_type": "ai_only_no_organic",
                "recommendation": (
                    "Create dedicated content targeting this query "
                    "to capture both AI and organic traffic"
                ),
            })

    ai_only.sort(key=lambda x: x["bing_ai_impressions"], reverse=True)
    return ai_only


def score_gaps(uncited, ai_only, overlaps):
    """Assign opportunity scores to each gap category."""
    scored_uncited = []
    for item in uncited:
        imp = item.get("bing_ai_impressions", 0)
        has_gsc = 1.5 if item.get("has_gsc_presence") else 1.0
        score = round(imp * has_gsc * 0.1, 2)
        scored_uncited.append({**item, "opportunity_score": score})

    scored_ai_only = []
    for item in ai_only:
        imp = item.get("bing_ai_impressions", 0)
        # Higher score for AI-only (net new opportunity)
        score = round(imp * 2.0 * 0.1, 2)
        scored_ai_only.append({**item, "opportunity_score": score})

    scored_uncited.sort(key=lambda x: x["opportunity_score"], reverse=True)
    scored_ai_only.sort(key=lambda x: x["opportunity_score"], reverse=True)

    return scored_uncited, scored_ai_only


def compute_analysis_summary(uncited, ai_only, overlaps, bing_queries, gsc_index):
    """Compute aggregate summary statistics."""
    unique_bing_queries = len(set(
        r.get("grounding_query", "").lower().strip() for r in bing_queries
    ))

    return {
        "total_bing_ai_queries": unique_bing_queries,
        "total_gsc_queries": len(gsc_index),
        "overlapping_queries": len(overlaps),
        "ai_only_queries": len(ai_only),
        "uncited_gap_queries": len(uncited),
        "overlap_rate": round(
            len(overlaps) / unique_bing_queries, 4
        ) if unique_bing_queries > 0 else 0.0,
        "top_ai_only_queries": [
            q["query"] for q in ai_only[:10]
        ],
        "top_uncited_queries": [
            q["grounding_query"] for q in uncited[:10]
        ],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Analyze Bing AI citation gaps with GSC cross-reference"
    )
    parser.add_argument(
        "--config", default=None,
        help="Path to site config file (default: auto-detect)"
    )
    parser.add_argument(
        "--bing-snapshot", default=None,
        help="Path to specific Bing AI snapshot (default: latest)"
    )
    parser.add_argument(
        "--gsc-snapshot", default=None,
        help="Path to specific GSC snapshot (default: latest)"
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

    # Find Bing AI snapshot
    if args.bing_snapshot:
        bing_file = args.bing_snapshot
    else:
        bing_file = find_latest_snapshot(snapshots_dir, "bing-ai")
        if not bing_file:
            print(f"ERROR: No Bing AI snapshot found in {snapshots_dir}")
            sys.exit(1)

    # Find GSC snapshot (optional but recommended)
    gsc_file = None
    gsc_index = {}
    if args.gsc_snapshot:
        gsc_file = args.gsc_snapshot
    else:
        gsc_file = find_latest_snapshot(snapshots_dir, "gsc")

    print(f"Bing AI snapshot: {bing_file}")
    print(f"GSC snapshot: {gsc_file or 'NOT FOUND (skipping cross-reference)'}")

    # Load Bing AI data
    try:
        bing_snapshot = load_snapshot(bing_file)
    except Exception as e:
        print(f"ERROR: Failed to load Bing AI snapshot: {e}")
        sys.exit(1)

    bing_queries = extract_bing_ai_queries(bing_snapshot)
    if not bing_queries:
        print("ERROR: No grounding queries found in Bing AI snapshot.")
        sys.exit(1)
    print(f"Loaded {len(bing_queries)} Bing AI grounding queries.")

    # Load GSC data if available
    if gsc_file:
        try:
            gsc_snapshot = load_snapshot(gsc_file)
            gsc_index = build_gsc_query_index(gsc_snapshot)
            print(f"Loaded {len(gsc_index)} GSC queries for cross-reference.")
        except Exception as e:
            print(f"WARNING: Failed to load GSC snapshot: {e}")

    # Analyze gaps
    print("Analyzing citation gaps...")
    uncited = analyze_uncited_queries(bing_queries, gsc_index)
    print(f"  Uncited/low-engagement queries: {len(uncited)}")

    print("Finding overlapping queries...")
    overlaps = find_overlapping_queries(bing_queries, gsc_index)
    print(f"  Overlapping queries: {len(overlaps)}")

    print("Finding AI-only queries...")
    ai_only = find_ai_only_queries(bing_queries, gsc_index)
    print(f"  AI-only queries (no GSC presence): {len(ai_only)}")

    # Score gaps
    print("Scoring opportunities...")
    scored_uncited, scored_ai_only = score_gaps(uncited, ai_only, overlaps)

    # Compute summary
    summary = compute_analysis_summary(
        scored_uncited, scored_ai_only, overlaps, bing_queries, gsc_index
    )
    print(f"Summary: {summary['total_bing_ai_queries']} AI queries, "
          f"{summary['overlapping_queries']} overlaps, "
          f"{summary['ai_only_queries']} AI-only")

    # Assemble output
    output = {
        "metadata": {
            "analyzed_at": today.isoformat(),
            "bing_ai_snapshot": str(bing_file),
            "gsc_snapshot": str(gsc_file) if gsc_file else None,
            "summary": summary,
        },
        "uncited_queries": scored_uncited,
        "ai_only_queries": scored_ai_only,
        "overlapping_queries": overlaps,
    }

    # Save to data/analysis/
    output_dir = PROJECT_ROOT / "data" / "analysis"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"bing-ai-gaps-{today.isoformat()}.json"

    try:
        with open(output_file, "w") as f:
            json.dump(output, f, indent=2, default=str)
        print(f"Saved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save output: {e}")
        sys.exit(1)

    print("Bing AI gap analysis complete.")


if __name__ == "__main__":
    main()
