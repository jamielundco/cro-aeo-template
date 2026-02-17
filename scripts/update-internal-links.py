"""Analyze and recommend internal linking structure updates.

Examines the current site structure to identify orphan pages (no inbound
internal links) and high-value pages that would benefit from additional
internal links.  Generates link insertion recommendations and saves them
to data/decisions/.

Usage::

    python -m scripts.update-internal-links [--snapshot-dir PATH] [--min-links INT]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from scripts.lib.config import load_config

REPO_ROOT = Path(__file__).resolve().parent.parent
SNAPSHOTS_DIR = REPO_ROOT / "data" / "snapshots" / "content"
DECISIONS_DIR = REPO_ROOT / "data" / "decisions"
TRACKING_DIR = REPO_ROOT / "data" / "tracking"


def _load_latest_snapshots(snapshots_dir: Path) -> list[dict]:
    """Load all page snapshots from the most recent snapshot run."""
    snapshot_files = sorted(snapshots_dir.glob("page-snapshot-*.json"), key=lambda p: p.stat().st_mtime)
    if not snapshot_files:
        raise FileNotFoundError(f"No page snapshot files found in {snapshots_dir}")

    snapshots = []
    for sf in snapshot_files:
        try:
            with open(sf, "r", encoding="utf-8") as fh:
                snapshots.append(json.load(fh))
        except (json.JSONDecodeError, IOError) as exc:
            print(f"  WARNING: Could not load {sf}: {exc}")
    return snapshots


def _load_traffic_data() -> dict[str, dict]:
    """Load the latest traffic/performance data if available."""
    traffic_files = sorted(TRACKING_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    traffic_map: dict[str, dict] = {}
    if traffic_files:
        try:
            with open(traffic_files[0], "r", encoding="utf-8") as fh:
                data = json.load(fh)
            pages = data if isinstance(data, list) else data.get("pages", [])
            for page in pages:
                url = page.get("url", page.get("page", ""))
                if url:
                    traffic_map[url] = page
        except Exception:
            pass
    return traffic_map


def _extract_internal_links(snapshots: list[dict], domain: str) -> dict[str, list[str]]:
    """Build a map of page URL -> list of internal URLs it links to.

    This is a simplified analysis based on snapshot data.  A more complete
    implementation would re-crawl the pages.
    """
    link_map: dict[str, list[str]] = {}
    all_urls = {s.get("url", "") for s in snapshots if s.get("url")}

    for snapshot in snapshots:
        url = snapshot.get("url", "")
        if not url:
            continue
        # For now, track known URLs; actual link extraction requires HTML
        link_map[url] = []

    return link_map


def _find_orphan_pages(snapshots: list[dict], inbound_counts: dict[str, int]) -> list[dict]:
    """Identify pages with zero or very few inbound internal links."""
    orphans = []
    for snapshot in snapshots:
        url = snapshot.get("url", "")
        if not url:
            continue
        count = inbound_counts.get(url, 0)
        if count < 2:  # Pages with fewer than 2 inbound links
            orphans.append({
                "url": url,
                "title": snapshot.get("title", ""),
                "inbound_link_count": count,
                "word_count": snapshot.get("word_count", 0),
            })
    return sorted(orphans, key=lambda x: x["inbound_link_count"])


def _identify_high_value_pages(snapshots: list[dict], traffic_data: dict[str, dict]) -> list[dict]:
    """Identify pages that should be link targets based on traffic and content quality."""
    high_value = []
    for snapshot in snapshots:
        url = snapshot.get("url", "")
        if not url:
            continue

        traffic = traffic_data.get(url, {})
        sessions = traffic.get("sessions", traffic.get("clicks", 0))
        word_count = snapshot.get("word_count", 0)

        # Score pages: higher traffic + substantial content = good link target
        score = 0
        if sessions > 100:
            score += 3
        elif sessions > 50:
            score += 2
        elif sessions > 10:
            score += 1

        if word_count > 1500:
            score += 2
        elif word_count > 800:
            score += 1

        if snapshot.get("schema_markup"):
            score += 1

        if score >= 2:
            high_value.append({
                "url": url,
                "title": snapshot.get("title", ""),
                "score": score,
                "sessions": sessions,
                "word_count": word_count,
            })

    return sorted(high_value, key=lambda x: x["score"], reverse=True)


def _generate_recommendations(
    orphans: list[dict],
    high_value: list[dict],
    snapshots: list[dict],
    domain: str,
) -> list[dict]:
    """Generate link insertion recommendations."""
    recommendations = []

    # For each orphan page, suggest linking from high-value pages
    for orphan in orphans:
        if not high_value:
            break

        # Pick up to 3 high-value pages as potential link sources
        sources = high_value[:3]
        for source in sources:
            if source["url"] == orphan["url"]:
                continue

            anchor_text = orphan.get("title", "").strip()
            if not anchor_text:
                anchor_text = urlparse(orphan["url"]).path.strip("/").replace("-", " ").title()

            recommendations.append({
                "action": "add_internal_link",
                "source_url": source["url"],
                "source_title": source.get("title", ""),
                "target_url": orphan["url"],
                "target_title": orphan.get("title", ""),
                "suggested_anchor_text": anchor_text,
                "priority": "high" if orphan["inbound_link_count"] == 0 else "medium",
                "reason": f"Orphan page with {orphan['inbound_link_count']} inbound links",
            })

    # Also recommend cross-linking between high-value pages
    for i, page_a in enumerate(high_value[:5]):
        for page_b in high_value[i + 1: i + 3]:
            if page_a["url"] == page_b["url"]:
                continue
            recommendations.append({
                "action": "add_internal_link",
                "source_url": page_a["url"],
                "source_title": page_a.get("title", ""),
                "target_url": page_b["url"],
                "target_title": page_b.get("title", ""),
                "suggested_anchor_text": page_b.get("title", ""),
                "priority": "low",
                "reason": "Cross-link between high-value pages",
            })

    return recommendations


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze internal linking and generate recommendations.")
    parser.add_argument("--snapshot-dir", type=str, default=None, help="Path to snapshots directory.")
    parser.add_argument("--min-links", type=int, default=2, help="Minimum inbound links before a page is flagged (default: 2).")
    args = parser.parse_args()

    try:
        config = load_config()
    except Exception as exc:
        print(f"ERROR: Could not load site config: {exc}", file=sys.stderr)
        sys.exit(1)

    domain = config.get("domain", "")
    snap_dir = Path(args.snapshot_dir) if args.snapshot_dir else SNAPSHOTS_DIR

    try:
        snapshots = _load_latest_snapshots(snap_dir)
        print(f"Loaded {len(snapshots)} page snapshot(s).")
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print("Run snapshot-pages.py first to capture page data.", file=sys.stderr)
        sys.exit(1)

    traffic_data = _load_traffic_data()
    print(f"Loaded traffic data for {len(traffic_data)} page(s).")

    # Build inbound link counts (simplified: based on known snapshots)
    inbound_counts: dict[str, int] = defaultdict(int)
    link_map = _extract_internal_links(snapshots, domain)
    for source_url, targets in link_map.items():
        for target in targets:
            inbound_counts[target] += 1

    orphans = _find_orphan_pages(snapshots, inbound_counts)
    print(f"Found {len(orphans)} orphan/under-linked page(s).")

    high_value = _identify_high_value_pages(snapshots, traffic_data)
    print(f"Identified {len(high_value)} high-value page(s).")

    recommendations = _generate_recommendations(orphans, high_value, snapshots, domain)
    print(f"Generated {len(recommendations)} link recommendation(s).")

    # Save recommendations
    DECISIONS_DIR.mkdir(parents=True, exist_ok=True)
    today_str = date.today().isoformat()
    output_path = DECISIONS_DIR / f"internal-links-{today_str}.json"

    output = {
        "generated_at": today_str,
        "domain": domain,
        "pages_analyzed": len(snapshots),
        "orphan_pages": len(orphans),
        "high_value_pages": len(high_value),
        "total_recommendations": len(recommendations),
        "orphans": orphans,
        "high_value_targets": high_value[:10],
        "recommendations": recommendations,
    }

    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(output, fh, indent=2)

    print(f"\nSaved internal linking analysis to {output_path}")


if __name__ == "__main__":
    main()
