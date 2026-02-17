"""Update structured data (JSON-LD) on pages via platform adapter.

Reads the latest weekly plan for ``schema_update`` actions and generates
appropriate JSON-LD schema markup (Product, FAQPage, HowTo,
BreadcrumbList, etc.).  Uses the platform adapter to inject or update
the schema on each target page.

Usage::

    python -m scripts.update-schema [--plan-file PATH] [--dry-run]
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
DECISIONS_DIR = REPO_ROOT / "data" / "decisions"
DEPLOYMENTS_DIR = REPO_ROOT / "data" / "deployments"


def _find_latest_plan() -> Path:
    """Return the most recently modified weekly-plan JSON."""
    plans = sorted(DECISIONS_DIR.glob("weekly-plan*.json"), key=lambda p: p.stat().st_mtime)
    if not plans:
        raise FileNotFoundError("No weekly-plan files found in data/decisions/")
    return plans[-1]


def _build_product_schema(action: dict, config: dict) -> dict:
    """Build a Product JSON-LD schema from action data."""
    domain = config.get("domain", "")
    return {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": action.get("product_name", action.get("title", "")),
        "description": action.get("description", ""),
        "url": action.get("url", ""),
        "brand": {
            "@type": "Brand",
            "name": config.get("site_name", ""),
        },
        "offers": {
            "@type": "Offer",
            "url": action.get("url", ""),
            "priceCurrency": action.get("currency", "USD"),
            "price": action.get("price", ""),
            "availability": "https://schema.org/InStock",
        },
    }


def _build_faq_schema(action: dict) -> dict:
    """Build a FAQPage JSON-LD schema from action data."""
    faqs = action.get("faqs", [])
    main_entity = []
    for faq in faqs:
        main_entity.append({
            "@type": "Question",
            "name": faq.get("question", ""),
            "acceptedAnswer": {
                "@type": "Answer",
                "text": faq.get("answer", ""),
            },
        })
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": main_entity,
    }


def _build_howto_schema(action: dict) -> dict:
    """Build a HowTo JSON-LD schema from action data."""
    steps = action.get("steps", [])
    how_to_steps = []
    for i, step in enumerate(steps, 1):
        step_text = step.get("text", step) if isinstance(step, dict) else str(step)
        how_to_steps.append({
            "@type": "HowToStep",
            "position": i,
            "text": step_text,
        })
    return {
        "@context": "https://schema.org",
        "@type": "HowTo",
        "name": action.get("title", ""),
        "description": action.get("description", ""),
        "step": how_to_steps,
    }


def _build_breadcrumb_schema(action: dict, config: dict) -> dict:
    """Build a BreadcrumbList JSON-LD schema from action data."""
    domain = config.get("domain", "")
    breadcrumbs = action.get("breadcrumbs", [])
    items = []
    for i, crumb in enumerate(breadcrumbs, 1):
        name = crumb.get("name", crumb) if isinstance(crumb, dict) else str(crumb)
        url = crumb.get("url", f"https://{domain}/") if isinstance(crumb, dict) else f"https://{domain}/"
        items.append({
            "@type": "ListItem",
            "position": i,
            "name": name,
            "item": url,
        })
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": items,
    }


SCHEMA_BUILDERS = {
    "Product": _build_product_schema,
    "FAQPage": _build_faq_schema,
    "HowTo": _build_howto_schema,
    "BreadcrumbList": _build_breadcrumb_schema,
}


def build_schema(action: dict, config: dict) -> dict:
    """Build the appropriate JSON-LD schema based on the action's schema_type."""
    schema_type = action.get("schema_type", "")

    # If the action already contains a fully formed schema, use it directly
    if action.get("schema") and isinstance(action["schema"], dict):
        return action["schema"]

    builder = SCHEMA_BUILDERS.get(schema_type)
    if builder is None:
        print(f"  WARNING: Unknown schema_type '{schema_type}', using raw schema data.")
        return action.get("schema_data", {})

    # Product and BreadcrumbList builders need config
    if schema_type in ("Product", "BreadcrumbList"):
        return builder(action, config)
    return builder(action)


def deploy_schema(adapter, action: dict, schema: dict, dry_run: bool = False) -> dict:
    """Push schema to the platform and return a deployment record."""
    page_id = action.get("page_id", "")
    url = action.get("url", "")

    print(f"  Deploying {schema.get('@type', 'unknown')} schema to page {page_id}")

    record = {
        "page_id": page_id,
        "url": url,
        "schema_type": schema.get("@type", "unknown"),
        "schema": schema,
        "deployed_at": date.today().isoformat(),
    }

    if dry_run:
        record["status"] = "dry_run"
        print(f"    [DRY RUN] Would deploy schema to {page_id}")
        return record

    try:
        # Capture existing schema for the record
        existing = adapter.get_schema(page_id)
        record["previous_schema"] = existing

        result = adapter.update_schema(page_id, schema)
        record["status"] = "deployed"
        record["platform_response"] = result
        print(f"    Deployed successfully.")
    except Exception as exc:
        record["status"] = "error"
        record["error"] = str(exc)
        print(f"    ERROR: {exc}")

    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Update JSON-LD structured data on pages.")
    parser.add_argument("--plan-file", type=str, default=None, help="Path to a specific weekly-plan JSON.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without deploying.")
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

    actions = [a for a in plan.get("actions", []) if a.get("type") == "schema_update"]
    print(f"Found {len(actions)} schema_update action(s).")

    if not actions:
        print("No schema updates to deploy. Exiting.")
        return

    adapter = get_adapter(config)
    records: list[dict] = []

    for action in actions:
        schema = build_schema(action, config)
        if not schema:
            print(f"  Skipping action for page {action.get('page_id', '?')}: could not build schema.")
            continue
        record = deploy_schema(adapter, action, schema, dry_run=args.dry_run)
        records.append(record)

    # Save deployment records
    DEPLOYMENTS_DIR.mkdir(parents=True, exist_ok=True)
    today_str = date.today().isoformat()
    output_path = DEPLOYMENTS_DIR / f"schema-{today_str}.json"

    output = {
        "deployed_at": today_str,
        "source_plan": str(plan_path.name),
        "total_updates": len(records),
        "records": records,
    }

    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(output, fh, indent=2)

    deployed = sum(1 for r in records if r.get("status") == "deployed")
    errors = sum(1 for r in records if r.get("status") == "error")
    print(f"\nDone. Deployed: {deployed}, Errors: {errors}, Dry-run: {len(records) - deployed - errors}")
    print(f"Records saved to {output_path}")


if __name__ == "__main__":
    main()
