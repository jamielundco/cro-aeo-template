#!/usr/bin/env python3
"""Submit URLs to IndexNow for fast indexing across search engines.

Submits URLs individually or from the latest deploy manifest to IndexNow,
Bing, and Yandex endpoints for accelerated crawling and indexing.

Output: data/deploy/indexnow-{date}.json
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig

INDEXNOW_ENDPOINTS = {
    "indexnow": "https://api.indexnow.org/IndexNow",
    "bing": "https://www.bing.com/IndexNow",
    "yandex": "https://yandex.com/indexnow",
}


def find_latest_manifest() -> Path | None:
    """Find the most recent deploy manifest in data/deployments/."""
    deploy_dir = PROJECT_ROOT / "data" / "deployments"
    if not deploy_dir.exists():
        return None
    manifests = sorted(deploy_dir.glob("workers-*.json"), reverse=True)
    return manifests[0] if manifests else None


def extract_urls_from_manifest(manifest_path: Path) -> list[str]:
    """Extract affected URLs from a deploy manifest."""
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"WARNING: Could not read manifest {manifest_path}: {e}")
        return []

    urls = []
    # Look for URLs in various manifest fields
    for key in ("urls", "affected_urls", "deployed_urls", "changed_pages"):
        if key in data and isinstance(data[key], list):
            urls.extend(data[key])

    # Also check KV uploads for redirect changes that might indicate new URLs
    if not urls:
        print("  No explicit URL list found in manifest; returning empty list.")
    return urls


def submit_to_endpoint(
    endpoint_name: str,
    endpoint_url: str,
    host: str,
    key: str,
    urls: list[str],
    dry_run: bool = False,
) -> dict:
    """Submit a batch of URLs to a single IndexNow endpoint."""
    payload = {
        "host": host,
        "key": key,
        "keyLocation": f"https://{host}/{key}.txt",
        "urlList": urls,
    }

    if dry_run:
        print(f"  [dry-run] POST {endpoint_url} with {len(urls)} URLs")
        return {
            "endpoint": endpoint_name,
            "url": endpoint_url,
            "status": "dry_run",
            "urls_submitted": len(urls),
        }

    try:
        import urllib.request

        req = urllib.request.Request(
            endpoint_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            status_code = resp.status
            body = resp.read().decode("utf-8", errors="replace")[:500]

        print(f"  {endpoint_name}: HTTP {status_code} ({len(urls)} URLs submitted)")
        return {
            "endpoint": endpoint_name,
            "url": endpoint_url,
            "status_code": status_code,
            "status": "ok" if status_code in (200, 202) else "unexpected",
            "urls_submitted": len(urls),
            "response_preview": body,
        }
    except Exception as e:
        print(f"  {endpoint_name}: ERROR - {e}")
        return {
            "endpoint": endpoint_name,
            "url": endpoint_url,
            "status": "error",
            "error": str(e),
            "urls_submitted": 0,
        }


def main():
    parser = argparse.ArgumentParser(description="Submit URLs to IndexNow for fast indexing")
    parser.add_argument("--config", default=None, help="Path to site config file")
    parser.add_argument("--url", action="append", default=[], help="Single URL to submit (can repeat)")
    parser.add_argument(
        "--from-manifest", action="store_true",
        help="Read URLs from latest deploy manifest",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print actions without submitting")
    args = parser.parse_args()

    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    domain = config.get("domain", "")
    indexnow_key = config.get("indexnow_key", os.environ.get("INDEXNOW_KEY", ""))

    if not domain:
        print("ERROR: 'domain' not found in site config.")
        sys.exit(1)
    if not indexnow_key:
        print("ERROR: 'indexnow_key' not found in config or INDEXNOW_KEY env var.")
        sys.exit(1)

    # Collect URLs
    urls = list(args.url)

    if args.from_manifest:
        manifest = find_latest_manifest()
        if manifest:
            print(f"Reading URLs from manifest: {manifest.name}")
            manifest_urls = extract_urls_from_manifest(manifest)
            urls.extend(manifest_urls)
        else:
            print("WARNING: No deploy manifest found in data/deployments/.")

    if not urls:
        print("No URLs to submit. Use --url or --from-manifest.")
        sys.exit(0)

    # Normalise URLs: ensure they are fully qualified
    normalised = []
    for u in urls:
        if u.startswith("/"):
            u = f"https://{domain}{u}"
        parsed = urlparse(u)
        if not parsed.scheme:
            u = f"https://{u}"
        normalised.append(u)
    urls = list(dict.fromkeys(normalised))  # deduplicate, preserve order

    now = datetime.utcnow()
    date_str = now.strftime("%Y-%m-%d")
    host = urlparse(f"https://{domain}").hostname or domain

    print(f"=== IndexNow Submission ({date_str}) ===")
    print(f"Host: {host}")
    print(f"Key: {indexnow_key[:8]}...")
    print(f"URLs to submit: {len(urls)}")
    for u in urls[:10]:
        print(f"  - {u}")
    if len(urls) > 10:
        print(f"  ... and {len(urls) - 10} more")
    print()

    # Submit to each endpoint
    submission_results = []
    for name, endpoint_url in INDEXNOW_ENDPOINTS.items():
        result = submit_to_endpoint(name, endpoint_url, host, indexnow_key, urls, dry_run=args.dry_run)
        submission_results.append(result)
    print()

    # Build record
    record = {
        "timestamp": now.isoformat() + "Z",
        "date": date_str,
        "domain": domain,
        "host": host,
        "dry_run": args.dry_run,
        "urls": urls,
        "total_urls": len(urls),
        "endpoints": submission_results,
        "summary": {
            "submitted_to": sum(1 for r in submission_results if r.get("status") in ("ok", "dry_run")),
            "failed": sum(1 for r in submission_results if r.get("status") == "error"),
        },
    }

    # Save submission record
    output_dir = PROJECT_ROOT / "data" / "deploy"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"indexnow-{date_str}.json"

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, default=str)
        print(f"Saved submission record: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save submission record: {e}")
        sys.exit(1)

    if record["summary"]["failed"] > 0:
        print("WARNING: Some endpoints failed.")
        sys.exit(1)

    print("IndexNow submission complete.")


if __name__ == "__main__":
    main()
