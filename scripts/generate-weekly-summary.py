#!/usr/bin/env python3
"""Generate a weekly performance summary report.

Reads all data from the current week's CRO/AEO cycle and produces both
a JSON record and a human-readable Markdown report.  Summarises pages
analysed, actions taken, experiments started/completed, key metrics
(sessions, AI referral %, conversion rates), and highlights wins/losses.

Output:
  data/reports/weekly-summary-{date}.json
  data/reports/weekly-summary-{date}.md
"""

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig


def load_json_files(directory: Path, prefix: str, since: date) -> list[dict]:
    """Load all JSON files in a directory matching prefix and date range."""
    if not directory.exists():
        return []
    results = []
    for f in sorted(directory.glob(f"{prefix}*.json")):
        # Extract date from filename (expect prefix-YYYY-MM-DD.json)
        stem = f.stem
        date_part = stem.replace(prefix, "").lstrip("-")
        try:
            file_date = date.fromisoformat(date_part)
            if file_date >= since:
                with open(f, "r", encoding="utf-8") as fh:
                    results.append(json.load(fh))
        except (ValueError, json.JSONDecodeError):
            continue
    return results


def gather_week_data(week_start: date) -> dict:
    """Gather all relevant data files from the current week."""
    data_dir = PROJECT_ROOT / "data"

    return {
        "ga4_snapshots": load_json_files(data_dir / "snapshots", "ga4", week_start),
        "evaluations": load_json_files(data_dir / "evaluations", "eval", week_start),
        "rollbacks": load_json_files(data_dir / "rollbacks", "rollback", week_start),
        "emergency_rollbacks": load_json_files(data_dir / "rollbacks", "emergency", week_start),
        "deployments": load_json_files(data_dir / "deployments", "workers", week_start),
        "traffic": load_json_files(data_dir / "traffic", "traffic", week_start),
        "decisions": load_json_files(data_dir / "decisions", "decisions", week_start),
        "indexnow": load_json_files(data_dir / "deploy", "indexnow", week_start),
    }


def summarise_ga4(snapshots: list[dict]) -> dict:
    """Summarise GA4 snapshot data."""
    total_sessions = 0
    total_conversions = 0
    ai_referral_rows = 0
    pages_seen = set()

    for snap in snapshots:
        meta = snap.get("metadata", {})
        total_sessions += meta.get("total_page_rows", 0)
        ai_referral_rows += meta.get("total_ai_referral_rows", 0)

        for row in snap.get("page_metrics", []):
            pages_seen.add(row.get("page_path", ""))
            total_sessions += row.get("sessions", 0)
            total_conversions += row.get("conversions", 0)

    ai_pct = (ai_referral_rows / max(total_sessions, 1)) * 100
    conv_rate = (total_conversions / max(total_sessions, 1)) * 100

    return {
        "total_sessions": total_sessions,
        "total_conversions": total_conversions,
        "conversion_rate_pct": round(conv_rate, 2),
        "ai_referral_pct": round(ai_pct, 2),
        "unique_pages_tracked": len(pages_seen),
    }


def summarise_experiments(evaluations: list[dict]) -> dict:
    """Summarise experiment evaluation results."""
    winners = []
    losers = []
    monitoring = 0
    inconclusive = 0

    for ev in evaluations:
        for exp in ev.get("evaluations", []):
            status = exp.get("status", "")
            if status == "winner":
                winners.append(exp)
            elif status == "loser":
                losers.append(exp)
            elif status == "monitoring":
                monitoring += 1
            elif status == "inconclusive":
                inconclusive += 1

    return {
        "winners": len(winners),
        "losers": len(losers),
        "monitoring": monitoring,
        "inconclusive": inconclusive,
        "winner_details": [
            {"id": w.get("experiment_id"), "page": w.get("page_path"),
             "conv_change": w.get("conversion_change_pct")}
            for w in winners
        ],
        "loser_details": [
            {"id": lo.get("experiment_id"), "page": lo.get("page_path"),
             "conv_change": lo.get("conversion_change_pct")}
            for lo in losers
        ],
    }


def summarise_actions(data: dict) -> dict:
    """Summarise actions taken during the week."""
    total_rollbacks = sum(
        r.get("summary", {}).get("rolled_back", 0)
        for r in data["rollbacks"] + data["emergency_rollbacks"]
    )
    total_deployments = len(data["deployments"])
    total_indexnow = sum(r.get("total_urls", 0) for r in data["indexnow"])
    total_decisions = 0
    for d in data["decisions"]:
        total_decisions += len(d.get("decisions", d.get("actions", [])))

    return {
        "deployments": total_deployments,
        "rollbacks": total_rollbacks,
        "indexnow_submissions": total_indexnow,
        "decisions_made": total_decisions,
    }


