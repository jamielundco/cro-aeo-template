"""Update the llms.txt file for AI crawlers.

Reads the current site structure from the latest snapshots and site
configuration, then generates an updated ``llms.txt`` that describes
the site, its key pages, and product categories.  The file is written
to the repository root as a deployment template.

Usage::

    python -m scripts.update-llms-txt [--snapshot-dir PATH] [--output PATH]

See https://llmstxt.org/ for the llms.txt specification.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from scripts.lib.config import load_config

REPO_ROOT = Path(__file__).resolve().parent.parent
SNAPSHOTS_DIR = REPO_ROOT / "data" / "snapshots" / "content"
DEPLOYMENTS_DIR = REPO_ROOT / "data" / "deployments"
DEFAULT_OUTPUT = REPO_ROOT / "llms.txt"


def _load_snapshots(snapshots_dir: Path) -> list[dict]:
    """Load all page snapshots from the content snapshots directory."""
    snapshot_files = sorted(snapshots_dir.glob("page-snapshot-*.json"), key=lambda p: p.stat().st_mtime)
    snapshots = []
    for sf in snapshot_files:
        try:
            with open(sf, "r", encoding="utf-8") as fh:
                snapshots.append(json.load(fh))
        except (json.JSONDecodeError, IOError):
            continue
    return snapshots


def _categorize_pages(snapshots: list[dict], domain: str) -> dict[str, list[dict]]:
    """Group pages by category based on URL path structure."""
    categories: dict[str, list[dict]] = {
        "Main Pages": [],
        "Products": [],
        "Collections": [],
        "Blog": [],
        "Guides": [],
        "Other": [],
    }

    for snapshot in snapshots:
        url = snapshot.get("url", "")
        parsed = urlparse(url)
        path = parsed.path.lower().strip("/")

        page_entry = {
            "title": snapshot.get("title", "Untitled"),
            "url": url,
            "description": snapshot.get("meta_description", ""),
            "word_count": snapshot.get("word_count", 0),
        }

        if not path or path in ("", "index", "index.html"):
            categories["Main Pages"].append(page_entry)
        elif path.startswith("products/") or path.startswith("product/"):
            categories["Products"].append(page_entry)
        elif path.startswith("collections/") or path.startswith("collection/") or path.startswith("category/"):
            categories["Collections"].append(page_entry)
        elif path.startswith("blog/") or path.startswith("blogs/") or path.startswith("articles/"):
            categories["Blog"].append(page_entry)
        elif path.startswith("guide") or path.startswith("how-to") or path.startswith("learn"):
            categories["Guides"].append(page_entry)
        elif path in ("about", "about-us", "contact", "faq", "shipping", "returns", "privacy-policy", "terms"):
            categories["Main Pages"].append(page_entry)
        else:
            categories["Other"].append(page_entry)

    # Remove empty categories
    return {k: v for k, v in categories.items() if v}


def _generate_llms_txt(config: dict, categories: dict[str, list[dict]]) -> str:
    """Generate the llms.txt content following the specification."""
    site_name = config.get("site_name", "Site")
    domain = config.get("domain", "")
    today_str = date.today().isoformat()

    lines = []

    # Header section
    lines.append(f"# {site_name}")
    lines.append("")
    lines.append(f"> {site_name} is located at https://{domain}/.")

    # Site description from config
    site_description = config.get("description", "")
    if site_description:
        lines.append(f"> {site_description}")
    lines.append("")

    # Key information
    lines.append("## Site Information")
    lines.append("")
    lines.append(f"- **Domain**: https://{domain}/")
    lines.append(f"- **Platform**: {config.get('platform', 'unknown').title()}")
    lines.append(f"- **Last updated**: {today_str}")
    lines.append("")

    # Page sections by category
    for category_name, pages in categories.items():
        lines.append(f"## {category_name}")
        lines.append("")

        # Sort by word count descending (meatier pages first)
        sorted_pages = sorted(pages, key=lambda p: p.get("word_count", 0), reverse=True)

        for page in sorted_pages:
            title = page.get("title", "Untitled").strip()
            url = page.get("url", "")
            desc = page.get("description", "").strip()

            if title and url:
                if desc:
                    lines.append(f"- [{title}]({url}): {desc}")
                else:
                    lines.append(f"- [{title}]({url})")

        lines.append("")

    # Optional section for AI-specific guidance
    aeo_config = config.get("aeo", {})
    if aeo_config:
        lines.append("## AI & Search Guidance")
        lines.append("")
        preferred_name = aeo_config.get("preferred_name", site_name)
        lines.append(f"- Preferred brand name: {preferred_name}")
        key_topics = aeo_config.get("key_topics", [])
        if key_topics:
            lines.append(f"- Key topics: {', '.join(key_topics)}")
        lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate an updated llms.txt for AI crawlers.")
    parser.add_argument("--snapshot-dir", type=str, default=None, help="Path to the snapshots directory.")
    parser.add_argument("--output", type=str, default=None, help="Output path for llms.txt (default: repo root).")
    args = parser.parse_args()

    try:
        config = load_config()
    except Exception as exc:
        print(f"ERROR: Could not load site config: {exc}", file=sys.stderr)
        sys.exit(1)

    domain = config.get("domain", "")
    snap_dir = Path(args.snapshot_dir) if args.snapshot_dir else SNAPSHOTS_DIR

    snapshots = _load_snapshots(snap_dir)
    print(f"Loaded {len(snapshots)} page snapshot(s).")

    if not snapshots:
        print("WARNING: No snapshots found. Generating minimal llms.txt from config only.")

    categories = _categorize_pages(snapshots, domain)
    total_pages = sum(len(pages) for pages in categories.values())
    print(f"Categorized {total_pages} page(s) into {len(categories)} section(s).")

    llms_txt_content = _generate_llms_txt(config, categories)

    # Write llms.txt to output location
    output_path = Path(args.output) if args.output else DEFAULT_OUTPUT
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(llms_txt_content)
    print(f"Written llms.txt to {output_path} ({len(llms_txt_content)} characters)")

    # Save deployment record
    DEPLOYMENTS_DIR.mkdir(parents=True, exist_ok=True)
    today_str = date.today().isoformat()
    record_path = DEPLOYMENTS_DIR / f"llms-txt-{today_str}.json"

    record = {
        "updated_at": today_str,
        "output_path": str(output_path),
        "domain": domain,
        "pages_included": total_pages,
        "categories": {k: len(v) for k, v in categories.items()},
        "content_length": len(llms_txt_content),
        "snapshot_count": len(snapshots),
    }

    with open(record_path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2)
    print(f"Deployment record saved to {record_path}")

    print(f"\nDone. llms.txt updated with {total_pages} pages across {len(categories)} categories.")


if __name__ == "__main__":
    main()
