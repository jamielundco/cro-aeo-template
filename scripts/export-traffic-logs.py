#!/usr/bin/env python3
"""Export and aggregate Cloudflare Workers traffic logs.

Reads traffic log entries from Cloudflare KV (traffic-logger namespace)
and aggregates them by page and source type (organic, ai_referral,
direct, social, paid, referral, email, other).

Output: data/traffic/traffic-{date}.json
"""

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig

SOURCE_TYPES = [
    "organic", "ai_referral", "direct", "social",
    "paid", "referral", "email", "other",
]


def list_kv_keys(namespace_id: str, prefix: str = "") -> list[str]:
    """List keys in a Cloudflare KV namespace using wrangler."""
    cmd = ["wrangler", "kv:key", "list", "--namespace-id", namespace_id]
    if prefix:
        cmd.extend(["--prefix", prefix])

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            print(f"  WARNING: wrangler kv:key list failed: {result.stderr[:300]}")
            return []
        data = json.loads(result.stdout)
        return [entry["name"] for entry in data] if isinstance(data, list) else []
    except Exception as e:
        print(f"  ERROR: Failed to list KV keys: {e}")
        return []


def get_kv_value(namespace_id: str, key: str) -> str | None:
    """Get a single value from Cloudflare KV."""
    cmd = ["wrangler", "kv:key", "get", "--namespace-id", namespace_id, key]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            return None
        return result.stdout
    except Exception as e:
        print(f"  WARNING: Failed to get KV key '{key}': {e}")
        return None


def classify_source(source: str, medium: str, referrer: str) -> str:
    """Classify a traffic source into a source type category."""
    source_lower = (source or "").lower()
    medium_lower = (medium or "").lower()
    referrer_lower = (referrer or "").lower()

    # AI referral patterns
    ai_sources = ["chatgpt", "perplexity", "claude", "gemini", "copilot", "bard", "you.com"]
    if any(ai in source_lower or ai in referrer_lower for ai in ai_sources):
        return "ai_referral"

    # Standard channel classification
    if medium_lower in ("organic", "search") or source_lower in ("google", "bing", "duckduckgo", "yahoo"):
        return "organic"
    if medium_lower == "cpc" or medium_lower == "paid" or "ads" in source_lower:
        return "paid"
    if medium_lower == "social" or source_lower in ("facebook", "twitter", "linkedin", "instagram", "tiktok"):
        return "social"
    if medium_lower == "email" or "email" in source_lower:
        return "email"
    if medium_lower == "referral":
        return "referral"
    if source_lower == "(direct)" or (not source and not medium):
        return "direct"
    return "other"


def aggregate_logs(entries: list[dict]) -> dict:
    """Aggregate traffic log entries by page and source type."""
    by_page = defaultdict(lambda: defaultdict(int))
    by_source = defaultdict(int)
    total = 0

    for entry in entries:
        page = entry.get("path", entry.get("page_path", entry.get("url", "/")))
        source = entry.get("source", "")
        medium = entry.get("medium", "")
        referrer = entry.get("referrer", "")
        source_type = classify_source(source, medium, referrer)

        by_page[page][source_type] += 1
        by_page[page]["total"] += 1
        by_source[source_type] += 1
        total += 1

    # Convert to serialisable structure
    page_breakdown = []
    for page, counts in sorted(by_page.items(), key=lambda x: x[1].get("total", 0), reverse=True):
        row = {"page": page, "total": counts.get("total", 0)}
        for st in SOURCE_TYPES:
            row[st] = counts.get(st, 0)
        page_breakdown.append(row)

    source_breakdown = {st: by_source.get(st, 0) for st in SOURCE_TYPES}
    source_breakdown["total"] = total

    return {
        "total_entries": total,
        "by_source_type": source_breakdown,
        "by_page": page_breakdown,
    }


def main():
    parser = argparse.ArgumentParser(description="Export Cloudflare Workers traffic logs")
    parser.add_argument("--config", default=None, help="Path to site config file")
    parser.add_argument("--date", default=None, help="Date to export (YYYY-MM-DD, default: yesterday)")
    parser.add_argument("--days", type=int, default=1, help="Number of days to export (default: 1)")
    parser.add_argument("--dry-run", action="store_true", help="List keys without downloading")
    args = parser.parse_args()

    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    cf_config = config.get("cloudflare", {})
    kv_namespaces = cf_config.get("kv_namespaces", {})
    traffic_ns = kv_namespaces.get("traffic_logger", kv_namespaces.get("traffic-logger", ""))

    if not traffic_ns:
        traffic_ns = os.environ.get("CF_TRAFFIC_KV_NAMESPACE", "")
    if not traffic_ns:
        print("ERROR: No traffic-logger KV namespace found in config or CF_TRAFFIC_KV_NAMESPACE env var.")
        sys.exit(1)

    target_date = date.fromisoformat(args.date) if args.date else date.today() - timedelta(days=1)
    now = datetime.utcnow()
    date_str = target_date.isoformat()

    print(f"=== Traffic Log Export ({date_str}) ===")
    print(f"KV namespace: {traffic_ns}")
    print(f"Date range: {args.days} day(s) ending {date_str}")
    print()

    all_entries = []

    for day_offset in range(args.days):
        export_date = target_date - timedelta(days=day_offset)
        prefix = f"traffic:{export_date.isoformat()}"
        print(f"Fetching keys for {export_date.isoformat()} (prefix: {prefix})...")

        keys = list_kv_keys(traffic_ns, prefix=prefix)
        print(f"  Found {len(keys)} key(s).")

        if args.dry_run:
            for k in keys[:5]:
                print(f"    {k}")
            if len(keys) > 5:
                print(f"    ... and {len(keys) - 5} more")
            continue

        for key in keys:
            raw = get_kv_value(traffic_ns, key)
            if not raw:
                continue
            try:
                entry = json.loads(raw)
                if isinstance(entry, list):
                    all_entries.extend(entry)
                elif isinstance(entry, dict):
                    all_entries.append(entry)
            except json.JSONDecodeError:
                print(f"    WARNING: Malformed JSON for key '{key}'")

    if args.dry_run:
        print("\n[dry-run] No data downloaded.")
        sys.exit(0)

    print(f"\nTotal entries collected: {len(all_entries)}")

    # Aggregate
    print("Aggregating traffic data...")
    aggregated = aggregate_logs(all_entries)

    # Build record
    record = {
        "timestamp": now.isoformat() + "Z",
        "date": date_str,
        "days_covered": args.days,
        "kv_namespace": traffic_ns,
        "aggregation": aggregated,
        "raw_entry_count": len(all_entries),
    }

    # Print summary
    print(f"\n--- Summary ---")
    print(f"  Total entries: {aggregated['total_entries']}")
    for st in SOURCE_TYPES:
        count = aggregated["by_source_type"].get(st, 0)
        if count > 0:
            pct = count / max(aggregated["total_entries"], 1) * 100
            print(f"  {st}: {count} ({pct:.1f}%)")
    print(f"  Unique pages: {len(aggregated['by_page'])}")

    # Save
    output_dir = PROJECT_ROOT / "data" / "traffic"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"traffic-{date_str}.json"

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, default=str)
        print(f"\nSaved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save traffic export: {e}")
        sys.exit(1)

    print("Traffic log export complete.")


if __name__ == "__main__":
    main()
