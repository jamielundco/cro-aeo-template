#!/usr/bin/env python3
"""Execute rollbacks for failed CRO experiments.

Reads the latest evaluation results and rolls back any experiments marked
as "loser" or flagged with catastrophic drops.  Uses the platform adapter
to restore original content from snapshots, then updates the active
experiments file.

Output: data/rollbacks/rollback-{date}.json
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


def find_latest_evaluation() -> dict | None:
    """Load the most recent evaluation file from data/evaluations/."""
    eval_dir = PROJECT_ROOT / "data" / "evaluations"
    if not eval_dir.exists():
        return None
    files = sorted(eval_dir.glob("eval-*.json"), reverse=True)
    if not files:
        return None
    with open(files[0], "r", encoding="utf-8") as f:
        return json.load(f)


def load_snapshot(experiment_id: str, page_path: str) -> dict | None:
    """Load the pre-experiment snapshot for a page.

    Looks in data/snapshots/ for a snapshot file matching the experiment
    or the page path.
    """
    snap_dir = PROJECT_ROOT / "data" / "snapshots"
    if not snap_dir.exists():
        return None

    # Try experiment-specific snapshot first
    exp_snap = snap_dir / f"snapshot-{experiment_id}.json"
    if exp_snap.exists():
        with open(exp_snap, "r", encoding="utf-8") as f:
            return json.load(f)

    # Try page-based snapshots (newest first)
    for snap_file in sorted(snap_dir.glob("snapshot-*.json"), reverse=True):
        try:
            with open(snap_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("page_path") == page_path or data.get("url") == page_path:
                return data
        except (json.JSONDecodeError, KeyError):
            continue

    return None


def rollback_experiment(adapter, experiment: dict, evaluation: dict) -> dict:
    """Rollback a single experiment using the platform adapter."""
    exp_id = evaluation.get("experiment_id", experiment.get("experiment_id", "unknown"))
    page_path = evaluation.get("page_path", experiment.get("page_path", ""))
    status = evaluation.get("status", "")
    reason = evaluation.get("reason", status)

    print(f"  Rolling back {exp_id} ({page_path}) - reason: {reason}")

    snapshot = load_snapshot(exp_id, page_path)
    if not snapshot:
        print(f"    WARNING: No snapshot found for {exp_id}; cannot restore original content.")
        return {
            "experiment_id": exp_id,
            "page_path": page_path,
            "status": "failed",
            "reason": "snapshot_not_found",
        }

    try:
        original_content = snapshot.get("content", snapshot.get("html", snapshot.get("body", "")))
        result = adapter.update_page(page_path, original_content)
        print(f"    Restored original content for {page_path}")
        return {
            "experiment_id": exp_id,
            "page_path": page_path,
            "status": "rolled_back",
            "snapshot_used": snapshot.get("snapshot_id", "unknown"),
            "platform_response": str(result)[:300],
        }
    except Exception as e:
        print(f"    ERROR: Rollback failed for {exp_id}: {e}")
        return {
            "experiment_id": exp_id,
            "page_path": page_path,
            "status": "failed",
            "error": str(e),
        }


def update_active_experiments(rolled_back_ids: set[str]) -> int:
    """Remove rolled-back experiments from active-experiments.json."""
    path = PROJECT_ROOT / "data" / "experiments" / "active-experiments.json"
    if not path.exists():
        return 0

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    experiments = data if isinstance(data, list) else data.get("experiments", [])
    original_count = len(experiments)
    remaining = [e for e in experiments if e.get("experiment_id") not in rolled_back_ids]

    if isinstance(data, list):
        output = remaining
    else:
        data["experiments"] = remaining
        output = data

    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, default=str)

    removed = original_count - len(remaining)
    print(f"  Updated active-experiments.json: removed {removed} experiment(s)")
    return removed


def main():
    parser = argparse.ArgumentParser(description="Execute rollbacks for failed experiments")
    parser.add_argument("--config", default=None, help="Path to site config file")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be rolled back")
    args = parser.parse_args()

    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    now = datetime.utcnow()
    date_str = now.strftime("%Y-%m-%d")
    print(f"=== Execute Rollbacks ({date_str}) ===")

    # Load latest evaluation
    eval_data = find_latest_evaluation()
    if not eval_data:
        print("No evaluation results found. Run evaluate-experiments.py first.")
        sys.exit(0)

    evaluations = eval_data.get("evaluations", [])
    eval_date = eval_data.get("date", "unknown")
    print(f"Using evaluation from: {eval_date}")

    # Find experiments needing rollback
    to_rollback = [
        e for e in evaluations
        if e.get("status") == "loser" or e.get("alert") is True
    ]

    if not to_rollback:
        print("No experiments require rollback.")
        sys.exit(0)

    print(f"Found {len(to_rollback)} experiment(s) to roll back:")
    for e in to_rollback:
        print(f"  - {e.get('experiment_id')}: status={e.get('status')}, "
              f"reason={e.get('reason', 'loser')}")
    print()

    # Load active experiments for cross-reference
    exp_path = PROJECT_ROOT / "data" / "experiments" / "active-experiments.json"
    active_map = {}
    if exp_path.exists():
        with open(exp_path, "r", encoding="utf-8") as f:
            active_data = json.load(f)
        active_list = active_data if isinstance(active_data, list) else active_data.get("experiments", [])
        active_map = {e.get("experiment_id"): e for e in active_list}

    if args.dry_run:
        print("[dry-run] No rollbacks executed.")
        sys.exit(0)

    # Initialize platform adapter
    try:
        adapter = get_adapter(config)
    except Exception as e:
        print(f"ERROR: Failed to initialize platform adapter: {e}")
        sys.exit(1)

    # Execute rollbacks
    print("--- Executing rollbacks ---")
    rollback_results = []
    rolled_back_ids = set()

    for eval_entry in to_rollback:
        exp_id = eval_entry.get("experiment_id", "unknown")
        experiment = active_map.get(exp_id, eval_entry)
        result = rollback_experiment(adapter, experiment, eval_entry)
        rollback_results.append(result)
        if result["status"] == "rolled_back":
            rolled_back_ids.add(exp_id)

    print()

    # Update active experiments file
    removed = 0
    if rolled_back_ids:
        removed = update_active_experiments(rolled_back_ids)

    # Build record
    record = {
        "timestamp": now.isoformat() + "Z",
        "date": date_str,
        "evaluation_date": eval_date,
        "rollbacks": rollback_results,
        "summary": {
            "attempted": len(to_rollback),
            "rolled_back": sum(1 for r in rollback_results if r["status"] == "rolled_back"),
            "failed": sum(1 for r in rollback_results if r["status"] == "failed"),
            "removed_from_active": removed,
        },
    }

    output_dir = PROJECT_ROOT / "data" / "rollbacks"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"rollback-{date_str}.json"

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, default=str)
        print(f"\nSaved rollback record: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save rollback record: {e}")
        sys.exit(1)

    print(f"\n--- Summary ---")
    for k, v in record["summary"].items():
        print(f"  {k}: {v}")

    if record["summary"]["failed"] > 0:
        print("\nWARNING: Some rollbacks failed.")
        sys.exit(1)

    print("\nRollback execution complete.")


if __name__ == "__main__":
    main()
