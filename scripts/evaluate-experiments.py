#!/usr/bin/env python3
"""Evaluate active CRO experiments against GA4 performance data.

Reads the active experiments file and GA4 snapshots, then evaluates each
experiment based on its age:
  - Day 7:  Early warning check (catastrophic drops trigger alert)
  - Day 14: Primary evaluation (statistical significance test)
  - Day 30: Long-term validation

Experiments are marked as: monitoring, winner, loser, or inconclusive.

Output: data/evaluations/eval-{date}.json
"""

import argparse
import json
import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig

# Thresholds
CATASTROPHIC_DROP_PCT = -20.0   # 20% drop triggers early warning
SIGNIFICANCE_THRESHOLD = 0.05   # p-value threshold for primary evaluation
MIN_SESSIONS_FOR_EVAL = 100     # minimum sessions to evaluate


def load_active_experiments() -> list[dict]:
    """Load active experiments from data/experiments/active-experiments.json."""
    path = PROJECT_ROOT / "data" / "experiments" / "active-experiments.json"
    if not path.exists():
        print(f"No active experiments file found at {path}")
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else data.get("experiments", [])


def load_ga4_snapshot(snapshot_date: str) -> dict | None:
    """Load a GA4 snapshot for a specific date."""
    path = PROJECT_ROOT / "data" / "snapshots" / f"ga4-{snapshot_date}.json"
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def find_latest_ga4_snapshot() -> dict | None:
    """Find and load the most recent GA4 snapshot."""
    snap_dir = PROJECT_ROOT / "data" / "snapshots"
    if not snap_dir.exists():
        return None
    snapshots = sorted(snap_dir.glob("ga4-*.json"), reverse=True)
    if not snapshots:
        return None
    with open(snapshots[0], "r", encoding="utf-8") as f:
        return json.load(f)


def get_page_metrics(snapshot: dict, page_path: str) -> dict:
    """Extract aggregated metrics for a specific page from a snapshot."""
    metrics = {"sessions": 0, "conversions": 0, "engagement_rate": 0.0, "bounce_rate": 0.0}
    if not snapshot:
        return metrics

    rows = snapshot.get("page_metrics", [])
    page_rows = [r for r in rows if r.get("page_path") == page_path]

    total_sessions = sum(r.get("sessions", 0) for r in page_rows)
    total_conversions = sum(r.get("conversions", 0) for r in page_rows)
    eng_rates = [r.get("engagement_rate", 0.0) for r in page_rows if r.get("sessions", 0) > 0]

    metrics["sessions"] = total_sessions
    metrics["conversions"] = total_conversions
    metrics["ctr"] = (total_conversions / total_sessions * 100) if total_sessions > 0 else 0.0
    metrics["engagement_rate"] = sum(eng_rates) / len(eng_rates) if eng_rates else 0.0
    metrics["bounce_rate"] = (1.0 - metrics["engagement_rate"]) * 100
    return metrics


def compute_pct_change(before: float, after: float) -> float:
    """Compute percentage change from before to after."""
    if before == 0:
        return 0.0 if after == 0 else 100.0
    return ((after - before) / before) * 100


def z_test_proportions(conv_a: int, n_a: int, conv_b: int, n_b: int) -> float:
    """Two-proportion z-test; returns approximate p-value."""
    if n_a == 0 or n_b == 0:
        return 1.0
    p_a = conv_a / n_a
    p_b = conv_b / n_b
    p_pool = (conv_a + conv_b) / (n_a + n_b)
    se = math.sqrt(p_pool * (1 - p_pool) * (1 / n_a + 1 / n_b)) if p_pool > 0 and p_pool < 1 else 0
    if se == 0:
        return 1.0
    z = abs(p_a - p_b) / se
    # Approximate p-value using normal CDF (Abramowitz & Stegun)
    p_value = math.erfc(z / math.sqrt(2))
    return p_value


