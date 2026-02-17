#!/usr/bin/env python3
"""
Validates site-config.json and checks environment/secrets readiness.
Run locally or in CI before first workflow execution.

Usage:
    python scripts/setup/validate-config.py
"""

import json
import os
import sys
from pathlib import Path


def main():
    config_path = Path("config/site-config.json")
    if not config_path.exists():
        print("ERROR: config/site-config.json not found")
        print("  Make sure you're running from the repo root directory.")
        sys.exit(1)

    with open(config_path) as f:
        config = json.load(f)

    errors = []
    warnings = []

    # Required fields
    for field in ["site_name", "domain", "platform"]:
        if not config.get(field):
            errors.append(f"Missing required field: {field}")

    # GA4
    ga4 = config.get("ga4", {})
    if not ga4.get("property_id") or ga4["property_id"] == "properties/XXXXXXXXX":
        errors.append("Missing or placeholder ga4.property_id")
    if not ga4.get("conversion_events"):
        warnings.append("No ga4.conversion_events defined — using defaults [add_to_cart, begin_checkout, purchase]")

    # GSC
    gsc = config.get("gsc", {})
    if not gsc.get("site_url") or "yourdomain" in gsc.get("site_url", ""):
        errors.append("Missing or placeholder gsc.site_url")
    if not gsc.get("brand_terms"):
        warnings.append("No gsc.brand_terms — brand query filtering disabled")

    # Platform-specific
    platform = config.get("platform")
    if platform not in ["shopify", "wordpress", "custom"]:
        errors.append(f"Unsupported platform: {platform}. Must be shopify, wordpress, or custom")

    if platform == "shopify":
        shop = config.get("shopify", {})
        if not shop.get("store_domain") or "your-store" in shop.get("store_domain", ""):
            errors.append("Missing or placeholder shopify.store_domain")
        _check_secret("SHOPIFY_ADMIN_API_TOKEN", errors, warnings)
    elif platform == "wordpress":
        wp = config.get("wordpress", {})
        if not wp.get("site_url"):
            errors.append("Missing wordpress.site_url")
        _check_secret("WP_APPLICATION_PASSWORD", errors, warnings)
    elif platform == "custom":
        custom = config.get("custom", {})
        if not custom.get("endpoints"):
            warnings.append("No custom.endpoints configured — platform operations will fail")

    # Core secrets
    _check_secret("GA4_SERVICE_ACCOUNT_JSON", errors, warnings)
    _check_secret("GSC_SERVICE_ACCOUNT_JSON", errors, warnings)

    # Optional services
    if config.get("cloudflare", {}).get("workers_enabled"):
        _check_secret("CLOUDFLARE_API_TOKEN", errors, warnings)
        _check_secret("CLOUDFLARE_ACCOUNT_ID", errors, warnings)
        cf = config.get("cloudflare", {})
        kv = cf.get("kv_namespaces", {})
        if kv.get("cro_rules") == "CRO_RULES_NAMESPACE_ID":
            warnings.append("cloudflare.kv_namespaces.cro_rules is still placeholder")

    if config.get("bing", {}).get("api_enabled"):
        _check_secret("BING_WMT_API_KEY", errors, warnings)

    if config.get("indexnow", {}).get("enabled"):
        if config["indexnow"].get("key") == "your-indexnow-key":
            warnings.append("indexnow.key is still placeholder")

    # Thresholds sanity
    thresholds = config.get("thresholds", {})
    if thresholds.get("catastrophic_traffic_drop_pct", 50) < 20:
        warnings.append("catastrophic_traffic_drop_pct is very low (<20%) — may trigger false alerts")
    if thresholds.get("measurement_window_days", 14) < 7:
        warnings.append("measurement_window_days < 7 — may not have enough data for evaluation")

    # Weekly caps sanity
    caps = config.get("weekly_caps", {})
    if caps.get("new_pages", 3) > 10:
        warnings.append(f"weekly_caps.new_pages is {caps['new_pages']} — consider starting lower")

    # Domain consistency
    domain = config.get("domain", "")
    if domain and "yourdomain" in domain:
        errors.append("domain is still placeholder 'yourdomain.com'")

    # Competitors
    competitors = config.get("competitors", [])
    if not competitors or competitors == ["competitor1.com", "competitor2.com"]:
        warnings.append("competitors list is empty or placeholder — AI citation gap analysis won't classify competitors")

    # Report
    print(f"\n{'=' * 60}")
    print(f"  Config Validation: {config.get('site_name', 'Unknown')}")
    print(f"  Platform: {platform}")
    print(f"  Domain: {config.get('domain', 'Not set')}")
    print(f"{'=' * 60}\n")

    if errors:
        print(f"ERRORS ({len(errors)}):")
        for e in errors:
            print(f"  x {e}")

    if warnings:
        print(f"\nWARNINGS ({len(warnings)}):")
        for w in warnings:
            print(f"  ! {w}")

    if not errors and not warnings:
        print("  All checks passed — configuration is valid and ready.\n")
    elif not errors:
        print(f"\n  Configuration valid with {len(warnings)} warning(s).\n")
        print("  Warnings are non-blocking but should be reviewed.\n")

    if errors:
        print(f"\n  {len(errors)} error(s) must be fixed before proceeding.\n")
        sys.exit(1)
    else:
        sys.exit(0)


def _check_secret(name: str, errors: list, warnings: list):
    """In CI, secrets are env vars. Locally, just warn."""
    if os.environ.get("CI"):
        if not os.environ.get(name):
            errors.append(f"Missing secret: {name}")
    else:
        # Locally we can't check GitHub Secrets — just note it
        if not os.environ.get(name):
            warnings.append(f"Secret {name} not in environment (expected in GitHub Secrets)")


if __name__ == "__main__":
    main()
