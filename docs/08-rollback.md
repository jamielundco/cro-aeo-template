# Phase 8: Rollback System

## Overview

The rollback system protects sites from negative impacts by automatically reverting changes that underperform. It operates at three levels: automatic catastrophic rollback, scheduled evaluation rollback, and manual emergency rollback.

## Automatic Rollback Triggers

Automatic rollbacks fire when catastrophic metrics thresholds are breached during the Day 7 early warning check.

### Trigger Conditions

```python
CATASTROPHIC_THRESHOLDS = {
    "traffic_drop_pct": -0.30,      # 30% traffic decline
    "conversion_drop_pct": -0.40,   # 40% conversion decline
    "position_jump": 10.0,          # 10+ position drop
    "error_rate_pct": 0.05          # 5% of pages returning errors
}
```

These thresholds are configurable in `site-config.json`:

```json
{
  "thresholds": {
    "catastrophic_traffic_drop_pct": 30,
    "catastrophic_conversion_drop_pct": 40,
    "catastrophic_position_jump": 10,
    "error_rate_threshold_pct": 5
  }
}
```

### Automatic Rollback Process

```python
def check_and_rollback(experiments, current_metrics):
    for experiment in experiments:
        if experiment.status != "active":
            continue

        baseline = load_baseline(experiment)
        alerts = early_warning_check(experiment, current_metrics, baseline)

        critical_alerts = [a for a in alerts if a["severity"] == "critical"]
        if critical_alerts:
            execute_rollback(
                experiment_id=experiment.id,
                reason="automatic_catastrophic",
                alerts=critical_alerts
            )
            notify_team(experiment, critical_alerts)
```

## Scheduled Evaluation Rollbacks

At Day 14, experiments classified as "losers" are automatically rolled back.

### Evaluation Rollback Flow

```
Day 14 Evaluation
       │
       ├── Winner → Keep changes, schedule Day 30 validation
       ├── Loser → Trigger rollback
       └── Inconclusive → Extend to Day 30
                               │
                               ├── Winner → Keep
                               ├── Loser → Rollback
                               └── Still inconclusive → Keep (flag for review)
```

```python
def process_evaluation_rollbacks(evaluations):
    for eval_result in evaluations:
        if eval_result["classification"] == "loser":
            execute_rollback(
                experiment_id=eval_result["experiment_id"],
                reason="day_14_loser",
                metrics=eval_result["metrics"]
            )
        elif eval_result["classification"] == "inconclusive":
            extend_experiment(eval_result["experiment_id"], days=16)
```

## Emergency Rollback (workflow_dispatch)

Manual rollback can be triggered at any time via GitHub Actions `workflow_dispatch`.

### Usage

Navigate to Actions > "Phase 8: Rollback" > Run workflow, then provide parameters:

```yaml
# .github/workflows/08-rollback.yml
name: "Phase 8: Rollback"
on:
  workflow_dispatch:
    inputs:
      experiment_id:
        description: "Experiment ID to rollback (e.g., 2026-W08-META-003)"
        required: false
      url:
        description: "URL to rollback (rolls back all experiments on this URL)"
        required: false
      since:
        description: "Rollback all experiments since this date (YYYY-MM-DD)"
        required: false
      scope:
        description: "Rollback scope: single, url, since, all_active"
        required: true
        default: "single"
```

### CLI-equivalent Flags

The rollback script supports the same parameters when run locally:

```bash
# Rollback a single experiment
python scripts/rollback.py --experiment-id 2026-W08-META-003

# Rollback all experiments on a URL
python scripts/rollback.py --url /products/widget-pro

# Rollback everything since a date
python scripts/rollback.py --since 2026-02-18

# Rollback all active experiments
python scripts/rollback.py --scope all_active
```

## Rollback Process

All rollbacks follow the same restore procedure regardless of trigger type.

### Step 1: Load Before Snapshot

```python
def execute_rollback(experiment_id, reason, **kwargs):
    experiment = load_experiment(experiment_id)
    before_snapshot = load_snapshot(experiment["before"]["snapshot_path"])
```

### Step 2: Restore via Platform Adapter

```python
    adapter = get_platform_adapter(site_config)

    if experiment["type"] == "meta_rewrite":
        adapter.update_meta_tags(
            url=experiment["url"],
            title=before_snapshot["title"],
            description=before_snapshot["description"]
        )
    elif experiment["type"] == "schema_update":
        adapter.update_schema(
            url=experiment["url"],
            schema_json=before_snapshot["schema"]
        )
    elif experiment["type"] == "new_page":
        adapter.unpublish_page(url=experiment["target_url"])
    elif experiment["type"] == "content_refresh":
        adapter.update_content(
            url=experiment["url"],
            content=before_snapshot["body_html"]
        )
```

### Step 3: Update Worker KV

```python
    # Remove any edge-level changes
    kv_client = get_kv_client()
    kv_client.delete(f"redirect:{experiment['url']}")
    kv_client.delete(f"experiment:{experiment['url']}")
```

### Step 4: Record Rollback

```python
    experiment["status"] = "rolled_back"
    experiment["rollback"] = {
        "reason": reason,
        "executed_at": datetime.utcnow().isoformat(),
        "restored_from": experiment["before"]["snapshot_path"]
    }
    save_experiment(experiment)
```

### Step 5: Re-submit to IndexNow

```python
    submit_indexnow(site_config["site"]["domain"], [experiment["url"]])
```

## Rollback Flags Reference

| Flag               | Description                                    | Example                    |
|--------------------|------------------------------------------------|----------------------------|
| `--experiment-id`  | Rollback a specific experiment by ID           | `2026-W08-META-003`       |
| `--url`            | Rollback all experiments affecting a URL       | `/products/widget-pro`    |
| `--since`          | Rollback all experiments deployed after a date | `2026-02-18`              |
| `--scope`          | Scope of rollback operation                    | `single`, `url`, `since`, `all_active` |
| `--dry-run`        | Preview rollback without executing             | (flag only)               |
| `--force`          | Skip confirmation prompts                      | (flag only)               |

## Safety Thresholds

The `catastrophic_traffic_drop_pct` threshold is the primary safety net. Recommended settings by site type:

| Site Type           | Recommended Threshold | Rationale                           |
|--------------------|-----------------------|-------------------------------------|
| High-traffic e-commerce | 20%              | Revenue impact requires fast action |
| Medium-traffic SaaS     | 30%              | Balanced approach (default)         |
| Content/blog site       | 40%              | Higher variance is normal           |
| New/low-traffic site    | 50%              | Small sample sizes cause noise      |

All rollback events are logged in `data/snapshots/YYYY-WXX/rollbacks/` and included in the weekly summary report.
