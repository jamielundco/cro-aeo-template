# Phase 7: Measurement & Evaluation

## Overview

Measurement runs continuously after changes are deployed, with structured checkpoints at Day 7, Day 14, and Day 30. The system compares post-change metrics against baseline snapshots to classify each experiment as a winner, loser, or inconclusive.

## 14-Day Measurement Window

The primary evaluation window is 14 days. This balances the need for statistical confidence with the desire to iterate quickly.

```
Day 0          Day 7           Day 14          Day 30
  │              │                │               │
  ▼              ▼                ▼               ▼
Deploy      Early Warning    Primary Eval    Long-term
                                                Validation
```

Each experiment tracks its own timeline based on its deployment date, not the calendar week.

## Day 7 Early Warning System

At 7 days post-deployment, the system checks for catastrophic regressions:

```python
def early_warning_check(experiment, current_metrics, baseline):
    alerts = []

    # Traffic drop check
    traffic_change = (current_metrics.sessions_7d - baseline.sessions_7d) / max(baseline.sessions_7d, 1)
    if traffic_change < -0.30:
        alerts.append({
            "severity": "critical",
            "metric": "sessions",
            "change": traffic_change,
            "recommendation": "immediate_rollback"
        })

    # Conversion drop check
    conv_change = (current_metrics.conversions_7d - baseline.conversions_7d) / max(baseline.conversions_7d, 1)
    if conv_change < -0.40:
        alerts.append({
            "severity": "critical",
            "metric": "conversions",
            "change": conv_change,
            "recommendation": "immediate_rollback"
        })

    # Position drop check
    if current_metrics.avg_position - baseline.avg_position > 5.0:
        alerts.append({
            "severity": "warning",
            "metric": "position",
            "change": current_metrics.avg_position - baseline.avg_position,
            "recommendation": "monitor"
        })

    return alerts
```

Early warnings with `immediate_rollback` recommendation trigger the automatic rollback system.

## Day 14 Primary Evaluation

The primary evaluation at 14 days classifies each experiment:

```python
def evaluate_experiment(experiment, current_metrics, baseline):
    results = {}

    for metric in ["sessions", "conversions", "ctr", "position"]:
        before = getattr(baseline, metric)
        after = getattr(current_metrics, metric)

        change_pct = (after - before) / max(before, 0.001)
        is_significant = check_statistical_significance(before, after, confidence=0.90)

        results[metric] = {
            "before": before,
            "after": after,
            "change_pct": change_pct,
            "significant": is_significant
        }

    return classify_experiment(results)
```

### Classification Rules

| Classification | Criteria                                                    |
|---------------|-------------------------------------------------------------|
| **Winner**    | Primary metric improved significantly (p < 0.10)           |
| **Loser**     | Primary metric declined significantly (p < 0.10)           |
| **Inconclusive** | No statistically significant change detected            |

```python
def classify_experiment(results):
    primary_metric = results.get("conversions") or results.get("sessions")

    if primary_metric["significant"] and primary_metric["change_pct"] > 0:
        return "winner"
    elif primary_metric["significant"] and primary_metric["change_pct"] < 0:
        return "loser"
    else:
        return "inconclusive"
```

## Day 30 Long-term Validation

Winners are re-evaluated at 30 days to confirm sustained improvement:

```python
def long_term_validation(experiment, day30_metrics, baseline):
    result = evaluate_experiment(experiment, day30_metrics, baseline)

    if result == "winner":
        experiment.status = "confirmed_winner"
        # Keep changes permanently
    elif result == "loser":
        experiment.status = "delayed_loser"
        # Trigger rollback even though Day 14 was positive
    else:
        experiment.status = "faded"
        # Keep changes but flag for re-evaluation next cycle
```

## Statistical Significance Considerations

### Sample Size Requirements

The system requires minimum sample sizes before making decisions:

```python
MINIMUM_SAMPLES = {
    "sessions": 100,
    "conversions": 20,
    "ctr_impressions": 500,
    "position_queries": 50
}
```

If an experiment has insufficient data at Day 14, it is automatically extended to Day 30.

### Confidence Level

The default confidence threshold is 90% (configurable in `site-config.json`). This is intentionally lower than the typical 95% used in academic research because:

- Weekly optimization cycles benefit from faster iteration
- Rollback capability reduces the cost of false positives
- Multiple experiments run simultaneously, allowing portfolio-level evaluation

### Seasonality Adjustment

The system compares against the same day-of-week baseline to account for weekly traffic patterns:

```python
def get_comparable_baseline(experiment, measurement_date):
    baseline_start = experiment.deployed_at - timedelta(days=14)
    baseline_end = experiment.deployed_at
    # Use same day-of-week windows for comparison
    return fetch_metrics(experiment.url, baseline_start, baseline_end)
```

## Metrics Compared

| Metric       | Source | Weight in Classification |
|-------------|--------|--------------------------|
| Sessions    | GA4    | 0.25                     |
| Conversions | GA4    | 0.35                     |
| CTR         | GSC    | 0.25                     |
| Position    | GSC    | 0.15                     |

Conversion impact is weighted most heavily since it directly correlates with business outcomes.

## Evaluation Output

```json
{
  "experiment_id": "2026-W08-META-003",
  "evaluation_date": "2026-03-04",
  "evaluation_type": "day_14",
  "classification": "winner",
  "metrics": {
    "sessions": {"before": 342, "after": 410, "change_pct": 0.199, "significant": true},
    "conversions": {"before": 18, "after": 26, "change_pct": 0.444, "significant": true},
    "ctr": {"before": 0.034, "after": 0.048, "change_pct": 0.412, "significant": true},
    "position": {"before": 3.2, "after": 2.8, "change_pct": -0.125, "significant": false}
  },
  "action": "keep",
  "next_evaluation": "2026-03-18"
}
```

Results are saved to `data/snapshots/YYYY-WXX/evaluations/` and the experiment status is updated.
