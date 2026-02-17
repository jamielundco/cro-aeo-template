"""Deploy CRO changes via platform adapter.

Reads the latest weekly plan from data/decisions/, filters for actionable
CRO changes (meta_rewrite, schema_update, cro_adjustment), and deploys
them through the configured platform adapter.  Each deployment is tracked
as an experiment with before/after snapshots.

Usage::

    python -m scripts.deploy-metafields [--plan-file PATH] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import date
from pathlib import Path

from scripts.lib.config import load_config
from scripts.platforms import get_adapter

REPO_ROOT = Path(__file__).resolve().parent.parent
DECISIONS_DIR = REPO_ROOT / "data" / "decisions"
EXPERIMENTS_DIR = REPO_ROOT / "data" / "experiments"
ACTIVE_EXPERIMENTS_FILE = EXPERIMENTS_DIR / "active-experiments.json"

DEPLOYABLE_TYPES = {"meta_rewrite", "schema_update", "cro_adjustment"}


def _find_latest_plan() -> Path:
    """Return the most recently modified weekly-plan JSON in decisions/."""
    plans = sorted(DECISIONS_DIR.glob("weekly-plan*.json"), key=lambda p: p.stat().st_mtime)
    if not plans:
        raise FileNotFoundError("No weekly-plan files found in data/decisions/")
    return plans[-1]


def _load_active_experiments() -> list[dict]:
    """Load the active-experiments manifest, creating it if absent."""
    if ACTIVE_EXPERIMENTS_FILE.is_file():
        with open(ACTIVE_EXPERIMENTS_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return []


def _save_active_experiments(experiments: list[dict]) -> None:
    """Persist the active-experiments manifest."""
    EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(ACTIVE_EXPERIMENTS_FILE, "w", encoding="utf-8") as fh:
        json.dump(experiments, fh, indent=2)
    print(f"  Updated {ACTIVE_EXPERIMENTS_FILE}")


def _take_before_snapshot(adapter, action: dict) -> dict:
    """Capture the current state of a page before deployment."""
    page_id = action.get("page_id", "")
    if not page_id:
        return {}
    try:
        return adapter.snapshot_page(page_id)
    except Exception as exc:
        print(f"  WARNING: Could not snapshot page {page_id}: {exc}")
        return {}


def deploy_action(adapter, action: dict, dry_run: bool = False) -> dict:
    """Deploy a single CRO action and return an experiment record."""
    experiment_id = str(uuid.uuid4())[:8]
    action_type = action.get("type", "unknown")
    page_id = action.get("page_id", "")
    today = date.today().isoformat()

    print(f"  [{experiment_id}] Deploying {action_type} on page {page_id}")

    before_snapshot = _take_before_snapshot(adapter, action)

    result = {"status": "skipped", "detail": "dry run"}
    if not dry_run:
        try:
            if action_type == "meta_rewrite":
                new_title = action.get("new_title", "")
                new_desc = action.get("new_description", "")
                result = adapter.update_meta(page_id, new_title, new_desc)
                # Also push as metafields for Shopify themes that read from them
                adapter.set_metafield("page", page_id, "seo", "title_tag", new_title)
                adapter.set_metafield("page", page_id, "seo", "description_tag", new_desc)
                result["status"] = "deployed"

            elif action_type == "schema_update":
                schema_data = action.get("schema", {})
                result = adapter.update_schema(page_id, schema_data)
                adapter.set_metafield(
                    "page", page_id, "seo", "custom_schema",
                    json.dumps(schema_data),
                )
                result["status"] = "deployed"

            elif action_type == "cro_adjustment":
                updates = action.get("updates", {})
                result = adapter.update_page(page_id, updates)
                result["status"] = "deployed"

        except Exception as exc:
            result = {"status": "error", "detail": str(exc)}
            print(f"  ERROR deploying {experiment_id}: {exc}")

    after_snapshot = _take_before_snapshot(adapter, action) if not dry_run else {}

    record = {
        "experiment_id": experiment_id,
        "action_type": action_type,
        "page_id": page_id,
        "deployed_at": today,
        "before_snapshot": before_snapshot,
        "after_snapshot": after_snapshot,
        "action_payload": action,
        "result": result,
    }
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy CRO metafield changes via platform adapter.")
    parser.add_argument("--plan-file", type=str, default=None, help="Path to a specific weekly-plan JSON.")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be deployed without making changes.")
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

    actions = [a for a in plan.get("actions", []) if a.get("type") in DEPLOYABLE_TYPES]
    print(f"Found {len(actions)} deployable actions out of {len(plan.get('actions', []))} total.")

    if not actions:
        print("Nothing to deploy. Exiting.")
        return

    adapter = get_adapter(config)
    active_experiments = _load_active_experiments()
    new_records: list[dict] = []

    for action in actions:
        record = deploy_action(adapter, action, dry_run=args.dry_run)
        new_records.append(record)
        if record["result"].get("status") == "deployed":
            active_experiments.append({
                "experiment_id": record["experiment_id"],
                "page_id": record["page_id"],
                "action_type": record["action_type"],
                "deployed_at": record["deployed_at"],
                "url": action.get("url", ""),
            })

    # Save individual experiment records
    EXPERIMENTS_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    output_path = EXPERIMENTS_DIR / f"deploy-run-{today}.json"
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(new_records, fh, indent=2)
    print(f"Saved {len(new_records)} experiment records to {output_path}")

    _save_active_experiments(active_experiments)

    deployed = sum(1 for r in new_records if r["result"].get("status") == "deployed")
    errors = sum(1 for r in new_records if r["result"].get("status") == "error")
    print(f"Done. Deployed: {deployed}, Errors: {errors}, Skipped: {len(new_records) - deployed - errors}")


if __name__ == "__main__":
    main()