def evaluate_experiment(experiment: dict, snapshot: dict, today: date) -> dict:
    """Evaluate a single experiment and return evaluation result."""
    exp_id = experiment.get("experiment_id", "unknown")
    page_path = experiment.get("page_path", experiment.get("url", ""))
    start_str = experiment.get("start_date", "")

    try:
        start_date = date.fromisoformat(start_str)
    except (ValueError, TypeError):
        return {"experiment_id": exp_id, "status": "error", "reason": "invalid start_date"}

    days_active = (today - start_date).days
    phase = "monitoring"

    # Get current metrics from latest snapshot
    current = get_page_metrics(snapshot, page_path)
    baseline = experiment.get("baseline_metrics", {})
    baseline_sessions = baseline.get("sessions", 0)
    baseline_conversions = baseline.get("conversions", 0)

    session_change = compute_pct_change(baseline_sessions, current["sessions"])
    conversion_change = compute_pct_change(baseline_conversions, current["conversions"])

    result = {
        "experiment_id": exp_id,
        "page_path": page_path,
        "start_date": start_str,
        "days_active": days_active,
        "baseline_metrics": baseline,
        "current_metrics": current,
        "session_change_pct": round(session_change, 2),
        "conversion_change_pct": round(conversion_change, 2),
    }

    # Day 7: Early warning
    if days_active >= 7 and days_active < 14:
        phase = "early_warning"
        if session_change <= CATASTROPHIC_DROP_PCT or conversion_change <= CATASTROPHIC_DROP_PCT:
            result["status"] = "loser"
            result["phase"] = phase
            result["reason"] = "catastrophic_drop"
            result["alert"] = True
            print(f"  ALERT: {exp_id} catastrophic drop (sessions: {session_change:+.1f}%, conversions: {conversion_change:+.1f}%)")
            return result

    # Day 14: Primary evaluation
    if days_active >= 14 and days_active < 30:
        phase = "primary_evaluation"
        if current["sessions"] < MIN_SESSIONS_FOR_EVAL:
            result["status"] = "inconclusive"
            result["phase"] = phase
            result["reason"] = "insufficient_traffic"
            return result

        p_value = z_test_proportions(
            baseline_conversions, baseline_sessions,
            current["conversions"], current["sessions"],
        )
        result["p_value"] = round(p_value, 4)

        if p_value < SIGNIFICANCE_THRESHOLD:
            result["status"] = "winner" if conversion_change > 0 else "loser"
        else:
            result["status"] = "inconclusive"
        result["phase"] = phase
        return result

    # Day 30: Long-term validation
    if days_active >= 30:
        phase = "long_term_validation"
        p_value = z_test_proportions(
            baseline_conversions, baseline_sessions,
            current["conversions"], current["sessions"],
        )
        result["p_value"] = round(p_value, 4)

        if p_value < SIGNIFICANCE_THRESHOLD:
            result["status"] = "winner" if conversion_change > 0 else "loser"
        else:
            result["status"] = "inconclusive"
        result["phase"] = phase
        result["final"] = True
        return result

    # Still in monitoring period
    result["status"] = "monitoring"
    result["phase"] = phase
    return result


def main():
    parser = argparse.ArgumentParser(description="Evaluate active CRO experiments")
    parser.add_argument("--config", default=None, help="Path to site config file")
    parser.add_argument("--dry-run", action="store_true", help="Evaluate without saving results")
    args = parser.parse_args()

    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    date_str = today.isoformat()
    print(f"=== Experiment Evaluation ({date_str}) ===")

    experiments = load_active_experiments()
    if not experiments:
        print("No active experiments to evaluate.")
        sys.exit(0)
    print(f"Found {len(experiments)} active experiment(s).")

    snapshot = find_latest_ga4_snapshot()
    if not snapshot:
        print("WARNING: No GA4 snapshot found. Metrics will be zeroed.")

    # Evaluate each experiment
    evaluations = []
    for exp in experiments:
        exp_id = exp.get("experiment_id", "unknown")
        print(f"\nEvaluating: {exp_id}")
        result = evaluate_experiment(exp, snapshot, today)
        evaluations.append(result)
        print(f"  Status: {result['status']} | Phase: {result.get('phase', 'n/a')} | "
              f"Sessions: {result.get('session_change_pct', 0):+.1f}% | "
              f"Conversions: {result.get('conversion_change_pct', 0):+.1f}%")

    # Summary
    summary = {
        "total": len(evaluations),
        "monitoring": sum(1 for e in evaluations if e["status"] == "monitoring"),
        "winners": sum(1 for e in evaluations if e["status"] == "winner"),
        "losers": sum(1 for e in evaluations if e["status"] == "loser"),
        "inconclusive": sum(1 for e in evaluations if e["status"] == "inconclusive"),
        "errors": sum(1 for e in evaluations if e["status"] == "error"),
        "alerts": sum(1 for e in evaluations if e.get("alert")),
    }

    record = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "date": date_str,
        "summary": summary,
        "evaluations": evaluations,
    }

    print(f"\n--- Summary ---")
    for k, v in summary.items():
        print(f"  {k}: {v}")

    if args.dry_run:
        print("\n[dry-run] Results not saved.")
        return

    output_dir = PROJECT_ROOT / "data" / "evaluations"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"eval-{date_str}.json"

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, default=str)
        print(f"\nSaved evaluation: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save evaluation: {e}")
        sys.exit(1)

    print("Evaluation complete.")


if __name__ == "__main__":
    main()
