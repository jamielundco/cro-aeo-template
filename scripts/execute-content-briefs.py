"""Execute content creation from decision engine output.

Reads the latest weekly plan and generates structured content briefs for
actions of type ``new_page`` and ``content_refresh``.  Briefs include
target keyword, content type, suggested title, outline, and word count
target.  Actual content generation is manual or via a separate AI tool;
this script only produces the briefs.

Usage::

    python -m scripts.execute-content-briefs [--plan-file PATH] [--template-file PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from scripts.lib.config import load_config

REPO_ROOT = Path(__file__).resolve().parent.parent
DECISIONS_DIR = REPO_ROOT / "data" / "decisions"
TEMPLATES_PATH = REPO_ROOT / "config" / "content-templates.json"

BRIEF_ACTION_TYPES = {"new_page", "content_refresh"}

# Fallback templates when content-templates.json is not available
DEFAULT_TEMPLATES = {
    "blog_post": {
        "content_type": "blog_post",
        "default_word_count": 1500,
        "outline_sections": [
            "Introduction",
            "Key Points",
            "Detailed Analysis",
            "Practical Tips",
            "Conclusion",
        ],
    },
    "product_page": {
        "content_type": "product_page",
        "default_word_count": 800,
        "outline_sections": [
            "Product Overview",
            "Key Features",
            "Benefits",
            "Specifications",
            "FAQ",
        ],
    },
    "landing_page": {
        "content_type": "landing_page",
        "default_word_count": 1200,
        "outline_sections": [
            "Hero / Value Proposition",
            "Problem Statement",
            "Solution Overview",
            "Social Proof",
            "Call to Action",
        ],
    },
    "guide": {
        "content_type": "guide",
        "default_word_count": 2500,
        "outline_sections": [
            "Introduction",
            "Prerequisites",
            "Step-by-Step Instructions",
            "Advanced Tips",
            "Troubleshooting",
            "Summary",
        ],
    },
    "faq_page": {
        "content_type": "faq_page",
        "default_word_count": 1000,
        "outline_sections": [
            "Overview",
            "Frequently Asked Questions",
            "Related Resources",
        ],
    },
}


def _find_latest_plan() -> Path:
    """Return the most recently modified weekly-plan JSON."""
    plans = sorted(DECISIONS_DIR.glob("weekly-plan*.json"), key=lambda p: p.stat().st_mtime)
    if not plans:
        raise FileNotFoundError("No weekly-plan files found in data/decisions/")
    return plans[-1]


def _load_templates(template_path: Path) -> dict:
    """Load content templates, falling back to defaults."""
    if template_path.is_file():
        try:
            with open(template_path, "r", encoding="utf-8") as fh:
                templates = json.load(fh)
            print(f"Loaded templates from {template_path}")
            return templates
        except (json.JSONDecodeError, IOError) as exc:
            print(f"WARNING: Could not load templates ({exc}), using defaults.")
    else:
        print(f"Templates file not found at {template_path}, using defaults.")
    return DEFAULT_TEMPLATES


def _build_brief(action: dict, templates: dict, config: dict) -> dict:
    """Transform a plan action into a structured content brief."""
    content_type = action.get("content_type", "blog_post")
    template = templates.get(content_type, templates.get("blog_post", DEFAULT_TEMPLATES["blog_post"]))

    target_keyword = action.get("keyword", action.get("target_keyword", ""))
    current_url = action.get("url", "")
    action_type = action.get("type", "new_page")

    # Build suggested title from keyword
    suggested_title = action.get("suggested_title", "")
    if not suggested_title and target_keyword:
        suggested_title = target_keyword.title()

    # Word count: prefer action-level override, then template default
    word_count_target = action.get("word_count", template.get("default_word_count", 1500))

    # Build outline from template sections, enriched with action notes
    outline_sections = list(template.get("outline_sections", []))
    action_notes = action.get("notes", [])
    if isinstance(action_notes, str):
        action_notes = [action_notes]

    outline = []
    for section in outline_sections:
        outline.append({"section": section, "notes": "", "estimated_words": word_count_target // len(outline_sections)})

    # Compile the brief
    brief = {
        "brief_id": f"{action_type}-{target_keyword.lower().replace(' ', '-')[:40]}",
        "action_type": action_type,
        "target_keyword": target_keyword,
        "secondary_keywords": action.get("secondary_keywords", []),
        "content_type": content_type,
        "suggested_title": suggested_title,
        "meta_description_guidance": action.get("meta_description", ""),
        "outline": outline,
        "word_count_target": word_count_target,
        "current_url": current_url,
        "target_url": action.get("target_url", ""),
        "priority": action.get("priority", "medium"),
        "notes": action_notes,
        "domain": config.get("domain", ""),
        "platform": config.get("platform", ""),
        "status": "pending",
    }
    return brief


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate content briefs from the weekly decision plan.")
    parser.add_argument("--plan-file", type=str, default=None, help="Path to a specific weekly-plan JSON.")
    parser.add_argument("--template-file", type=str, default=None, help="Path to content-templates.json.")
    parser.add_argument("--content-type", type=str, default=None, help="Only generate briefs for this content type.")
    args = parser.parse_args()

    try:
        config = load_config()
    except Exception as exc:
        print(f"ERROR: Could not load site config: {exc}", file=sys.stderr)
        sys.exit(1)

    try:
        plan_path = Path(args.plan_file) if args.plan_file else _find_latest_plan()
        print(f"Reading plan: {plan_path}")
        with open(plan_path, "r", encoding="utf-8") as fh:
            plan = json.load(fh)
    except Exception as exc:
        print(f"ERROR: Could not load weekly plan: {exc}", file=sys.stderr)
        sys.exit(1)

    template_path = Path(args.template_file) if args.template_file else TEMPLATES_PATH
    templates = _load_templates(template_path)

    actions = [a for a in plan.get("actions", []) if a.get("type") in BRIEF_ACTION_TYPES]
    if args.content_type:
        actions = [a for a in actions if a.get("content_type") == args.content_type]

    print(f"Found {len(actions)} content action(s) to brief.")

    if not actions:
        print("No content actions found. Exiting.")
        return

    briefs: list[dict] = []
    for action in actions:
        brief = _build_brief(action, templates, config)
        briefs.append(brief)
        print(f"  Brief: [{brief['action_type']}] {brief['target_keyword']} ({brief['content_type']}, {brief['word_count_target']} words)")

    # Save briefs
    today_str = date.today().isoformat()
    DECISIONS_DIR.mkdir(parents=True, exist_ok=True)
    output_path = DECISIONS_DIR / f"content-briefs-{today_str}.json"

    output = {
        "generated_at": today_str,
        "source_plan": str(plan_path.name),
        "total_briefs": len(briefs),
        "briefs": briefs,
    }

    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(output, fh, indent=2)

    print(f"\nSaved {len(briefs)} content brief(s) to {output_path}")
    print("NOTE: Actual content generation is manual or via a separate AI tool.")


if __name__ == "__main__":
    main()
