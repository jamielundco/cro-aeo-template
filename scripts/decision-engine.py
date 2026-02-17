#!/usr/bin/env python3
"""Unified decision engine combining all analysis into a prioritized action plan.

Reads GSC gap analysis, Bing AI gap analysis, and GA4 conversion data to
produce a scored, prioritized weekly action list. Enforces weekly caps from
config and detects keyword cannibalization across pages.

Action types: new_page, content_refresh, meta_rewrite, schema_update, cro_adjustment

Output: data/decisions/weekly-plan-{date}.json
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


# Default weekly caps (overridable via config)
DEFAULT_WEEKLY_CAPS = {
    "new_pages": 3,
    "content_refreshes": 5,
    "meta_rewrites": 10,
    "schema_updates": 5,
    "cro_adjustments": 3,
}

ACTION_TYPE_MAP = {
    "new_pages": "new_page",
    "content_refreshes": "content_refresh",
    "meta_rewrites": "meta_rewrite",
    "schema_updates": "schema_update",
    "cro_adjustments": "cro_adjustment",
}


def find_latest_file(directory, prefix):
    """Find the most recent file with the given prefix."""
    pattern = str(directory / f"{prefix}-*.json")
    files = sorted(glob.glob(pattern), reverse=True)
    return files[0] if files else None


def load_json(filepath):
    """Load and return a JSON file."""
    with open(filepath, "r") as f:
        return json.load(f)


def load_analysis_files(analysis_dir, snapshots_dir):
    """Load all required analysis and snapshot files."""
    files = {}

    # GSC gaps analysis
    gsc_gaps_file = find_latest_file(analysis_dir, "gsc-gaps")
    if gsc_gaps_file:
        files["gsc_gaps"] = load_json(gsc_gaps_file)
        print(f"Loaded GSC gaps: {gsc_gaps_file}")
    else:
        print("WARNING: No GSC gaps analysis found.")
        files["gsc_gaps"] = None

    # Bing AI gaps analysis
    bing_ai_gaps_file = find_latest_file(analysis_dir, "bing-ai-gaps")
    if bing_ai_gaps_file:
        files["bing_ai_gaps"] = load_json(bing_ai_gaps_file)
        print(f"Loaded Bing AI gaps: {bing_ai_gaps_file}")
    else:
        print("WARNING: No Bing AI gaps analysis found.")
        files["bing_ai_gaps"] = None

    # GA4 snapshot for conversion data
    ga4_file = find_latest_file(snapshots_dir, "ga4")
    if ga4_file:
        files["ga4"] = load_json(ga4_file)
        print(f"Loaded GA4 data: {ga4_file}")
    else:
        print("WARNING: No GA4 snapshot found.")
        files["ga4"] = None

    return files


def build_page_conversion_index(ga4_data):
    """Build index of conversion rates by page path from GA4 data."""
    index = {}
    if not ga4_data:
        return index

    # Index page metrics for session/engagement data
    for row in ga4_data.get("page_metrics", []):
        page = row.get("page_path", "")
        if page not in index:
            index[page] = {
                "sessions": 0,
                "conversions": 0,
                "engagement_rate": 0.0,
                "conversion_events": {},
            }
        index[page]["sessions"] += row.get("sessions", 0)
        index[page]["conversions"] += row.get("conversions", 0)
        index[page]["engagement_rate"] = max(
            index[page]["engagement_rate"],
            row.get("engagement_rate", 0.0),
        )

    # Index conversion events
    for row in ga4_data.get("conversion_events", []):
        page = row.get("page_path", "")
        event = row.get("event_name", "")
        count = row.get("event_count", 0)
        if page in index:
            index[page]["conversion_events"][event] = (
                index[page]["conversion_events"].get(event, 0) + count
            )

    return index


def score_opportunity(item, conversion_index):
    """Calculate composite opportunity score.

    Score = traffic_potential * conversion_likelihood * gap_severity
    """
    # Traffic potential: based on impressions
    impressions = item.get("total_impressions", 0) or item.get("bing_ai_impressions", 0)
    traffic_potential = min(impressions / 1000.0, 10.0)

    # Conversion likelihood: based on page conversion data
    pages = item.get("pages", [item.get("url", "")])
    conversion_likelihood = 1.0  # default baseline

    for page in pages:
        if page in conversion_index:
            conv_data = conversion_index[page]
            sessions = conv_data.get("sessions", 0)
            conversions = conv_data.get("conversions", 0)
            if sessions > 0:
                conv_rate = conversions / sessions
                conversion_likelihood = max(conversion_likelihood, 1.0 + conv_rate * 10)

    # Gap severity: based on gap type
    gap_type = item.get("gap_type", "")
    severity_map = {
        "no_dedicated_page": 3.0,
        "striking_distance": 2.5,
        "low_ctr": 2.0,
        "ai_only_no_organic": 2.0,
        "no_clicks": 1.5,
        "no_url": 1.8,
    }
    gap_severity = severity_map.get(gap_type, 1.0)

    score = round(traffic_potential * conversion_likelihood * gap_severity, 2)
    return score


def determine_action_type(item):
    """Determine the recommended action type for a gap item."""
    gap_type = item.get("gap_type", "")

    if gap_type == "no_dedicated_page":
        return "new_page"
    elif gap_type == "ai_only_no_organic":
        return "new_page"
    elif gap_type == "striking_distance":
        return "content_refresh"
    elif gap_type == "low_ctr":
        # Low CTR often fixable with meta rewrite
        position = item.get("avg_position", 0)
        if position <= 5:
            return "meta_rewrite"
        else:
            return "content_refresh"
    elif gap_type in ("no_clicks", "no_url"):
        return "schema_update"
    else:
        return "content_refresh"


def generate_action_items(data_files, conversion_index):
    """Generate scored action items from all analysis sources."""
    actions = []

    # Process GSC gaps
    if data_files.get("gsc_gaps"):
        gaps = data_files["gsc_gaps"].get("gaps", {})

        for gap_type, items in gaps.items():
            for item in items:
                score = score_opportunity(item, conversion_index)
                action_type = determine_action_type(item)
                actions.append({
                    "query": item.get("query", ""),
                    "source": "gsc",
                    "gap_type": gap_type,
                    "action_type": action_type,
                    "score": score,
                    "pages": item.get("pages", []),
                    "impressions": item.get("total_impressions", 0),
                    "clicks": item.get("total_clicks", 0),
                    "avg_position": item.get("avg_position", 0),
                    "details": {
                        "estimated_clicks_if_page1": item.get("estimated_clicks_if_page1"),
                        "estimated_additional_clicks": item.get("estimated_additional_clicks"),
                        "ctr_gap": item.get("ctr_gap"),
                    },
                })

    # Process Bing AI gaps
    if data_files.get("bing_ai_gaps"):
        # Uncited queries
        for item in data_files["bing_ai_gaps"].get("uncited_queries", []):
            score = score_opportunity(item, conversion_index)
            actions.append({
                "query": item.get("grounding_query", ""),
                "source": "bing_ai",
                "gap_type": item.get("overlap_type", "uncited"),
                "action_type": determine_action_type(item),
                "score": score,
                "pages": [item.get("url", "")] if item.get("url") else [],
                "impressions": item.get("bing_ai_impressions", 0),
                "clicks": item.get("bing_ai_clicks", 0),
                "details": {
                    "has_gsc_presence": item.get("has_gsc_presence", False),
                    "gsc_position": item.get("gsc_avg_position"),
                },
            })

        # AI-only queries
        for item in data_files["bing_ai_gaps"].get("ai_only_queries", []):
            score = score_opportunity(item, conversion_index)
            actions.append({
                "query": item.get("query", ""),
                "source": "bing_ai",
                "gap_type": "ai_only_no_organic",
                "action_type": "new_page",
                "score": score,
                "pages": [item.get("bing_ai_url", "")] if item.get("bing_ai_url") else [],
                "impressions": item.get("bing_ai_impressions", 0),
                "clicks": item.get("bing_ai_clicks", 0),
                "details": {
                    "recommendation": item.get("recommendation", ""),
                },
            })

    # Sort by score descending
    actions.sort(key=lambda x: x["score"], reverse=True)
    return actions


def detect_cannibalization(actions):
    """Detect queries where multiple pages compete for the same keyword."""
    cannibalization = []
    query_pages = {}

    for action in actions:
        query = action.get("query", "").lower().strip()
        pages = action.get("pages", [])
        if query and len(pages) > 1:
            if query not in query_pages:
                query_pages[query] = set()
            query_pages[query].update(pages)

    for query, pages in query_pages.items():
        if len(pages) >= 2:
            cannibalization.append({
                "query": query,
                "competing_pages": list(pages),
                "page_count": len(pages),
                "recommendation": (
                    "Consolidate content into a single authoritative page "
                    "and redirect or deoptimize competing pages."
                ),
            })

    cannibalization.sort(key=lambda x: x["page_count"], reverse=True)
    return cannibalization


def apply_weekly_caps(actions, weekly_caps):
    """Apply weekly caps to action items by type."""
    capped_actions = []
    cap_counters = {v: 0 for v in ACTION_TYPE_MAP.values()}

    # Map config cap keys to action types
    type_limits = {}
    for cap_key, action_type in ACTION_TYPE_MAP.items():
        type_limits[action_type] = weekly_caps.get(cap_key, DEFAULT_WEEKLY_CAPS.get(cap_key, 999))

    included = 0
    excluded = 0

    for action in actions:
        action_type = action["action_type"]
        current_count = cap_counters.get(action_type, 0)
        limit = type_limits.get(action_type, 999)

        if current_count < limit:
            action["within_cap"] = True
            cap_counters[action_type] = current_count + 1
            included += 1
        else:
            action["within_cap"] = False
            excluded += 1

        capped_actions.append(action)

    print(f"  Actions within caps: {included}, deferred: {excluded}")
    return capped_actions


def build_weekly_plan(capped_actions, cannibalization, weekly_caps):
    """Structure the final weekly plan output."""
    # Separate capped vs deferred
    active_actions = [a for a in capped_actions if a.get("within_cap")]
    deferred_actions = [a for a in capped_actions if not a.get("within_cap")]

    # Group active actions by type
    by_type = {}
    for action in active_actions:
        atype = action["action_type"]
        if atype not in by_type:
            by_type[atype] = []
        by_type[atype].append(action)

    return {
        "active_actions": active_actions,
        "deferred_actions": deferred_actions[:50],  # Cap deferred list size
        "actions_by_type": by_type,
        "cannibalization_issues": cannibalization,
        "caps_applied": weekly_caps,
        "action_counts": {
            atype: len(items) for atype, items in by_type.items()
        },
    }


def compute_plan_summary(plan):
    """Compute summary statistics for the weekly plan."""
    active = plan.get("active_actions", [])
    deferred = plan.get("deferred_actions", [])
    cannibalization = plan.get("cannibalization_issues", [])

    total_potential_impressions = sum(a.get("impressions", 0) for a in active)
    avg_score = round(
        sum(a.get("score", 0) for a in active) / len(active), 2
    ) if active else 0

    return {
        "total_active_actions": len(active),
        "total_deferred_actions": len(deferred),
        "cannibalization_issues": len(cannibalization),
        "total_potential_impressions": total_potential_impressions,
        "avg_opportunity_score": avg_score,
        "action_breakdown": plan.get("action_counts", {}),
        "top_actions": [
            {"query": a["query"], "type": a["action_type"], "score": a["score"]}
            for a in active[:10]
        ],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Unified decision engine: prioritized weekly action plan"
    )
    parser.add_argument(
        "--config", default=None,
        help="Path to site config file (default: auto-detect)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print plan summary without saving"
    )
    args = parser.parse_args()

    # Load site configuration
    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
        weekly_caps = config.get("weekly_caps", DEFAULT_WEEKLY_CAPS)
        # Merge with defaults for any missing keys
        for key, default_val in DEFAULT_WEEKLY_CAPS.items():
            if key not in weekly_caps:
                weekly_caps[key] = default_val
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    analysis_dir = PROJECT_ROOT / "data" / "analysis"
    snapshots_dir = PROJECT_ROOT / "data" / "snapshots"

    print("Decision Engine: Loading analysis data...")
    print(f"Weekly caps: {weekly_caps}")

    # Load all data sources
    try:
        data_files = load_analysis_files(analysis_dir, snapshots_dir)
    except Exception as e:
        print(f"ERROR: Failed to load analysis files: {e}")
        sys.exit(1)

    # Check we have at least one data source
    if not any(data_files.values()):
        print("ERROR: No analysis or snapshot data available. Run analysis scripts first.")
        sys.exit(1)

    # Build conversion index from GA4
    print("Building conversion index from GA4 data...")
    conversion_index = build_page_conversion_index(data_files.get("ga4"))
    print(f"  Indexed {len(conversion_index)} pages with conversion data.")

    # Generate and score action items
    print("Generating action items...")
    actions = generate_action_items(data_files, conversion_index)
    print(f"  Generated {len(actions)} total action items.")

    # Detect cannibalization
    print("Detecting keyword cannibalization...")
    cannibalization = detect_cannibalization(actions)
    print(f"  Found {len(cannibalization)} cannibalization issues.")

    # Apply weekly caps
    print("Applying weekly caps...")
    capped_actions = apply_weekly_caps(actions, weekly_caps)

    # Build the plan
    plan = build_weekly_plan(capped_actions, cannibalization, weekly_caps)
    summary = compute_plan_summary(plan)

    print(f"\nWeekly Plan Summary:")
    print(f"  Active actions: {summary['total_active_actions']}")
    print(f"  Deferred actions: {summary['total_deferred_actions']}")
    print(f"  Cannibalization issues: {summary['cannibalization_issues']}")
    print(f"  Action breakdown: {summary['action_breakdown']}")

    if args.dry_run:
        print("\nDRY RUN: Plan not saved.")
        print(json.dumps(summary, indent=2))
        return

    # Assemble output
    output = {
        "metadata": {
            "generated_at": today.isoformat(),
            "summary": summary,
            "config_caps": weekly_caps,
        },
        "plan": plan,
    }

    # Save to data/decisions/
    output_dir = PROJECT_ROOT / "data" / "decisions"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"weekly-plan-{today.isoformat()}.json"

    try:
        with open(output_file, "w") as f:
            json.dump(output, f, indent=2, default=str)
        print(f"\nSaved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save output: {e}")
        sys.exit(1)

    print("Decision engine complete.")


if __name__ == "__main__":
    main()
