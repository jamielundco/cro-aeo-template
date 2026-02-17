#!/usr/bin/env python3
"""Deploy Cloudflare Workers with latest configuration.

Uploads KV data (redirect rules, A/B splits, AI referral patterns, CRO
variants) and then runs ``wrangler deploy`` for each worker:
edge-router, traffic-logger, variant-server.

Output: data/deployments/workers-{date}.json
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# Ensure project root is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig

# KV data files to upload (filename -> KV key)
KV_DATA_FILES = {
    "redirect-rules.json": "redirect-rules",
    "ab-splits.json": "ab-splits",
    "ai-referral-patterns.json": "ai-referral-patterns",
    "cro-variants.json": "cro-variants",
}

WORKERS = ["edge-router", "traffic-logger", "variant-server"]


def run_cmd(cmd: list[str], *, dry_run: bool = False) -> dict:
    """Run a shell command and return stdout/stderr/returncode."""
    label = " ".join(cmd)
    if dry_run:
        print(f"  [dry-run] {label}")
        return {"command": label, "returncode": 0, "stdout": "", "stderr": ""}

    print(f"  Running: {label}")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        print(f"  WARNING: command exited {result.returncode}")
        if result.stderr:
            print(f"  stderr: {result.stderr[:500]}")
    return {
        "command": label,
        "returncode": result.returncode,
        "stdout": result.stdout[:2000],
        "stderr": result.stderr[:2000],
    }


def upload_kv_data(namespace_id: str, account_id: str, dry_run: bool) -> list[dict]:
    """Upload each config JSON file to the Cloudflare KV namespace."""
    results = []
    config_dir = PROJECT_ROOT / "config"

    for filename, kv_key in KV_DATA_FILES.items():
        filepath = config_dir / filename
        if not filepath.exists():
            print(f"  Skipping {filename} (not found at {filepath})")
            results.append({"file": filename, "status": "skipped", "reason": "not_found"})
            continue

        print(f"  Uploading {filename} as KV key '{kv_key}'...")
        cmd = [
            "wrangler", "kv:key", "put",
            "--namespace-id", namespace_id,
            kv_key, filepath.read_text(encoding="utf-8"),
        ]
        outcome = run_cmd(cmd, dry_run=dry_run)
        results.append({
            "file": filename,
            "kv_key": kv_key,
            "status": "ok" if outcome["returncode"] == 0 else "error",
            "returncode": outcome["returncode"],
        })

    return results


def deploy_workers(dry_run: bool) -> list[dict]:
    """Run wrangler deploy for each worker."""
    results = []
    workers_dir = PROJECT_ROOT / "workers"

    for worker_name in WORKERS:
        worker_path = workers_dir / worker_name
        if not worker_path.exists():
            print(f"  Skipping worker '{worker_name}' (directory not found)")
            results.append({"worker": worker_name, "status": "skipped", "reason": "not_found"})
            continue

        print(f"  Deploying worker '{worker_name}'...")
        cmd = ["wrangler", "deploy", "--config", str(worker_path / "wrangler.toml")]
        outcome = run_cmd(cmd, dry_run=dry_run)
        results.append({
            "worker": worker_name,
            "status": "ok" if outcome["returncode"] == 0 else "error",
            "returncode": outcome["returncode"],
            "stdout_preview": outcome["stdout"][:300],
        })

    return results


def main():
    parser = argparse.ArgumentParser(description="Deploy Cloudflare Workers with latest config")
    parser.add_argument("--config", default=None, help="Path to site config file")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without executing")
    args = parser.parse_args()

    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    cf_config = config.get("cloudflare", {})
    zone_id = cf_config.get("zone_id", os.environ.get("CF_ZONE_ID", ""))
    account_id = cf_config.get("account_id", os.environ.get("CF_ACCOUNT_ID", ""))
    kv_namespaces = cf_config.get("kv_namespaces", {})
    config_ns = kv_namespaces.get("config", "")

    if not zone_id:
        print("WARNING: No cloudflare.zone_id in config or CF_ZONE_ID env var.")
    if not config_ns:
        print("WARNING: No cloudflare.kv_namespaces.config in config; KV uploads will be skipped.")

    now = datetime.utcnow()
    date_str = now.strftime("%Y-%m-%d")
    print(f"=== Cloudflare Workers Deployment ({date_str}) ===")
    print(f"Zone: {zone_id or '(not set)'}")
    print(f"KV namespace: {config_ns or '(not set)'}")
    print()

    # Step 1: Upload KV data
    kv_results = []
    if config_ns:
        print("--- Uploading KV data ---")
        kv_results = upload_kv_data(config_ns, account_id, dry_run=args.dry_run)
        print()

    # Step 2: Deploy workers
    print("--- Deploying workers ---")
    deploy_results = deploy_workers(dry_run=args.dry_run)
    print()

    # Build deployment record
    record = {
        "timestamp": now.isoformat() + "Z",
        "date": date_str,
        "zone_id": zone_id,
        "kv_namespace": config_ns,
        "dry_run": args.dry_run,
        "kv_uploads": kv_results,
        "worker_deployments": deploy_results,
        "summary": {
            "kv_uploaded": sum(1 for r in kv_results if r.get("status") == "ok"),
            "kv_skipped": sum(1 for r in kv_results if r.get("status") == "skipped"),
            "workers_deployed": sum(1 for r in deploy_results if r.get("status") == "ok"),
            "workers_failed": sum(1 for r in deploy_results if r.get("status") == "error"),
        },
    }

    # Save deployment record
    output_dir = PROJECT_ROOT / "data" / "deployments"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"workers-{date_str}.json"

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2, default=str)
        print(f"Saved deployment record: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save deployment record: {e}")
        sys.exit(1)

    # Exit non-zero if any worker failed
    if record["summary"]["workers_failed"] > 0:
        print("WARNING: Some workers failed to deploy.")
        sys.exit(1)

    print("Deployment complete.")


if __name__ == "__main__":
    main()