def build_markdown(summary: dict, week_start: date, week_end: date) -> str:
    """Generate a Markdown report from the summary."""
    ga4 = summary["ga4_summary"]
    exp = summary["experiment_summary"]
    act = summary["actions_summary"]

    lines = [
        f"# Weekly CRO/AEO Summary",
        f"**Period:** {week_start.isoformat()} to {week_end.isoformat()}",
        f"**Generated:** {summary['timestamp']}",
        "",
        "## Key Metrics",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Total Sessions | {ga4['total_sessions']:,} |",
        f"| Total Conversions | {ga4['total_conversions']:,} |",
        f"| Conversion Rate | {ga4['conversion_rate_pct']}% |",
        f"| AI Referral Traffic | {ga4['ai_referral_pct']}% |",
        f"| Pages Tracked | {ga4['unique_pages_tracked']} |",
        "",
        "## Experiments",
        "",
        f"| Status | Count |",
        f"|--------|-------|",
        f"| Winners | {exp['winners']} |",
        f"| Losers | {exp['losers']} |",
        f"| Monitoring | {exp['monitoring']} |",
        f"| Inconclusive | {exp['inconclusive']} |",
        "",
    ]

    if exp["winner_details"]:
        lines.append("### Wins")
        lines.append("")
        for w in exp["winner_details"]:
            lines.append(f"- **{w['id']}** ({w['page']}): conversions {w['conv_change']:+.1f}%")
        lines.append("")

    if exp["loser_details"]:
        lines.append("### Losses")
        lines.append("")
        for lo in exp["loser_details"]:
            lines.append(f"- **{lo['id']}** ({lo['page']}): conversions {lo['conv_change']:+.1f}%")
        lines.append("")

    lines.extend([
        "## Actions Taken",
        "",
        f"- **Deployments:** {act['deployments']}",
        f"- **Rollbacks:** {act['rollbacks']}",
        f"- **IndexNow Submissions:** {act['indexnow_submissions']}",
        f"- **Decisions Made:** {act['decisions_made']}",
        "",
        "---",
        "*Generated by cro-aeo-template/scripts/generate-weekly-summary.py*",
    ])

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Generate weekly CRO/AEO performance summary")
    parser.add_argument("--config", default=None, help="Path to site config file")
    parser.add_argument("--week-start", default=None, help="Week start date (YYYY-MM-DD, default: last Monday)")
    parser.add_argument("--dry-run", action="store_true", help="Print summary without saving")
    args = parser.parse_args()

    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    if args.week_start:
        week_start = date.fromisoformat(args.week_start)
    else:
        # Default to last Monday
        week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    now = datetime.utcnow()
    date_str = today.isoformat()

    print(f"=== Weekly Summary ({week_start.isoformat()} to {week_end.isoformat()}) ===")

    # Gather data
    print("Gathering data files...")
    data = gather_week_data(week_start)
    for key, files in data.items():
        if files:
            print(f"  {key}: {len(files)} file(s)")

    # Build summaries
    print("\nBuilding summaries...")
    ga4_summary = summarise_ga4(data["ga4_snapshots"])
    experiment_summary = summarise_experiments(data["evaluations"])
    actions_summary = summarise_actions(data)

    summary = {
        "timestamp": now.isoformat() + "Z",
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "site": config.get("site_name", config.get("domain", "unknown")),
        "ga4_summary": ga4_summary,
        "experiment_summary": experiment_summary,
        "actions_summary": actions_summary,
    }

    # Print to stdout
    print(f"\n--- Key Metrics ---")
    print(f"  Sessions:        {ga4_summary['total_sessions']:,}")
    print(f"  Conversions:     {ga4_summary['total_conversions']:,}")
    print(f"  Conversion Rate: {ga4_summary['conversion_rate_pct']}%")
    print(f"  AI Referral %:   {ga4_summary['ai_referral_pct']}%")
    print(f"  Pages Tracked:   {ga4_summary['unique_pages_tracked']}")
    print(f"\n--- Experiments ---")
    print(f"  Winners: {experiment_summary['winners']}, Losers: {experiment_summary['losers']}, "
          f"Monitoring: {experiment_summary['monitoring']}, Inconclusive: {experiment_summary['inconclusive']}")
    print(f"\n--- Actions ---")
    for k, v in actions_summary.items():
        print(f"  {k}: {v}")

    if args.dry_run:
        print("\n[dry-run] Results not saved.")
        return

    # Generate Markdown report
    markdown = build_markdown(summary, week_start, week_end)

    # Save JSON and Markdown
    output_dir = PROJECT_ROOT / "data" / "reports"
    output_dir.mkdir(parents=True, exist_ok=True)

    json_file = output_dir / f"weekly-summary-{date_str}.json"
    md_file = output_dir / f"weekly-summary-{date_str}.md"

    try:
        with open(json_file, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, default=str)
        print(f"\nSaved JSON: {json_file}")
    except Exception as e:
        print(f"ERROR: Failed to save JSON summary: {e}")
        sys.exit(1)

    try:
        with open(md_file, "w", encoding="utf-8") as f:
            f.write(markdown)
        print(f"Saved Markdown: {md_file}")
    except Exception as e:
        print(f"ERROR: Failed to save Markdown summary: {e}")
        sys.exit(1)

    print("\nWeekly summary generation complete.")


if __name__ == "__main__":
    main()
