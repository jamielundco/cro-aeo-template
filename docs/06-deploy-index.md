# Phase 6: Deploy & Index (Friday)

## Overview

The Friday deployment phase pushes all changes to production and signals search engines to re-crawl updated content. This includes Cloudflare Workers deployment, KV namespace updates, and IndexNow submission.

## Cloudflare Workers Deployment

All three workers are deployed using `wrangler`, the Cloudflare CLI.

### Prerequisites

```bash
# Required GitHub Secrets
CLOUDFLARE_ACCOUNT_ID=<account-id>
CLOUDFLARE_API_TOKEN=<api-token-with-workers-permissions>
```

### Deployment Script

```bash
#!/bin/bash
# scripts/deploy-workers.sh

set -euo pipefail

WORKERS=("edge-router" "traffic-logger" "variant-server")

for worker in "${WORKERS[@]}"; do
    echo "Deploying ${worker}..."
    cd "workers/${worker}"
    npx wrangler deploy --name "${SITE_PREFIX}-${worker}"
    cd ../..
done

echo "All workers deployed successfully."
```

### Deployment Workflow

```yaml
# .github/workflows/06-deploy-index.yml
name: "Phase 6: Deploy & Index"
on:
  schedule:
    - cron: '0 6 * * 5'
  workflow_dispatch: {}

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: '20'
      - run: npm ci
      - run: bash scripts/deploy-workers.sh
        env:
          CLOUDFLARE_ACCOUNT_ID: ${{ secrets.CLOUDFLARE_ACCOUNT_ID }}
          CLOUDFLARE_API_TOKEN: ${{ secrets.CLOUDFLARE_API_TOKEN }}
      - run: python scripts/submit_indexnow.py
      - run: python scripts/verify_deployment.py
```

## KV Namespace Configuration

Each worker reads its configuration from Cloudflare KV namespaces.

### Namespace Structure

| Namespace                  | Used By          | Contents                        |
|---------------------------|------------------|---------------------------------|
| `{prefix}-router-config`  | edge-router      | Redirect rules, canonical maps  |
| `{prefix}-traffic-log`    | traffic-logger   | AI referral session logs        |
| `{prefix}-experiments`    | variant-server   | Active A/B test configurations  |

### KV Update Script

```python
# scripts/update_kv.py
import json
import requests

def update_kv_namespace(account_id, namespace_id, api_token, entries):
    """Bulk write entries to a KV namespace."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/storage/kv/namespaces/{namespace_id}/bulk"
    headers = {"Authorization": f"Bearer {api_token}"}

    # KV bulk write supports up to 10,000 key-value pairs
    for batch in chunk(entries, 10000):
        payload = [
            {"key": e["key"], "value": json.dumps(e["value"])}
            for e in batch
        ]
        response = requests.put(url, headers=headers, json=payload)
        response.raise_for_status()
```

### Experiment Configuration Push

Active experiments from the weekly plan are pushed to the experiments KV:

```python
def push_experiments_to_kv(weekly_plan, kv_client):
    for experiment in weekly_plan.get("ab_tests", []):
        kv_client.put(
            key=experiment["url"],
            value={
                "id": experiment["experiment_id"],
                "status": "active",
                "split_ratio": 0.5,
                "variants": experiment["variants"],
                "created_at": experiment["created_at"]
            }
        )
```

## IndexNow Submission

IndexNow notifies Bing and Yandex of updated URLs for faster re-indexing.

### Setup

```bash
# Required GitHub Secrets
INDEXNOW_API_KEY=<your-indexnow-key>
```

Place the key file at the site root: `https://example.com/{key}.txt`

### Submission Script

```python
# scripts/submit_indexnow.py
import requests
import json

def submit_indexnow(site_url, api_key, urls):
    """Submit URLs to IndexNow for Bing and Yandex."""
    payload = {
        "host": site_url.replace("https://", ""),
        "key": api_key,
        "keyLocation": f"{site_url}/{api_key}.txt",
        "urlList": urls[:10000]  # Max 10,000 per submission
    }

    # Submit to Bing
    response = requests.post(
        "https://api.indexnow.org/indexnow",
        json=payload,
        headers={"Content-Type": "application/json"}
    )

    if response.status_code in (200, 202):
        print(f"IndexNow accepted {len(urls)} URLs")
    else:
        print(f"IndexNow error: {response.status_code} - {response.text}")

    return response.status_code
```

### URLs Submitted

The script collects all URLs modified during the current week:

```python
def collect_changed_urls(weekly_plan):
    urls = set()
    for action_type, actions in weekly_plan["actions"].items():
        for action in actions:
            if "url" in action:
                urls.add(action["url"])
            elif "target_url" in action:
                urls.add(action["target_url"])
    return list(urls)
```

## Worker Types

### edge-router

Handles URL-level routing decisions at the edge:

- 301/302 redirects for cannibalization resolution
- Canonical URL enforcement
- Custom header injection (e.g., `X-Robots-Tag`)
- Geographic or device-based routing rules

### traffic-logger

Detects and logs AI referral traffic:

- Inspects `Referer` and `User-Agent` headers
- Matches against known AI referral patterns
- Logs sessions to KV with timestamp, URL, source, and user-agent
- Data is pulled by the Monday collection phase

### variant-server

Serves A/B test variants at the edge:

- Reads experiment config from KV
- Assigns users to control/variant via cookie
- Modifies response HTML for variant group (title tags, meta descriptions, schema)
- Logs impressions for statistical analysis

## Deployment Verification

After deployment, the system runs verification checks:

```python
# scripts/verify_deployment.py
def verify_deployment(site_url, changed_urls):
    results = []
    for url in changed_urls[:20]:  # Spot-check up to 20 URLs
        response = requests.get(f"{site_url}{url}", allow_redirects=False)
        results.append({
            "url": url,
            "status_code": response.status_code,
            "title_present": "<title>" in response.text,
            "schema_present": "application/ld+json" in response.text
        })

    failures = [r for r in results if r["status_code"] >= 400]
    if failures:
        raise DeploymentVerificationError(f"{len(failures)} URLs returned errors")

    return results
```

The verification results are logged in the workflow output and saved to the weekly snapshot.
