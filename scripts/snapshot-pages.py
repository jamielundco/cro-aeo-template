"""Capture before/after page snapshots for active experiments.

Reads the active-experiments manifest and fetches each experiment URL to
extract SEO-critical elements (title, meta description, h1, schema markup,
canonical, word count).  Snapshots are saved to data/snapshots/content/.

Usage::

    python -m scripts.snapshot-pages [--experiment-id ID] [--all]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from scripts.lib.config import load_config

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPERIMENTS_DIR = REPO_ROOT / "data" / "experiments"
SNAPSHOTS_DIR = REPO_ROOT / "data" / "snapshots" / "content"
ACTIVE_EXPERIMENTS_FILE = EXPERIMENTS_DIR / "active-experiments.json"


def _url_to_slug(url: str) -> str:
    """Convert a URL to a filesystem-safe slug."""
    parsed = urlparse(url)
    path = parsed.path.strip("/").replace("/", "-") or "homepage"
    # Remove non-alphanumeric characters except hyphens
    slug = re.sub(r"[^a-z0-9\-]", "", path.lower())
    return slug[:80]  # cap length


def _fetch_page(url: str) -> str:
    """Fetch the raw HTML of a URL."""
    try:
        import requests
    except ImportError:
        print("ERROR: 'requests' package is required. Install with: pip install requests", file=sys.stderr)
        sys.exit(1)

    headers = {
        "User-Agent": "CRO-AEO-Snapshot-Bot/1.0 (SEO auditing tool)",
        "Accept": "text/html,application/xhtml+xml",
    }
    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.text


def _extract_seo_elements(html: str, url: str) -> dict:
    """Parse HTML and extract key SEO elements."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        print("ERROR: 'beautifulsoup4' package is required. Install with: pip install beautifulsoup4", file=sys.stderr)
        sys.exit(1)

    soup = BeautifulSoup(html, "html.parser")

    # Title
    title_tag = soup.find("title")
    title = title_tag.get_text(strip=True) if title_tag else ""

    # Meta description
    meta_desc_tag = soup.find("meta", attrs={"name": "description"})
    meta_description = meta_desc_tag.get("content", "") if meta_desc_tag else ""

    # H1
    h1_tags = soup.find_all("h1")
    h1_texts = [h1.get_text(strip=True) for h1 in h1_tags]

    # Schema / JSON-LD
    schema_scripts = soup.find_all("script", attrs={"type": "application/ld+json"})
    schemas = []
    for script in schema_scripts:
        try:
            schema_data = json.loads(script.string or "")
            schemas.append(schema_data)
        except (json.JSONDecodeError, TypeError):
            continue

    # Canonical
    canonical_tag = soup.find("link", attrs={"rel": "canonical"})
    canonical = canonical_tag.get("href", "") if canonical_tag else ""

    # Word count (visible body text)
    body = soup.find("body")
    body_text = body.get_text(separator=" ", strip=True) if body else ""
    word_count = len(body_text.split())

    # Meta robots
    robots_tag = soup.find("meta", attrs={"name": "robots"})
    robots = robots_tag.get("content", "") if robots_tag else ""

    # Open Graph title and description
    og_title_tag = soup.find("meta", attrs={"property": "og:title"})
    og_title = og_title_tag.get("content", "") if og_title_tag else ""
    og_desc_tag = soup.find("meta", attrs={"property": "og:description"})
    og_description = og_desc_tag.get("content", "") if og_desc_tag else ""

    return {
        "url": url,
        "title": title,
        "meta_description": meta_description,
        "h1": h1_texts,
        "schema_markup": schemas,
        "canonical": canonical,
        "word_count": word_count,
        "robots": robots,
        "og_title": og_title,
        "og_description": og_description,
    }


def snapshot_url(url: str, today_str: str) -> dict | None:
    """Fetch a URL and return the snapshot dict, or None on failure."""
    slug = _url_to_slug(url)
    print(f"  Fetching: {url}")
    try:
        html = _fetch_page(url)
    except Exception as exc:
        print(f"  ERROR fetching {url}: {exc}")
        return None

    elements = _extract_seo_elements(html, url)
    elements["snapshot_date"] = today_str
    elements["url_slug"] = slug

    # Save individual snapshot
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"page-snapshot-{slug}-{today_str}.json"
    output_path = SNAPSHOTS_DIR / filename
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(elements, fh, indent=2)
    print(f"  Saved snapshot: {output_path}")

    return elements


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture page snapshots for active experiments.")
    parser.add_argument("--experiment-id", type=str, default=None, help="Snapshot a specific experiment only.")
    parser.add_argument("--url", type=str, default=None, help="Snapshot a single URL directly.")
    parser.add_argument("--all", action="store_true", help="Snapshot all active experiments.")
    args = parser.parse_args()

    try:
        _ = load_config()
    except Exception as exc:
        print(f"ERROR: Could not load site config: {exc}", file=sys.stderr)
        sys.exit(1)

    today_str = date.today().isoformat()

    # Single URL mode
    if args.url:
        result = snapshot_url(args.url, today_str)
        if result is None:
            sys.exit(1)
        print("Done. Snapshot captured successfully.")
        return

    # Load active experiments
    if not ACTIVE_EXPERIMENTS_FILE.is_file():
        print(f"ERROR: Active experiments file not found: {ACTIVE_EXPERIMENTS_FILE}", file=sys.stderr)
        print("Run deploy-metafields.py first to create experiments.", file=sys.stderr)
        sys.exit(1)

    with open(ACTIVE_EXPERIMENTS_FILE, "r", encoding="utf-8") as fh:
        experiments = json.load(fh)

    if args.experiment_id:
        experiments = [e for e in experiments if e.get("experiment_id") == args.experiment_id]
        if not experiments:
            print(f"ERROR: No experiment found with id '{args.experiment_id}'", file=sys.stderr)
            sys.exit(1)

    urls_seen: set[str] = set()
    snapshots: list[dict] = []

    print(f"Processing {len(experiments)} experiment(s)...")
    for exp in experiments:
        url = exp.get("url", "")
        if not url or url in urls_seen:
            continue
        urls_seen.add(url)

        result = snapshot_url(url, today_str)
        if result:
            result["experiment_id"] = exp.get("experiment_id", "")
            snapshots.append(result)

    # Save summary manifest
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = SNAPSHOTS_DIR / f"snapshot-run-{today_str}.json"
    with open(summary_path, "w", encoding="utf-8") as fh:
        json.dump(snapshots, fh, indent=2)

    print(f"\nDone. Captured {len(snapshots)} snapshot(s) from {len(urls_seen)} unique URL(s).")
    print(f"Summary saved to {summary_path}")


if __name__ == "__main__":
    main()
