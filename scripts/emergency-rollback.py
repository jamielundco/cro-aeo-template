#!/usr/bin/env python3
"""Manual emergency rollback for CRO experiments.

Provides targeted rollback capabilities when immediate intervention is needed:
  --experiment-id : Roll back a specific experiment by ID
  --url           : Find and roll back all changes to a specific URL
  --since         : Roll back all changes made since a given date

Uses the platform adapter to restore content from pre-experiment snapshots.

Output: data/rollbacks/emergency-{date}.json
"""

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


def load_active_experiments() -> list[dict]:
    """Load active experiments list."""
    path = PROJECT_ROOT / "data" / "experiments" / "active-experiments.json"
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else data.get("experiments", [])


def find_snapshots_for_page(page_path: str) -> list[dict]:
    """Find all snapshots associated with a page path."""
    snap_dir = PROJECT_ROOT / "data" / "snapshots"
    if not snap_dir.exists():
        return []
    results = []
    for snap_file in sorted(snap_dir.glob("snapshot-*.json"), reverse=True):
        try:
            with open(snap_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("page_path") == page_path or data.get("url") == page_path:
                data["_snapshot_file"] = str(snap_file)
                results.append(data)
        except (json.JSONDecodeError, KeyError):
            continue
    return results


def find_snapshot_for_experiment(experiment_id: str) -> dict | None:
    """Find the snapshot for a specific experiment."""
    snap_dir = PROJECT_ROOT / "data" / "snapshots"
    if not snap_dir.exists():
        return None
    specific = snap_dir / f"snapshot-{experiment_id}.json"
    if specific.exists():
        with open(specific, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def restore_from_snapshot(adapter, snapshot: dict, page_path: str) -> dict:
    """Restore a page to its snapshot content using the platform adapter."""
    content = snapshot.get("content", snapshot.get("html", snapshot.get("body", "")))
    if not content:
        return {"page_path": page_path, "status": "failed", "reason": "empty_snapshot"}
    try:
        result = adapter.update_page(page_path, content)
        return {
            "page_path": page_path,
            "status": "restored",
            "snapshot_id": snapshot.get("snapshot_id", "unknown"),
            "platform_response": str(result)[:300],
        }
    except Exception as e:
        return {"page_path": page_path, "status": "failed", "error": str(e)}


def rollback_by_experiment_id(adapter, experiment_id: str, experiments: list[dict]) -> list[dict]:
    """Roll back a specific experiment by its ID."""
    results = []
    experiment = next((e for e in experiments if e.get("experiment_id") == experiment_id), None)
    if not experiment:
        print(f"  WARNING: Experiment '{experiment_id}' not found in active experiments.")
        print(f"  Attempting rollback from snapshot only...")

    snapshot = find_snapshot_for_experiment(experiment_id)
    page_path = experiment.get("page_path", "") if experiment else ""

    if not snapshot and page_path:
        snapshots = find_snapshots_for_page(page_path)
        snapshot = snapshots[0] if snapshots else None

    if not snapshot:
        results.append({
            "experiment_id": experiment_id,
            "status": "failed",
            "reason": "no_snapshot_found",
        })
        return results

    if not page_path:
        page_path = snapshot.get("page_path", snapshot.get("url", ""))

    print(f"  Restoring {page_path} from snapshot...")
    result = restore_from_snapshot(adapter, snapshot, page_path)
    result["experiment_id"] = experiment_id
    results.append(result)
    return results


def rollback_by_url(adapter, url: str, experiments: list[dict]) -> list[dict]:
    """Roll back all changes to a specific URL."""
    results = []
    affected_experiments = [e for e in experiments if e.get("page_path") == url or e.get("url") == url]

    if affected_experiments:
        print(f"  Found {len(affected_experiments)} experiment(s) affecting {url}")
        for exp in affected_experiments:
            exp_id = exp.get("experiment_id", "unknown")
            result = rollback_by_experiment_id(adapter, exp_id, experiments)
            results.extend(result)
    else:
        print(f"  No active experiments found for {url}; restoring from page snapshot...")
        snapshots = find_snapshots_for_page(url)
        if not snapshots:
            results.append({"page_path": url, "status": "failed", "reason": "no_snapshot_found"})
        else:
            result = restore_from_snapshot(adapter, snapshots[0], url)
            results.append(result)

    return results


def rollback_since_date(adapter, since: date, experiments: list[dict]) -> list[dict]:
    """Roll back all changes made since a given date."""
    results = []
    affected = []

    for exp in experiments:
        try:
            start = date.fromisoformat(exp.get("start_date", ""))
            if start >= since:
                affected.append(exp)
        except (ValueError, TypeError):
            continue

    if not affected:
        print(f"  No experiments started since {since.isoformat()}")
        return results

    print(f"  Found {len(affected)} experiment(s) started since {since.isoformat()}")
    for exp in affected:
        exp_id = exp.get("experiment_id", "unknown")
        print(f"  Rolling back: {exp_id} (started {exp.get('start_date')})")
        result = rollback_by_experiment_id(adapter, exp_id, experiments)
        results.extend(result)

    return results


def remove_from_active(rolled_back_ids: set[str]) -> int:
    """Remove rolled-back experiments from active-experiments.json."""
    path = PROJECT_ROOT / "data" / "experiments" / "active-experiments.json"
    if not path.exists() or not rolled_back_ids:
        return 0

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    experiments = data if isinstance(data, list) else data.get("experiments", [])
    original = len(experiments)
    remaining = [e for e in experiments if e.get("experiment_id") not in rolled_back_ids]

    if isinstance(data, list):
        output = remaining
    else:
        data["experiments"] = remaining
        output = data

    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, default=str)

    return original - len(remaining)


def main():
    parser = argparse.ArgumentParser(description="Emergency rollback for CRO experiments")
    parser.add_argument("--config", default=None, help="Path to site config file")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--experiment-id", help="Roll back a specific experiment by ID")
    group.add_argument("--url", help="Roll back all changes to a specific URL")
    group.add_argument("--since", help="Roll back all changes since date (YYYY-MM-DD)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be rolled back")
    args = parser.parse_args()

    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    now = datetime.utcnow()
    date_str = now.strftime("%Y-%m-%d")
    print(f"=== EMERGENCY ROLLBACK ({date_str}) ===")

    experiments = load_active_experiments()
    print(f"Loaded {len(experiments)} active experiment(s).")

    if args.dry_run:
        if args.experiment_id:
            print(f"[dry-run] Would roll back experiment: {args.experiment_id}")
        elif args.url:
            affected = [e for e in experiments if e.get("page_path") == args.url or e.get("url") == args.url]
            print(f"[dry-run] Would roll back {len(affected)} experiment(s) for URL: {args.url}")
        elif args.since:
            since = date.fromisoformat(args.since)
            affected = [e for e in experiments if date.fromisoformat(e.get("start_date", "2000-01-01")) >= since]
            print(f"[dry-run] Would roll back {len(affected)} experiment(s) since {args.since}")
        sys.exit(0)

    # Initialize platform adapter
    try:
        adapter = get_adapter(config)
    except Exception as e:
        print(f"ERROR: Failed to initialize platform adapter: {e}")
        sys.exit(1)

    # Execute the rollback
    results = []
    if args.experiment_id:
        print(f"\nRolling back experiment: {args.experiment_id}")
        results = rollback_by_experiment_id(adapter, args.experiment_id, experiments)
    elif args.url:
        print(f"\nRolling back all changes to: {args.url}")
        results = rollback_by_url(adapter, args.url, experiments)
    elif args.since:
        since = date.fromisoformat(args.since)
        print(f"\nRolling back all changes since: {since.isoformat()}")
        results = rollback_since_date(adapter, since, experiments)

    # Remove rolled-back experiments from active list
    rolled_back_ids = {r["experiment_id"] for r in results if r.get("status") == "restored" and "experiment_id" in r}
    removed = remove_from_active(rolled_back_ids)

    # Build record
    record = {
        "timestamp": now.isoformat() + "Z",
        "date": date_str,
        "trigger": {
            "experiment_id": args.experiment_id,
            "url": args.url,
            "since": args.since,
        },
        "rollbacks": results,
        "summary": {
            "attempted": len(results),
            "restored": sum(1 for r in results if r.get("status") == "restored"),
            "failed": sum(1 for r in results if r.get("status") == "failed"),
            "removed_from_active": removed,
        },
    }

    output_dir = PROJECT_ROOT / "data" / "rollbacks"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"emergency-{date_str}.json"

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, default=str)
        print(f"\nSaved emergency rollback record: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save rollback record: {e}")
        sys.exit(1)

    print(f"\n--- Summary ---")
    for k, v in record["summary"].items():
        print(f"  {k}: {v}")

    if record["summary"]["failed"] > 0:
        print("\nWARNING: Some rollbacks failed.")
        sys.exit(1)

    print("\nEmergency rollback complete.")


if __name__ == "__main__":
    main()
