"""Create a new page via the platform adapter.

Reads a content brief JSON file and uses the configured platform adapter
to create the page in draft status.  For Shopify this creates an article
or page via the Admin API.  A deployment record is saved to
data/deployments/.

Usage::

    python -m scripts.create-page --brief-file data/decisions/content-briefs-2025-01-15.json [--brief-id ID] [--publish]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from scripts.lib.config import load_config
from scripts.platforms import get_adapter

REPO_ROOT = Path(__file__).resolve().parent.parent
DEPLOYMENTS_DIR = REPO_ROOT / "data" / "deployments"


def _load_briefs(brief_file: Path) -> list[dict]:
    """Load briefs from a content brief file."""
    with open(brief_file, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    # Support both top-level list and nested {"briefs": [...]} formats
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and "briefs" in data:
        return data["briefs"]
    # Single brief object
    return [data]


def _brief_to_html(brief: dict) -> str:
    """Generate placeholder HTML body from a content brief's outline."""
    sections = brief.get("outline", [])
    title = brief.get("suggested_title", "Untitled")

    html_parts = [f"<h1>{title}</h1>"]
    for section in sections:
        section_name = section.get("section", "") if isinstance(section, dict) else str(section)
        notes = section.get("notes", "") if isinstance(section, dict) else ""
        html_parts.append(f"<h2>{section_name}</h2>")
        if notes:
            html_parts.append(f"<p>{notes}</p>")
        else:
            html_parts.append(f"<!-- TODO: Write content for {section_name} -->")
            html_parts.append(f"<p>[Content for {section_name} goes here]</p>")

    return "\n".join(html_parts)


def _build_meta(brief: dict) -> dict:
    """Build metadata dict from a brief for the platform adapter."""
    meta = {
        "meta_title": brief.get("suggested_title", ""),
        "meta_description": brief.get("meta_description_guidance", ""),
        "published": False,  # Always create as draft
    }

    target_keyword = brief.get("target_keyword", "")
    if target_keyword:
        meta["tags"] = [target_keyword]

    content_type = brief.get("content_type", "page")
    meta["content_type"] = content_type

    target_url = brief.get("target_url", "")
    if target_url:
        meta["handle"] = target_url.strip("/").split("/")[-1] if "/" in target_url else target_url

    return meta


def create_single_page(adapter, brief: dict, publish: bool = False) -> dict:
    """Create a single page from a brief and return a deployment record."""
    title = brief.get("suggested_title", "Untitled Page")
    body_html = _brief_to_html(brief)
    meta = _build_meta(brief)

    if publish:
        meta["published"] = True

    print(f"  Creating page: \"{title}\" (type: {brief.get('content_type', 'page')})")

    try:
        result = adapter.create_page(title=title, body_html=body_html, meta=meta)
        page_id = result.get("id", result.get("page_id", "unknown"))
        print(f"  Created page with ID: {page_id}")

        # Set SEO metafields if we have them
        if brief.get("target_keyword"):
            try:
                adapter.set_metafield(
                    "page", str(page_id), "seo", "target_keyword",
                    brief["target_keyword"],
                )
            except Exception:
                pass  # Non-critical

        record = {
            "action": "create_page",
            "brief_id": brief.get("brief_id", ""),
            "page_id": str(page_id),
            "title": title,
            "content_type": brief.get("content_type", "page"),
            "target_keyword": brief.get("target_keyword", ""),
            "status": "draft" if not publish else "published",
            "deployed_at": date.today().isoformat(),
            "platform_response": result,
        }
        return record

    except Exception as exc:
        print(f"  ERROR creating page \"{title}\": {exc}")
        return {
            "action": "create_page",
            "brief_id": brief.get("brief_id", ""),
            "title": title,
            "status": "error",
            "error": str(exc),
            "deployed_at": date.today().isoformat(),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a new page via the platform adapter from a content brief.")
    parser.add_argument("--brief-file", type=str, required=True, help="Path to the content brief JSON file.")
    parser.add_argument("--brief-id", type=str, default=None, help="Deploy only the brief with this ID.")
    parser.add_argument("--publish", action="store_true", help="Publish the page immediately instead of as draft.")
    args = parser.parse_args()

    try:
        config = load_config()
    except Exception as exc:
        print(f"ERROR: Could not load site config: {exc}", file=sys.stderr)
        sys.exit(1)

    brief_path = Path(args.brief_file)
    if not brief_path.is_file():
        print(f"ERROR: Brief file not found: {brief_path}", file=sys.stderr)
        sys.exit(1)

    try:
        briefs = _load_briefs(brief_path)
    except Exception as exc:
        print(f"ERROR: Could not load briefs: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.brief_id:
        briefs = [b for b in briefs if b.get("brief_id") == args.brief_id]
        if not briefs:
            print(f"ERROR: No brief found with id '{args.brief_id}'", file=sys.stderr)
            sys.exit(1)

    # Filter to only actionable briefs (new_page type, pending status)
    actionable = [b for b in briefs if b.get("status", "pending") in ("pending", "ready")]
    print(f"Found {len(actionable)} actionable brief(s) out of {len(briefs)} total.")

    if not actionable:
        print("No actionable briefs. Exiting.")
        return

    adapter = get_adapter(config)
    records: list[dict] = []

    for brief in actionable:
        record = create_single_page(adapter, brief, publish=args.publish)
        records.append(record)

    # Save deployment records
    DEPLOYMENTS_DIR.mkdir(parents=True, exist_ok=True)
    today_str = date.today().isoformat()
    output_path = DEPLOYMENTS_DIR / f"page-creation-{today_str}.json"

    output = {
        "created_at": today_str,
        "source_brief": str(brief_path.name),
        "total_pages": len(records),
        "records": records,
    }

    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(output, fh, indent=2)

    created = sum(1 for r in records if r.get("status") in ("draft", "published"))
    errors = sum(1 for r in records if r.get("status") == "error")
    print(f"\nDone. Created: {created}, Errors: {errors}")
    print(f"Deployment records saved to {output_path}")


if __name__ == "__main__":
    main()
