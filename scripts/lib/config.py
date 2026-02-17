"""Shared configuration loader for CRO/AEO automation scripts.

All scripts should import this module to access site-config.json values.
The config path defaults to ``config/site-config.json`` relative to the
repository root, but can be overridden with the ``SITE_CONFIG_PATH``
environment variable.

Usage::

    from scripts.lib.config import load_config, get_platform, get_threshold

    cfg = load_config()
    platform = get_platform()
    min_sessions = get_threshold("min_sessions", 50)
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Module-level cache
# ---------------------------------------------------------------------------
_config: Optional[dict] = None

# Repository root is three levels up from this file:
#   scripts/lib/config.py -> scripts/lib -> scripts -> repo root
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_CONFIG_PATH = _REPO_ROOT / "config" / "site-config.json"


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

_REQUIRED_TOP_LEVEL_FIELDS = ("site_name", "domain", "platform", "ga4", "gsc")

_PLATFORM_REQUIRED_FIELDS: dict[str, list[tuple[str, str]]] = {
    # (section_key, field_key) pairs
    "shopify": [("shopify", "store_domain")],
    "wordpress": [("wordpress", "site_url")],
}


class ConfigError(Exception):
    """Raised when the site configuration is missing or invalid."""


def _validate_required_fields(config: dict) -> None:
    """Ensure all mandatory top-level keys are present and non-empty.

    Parameters
    ----------
    config:
        The parsed site-config dictionary.

    Raises
    ------
    ConfigError
        If any required field is missing or ``None``.
    """
    missing = [f for f in _REQUIRED_TOP_LEVEL_FIELDS if not config.get(f)]
    if missing:
        raise ConfigError(
            f"site-config.json is missing required fields: {', '.join(missing)}"
        )

    # Platform-specific validation
    platform = config["platform"].lower()
    for section_key, field_key in _PLATFORM_REQUIRED_FIELDS.get(platform, []):
        section = config.get(section_key)
        if not isinstance(section, dict) or not section.get(field_key):
            raise ConfigError(
                f"Platform '{platform}' requires '{section_key}.{field_key}' "
                f"to be set in site-config.json"
            )


# ---------------------------------------------------------------------------
# Core loader
# ---------------------------------------------------------------------------

def load_config(*, force_reload: bool = False) -> dict:
    """Load and return the site configuration dictionary.

    The configuration is read once and cached for the lifetime of the
    process.  Pass ``force_reload=True`` to re-read from disk (useful in
    tests or after programmatic edits).

    Parameters
    ----------
    force_reload:
        If ``True``, bypass the module-level cache and re-read the file.

    Returns
    -------
    dict
        The parsed site-config.json contents.

    Raises
    ------
    ConfigError
        If the file cannot be found, parsed, or fails validation.
    """
    global _config

    if _config is not None and not force_reload:
        return _config

    config_path_str = os.environ.get("SITE_CONFIG_PATH")
    config_path = Path(config_path_str) if config_path_str else _DEFAULT_CONFIG_PATH

    if not config_path.is_file():
        raise ConfigError(f"Configuration file not found: {config_path}")

    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            config = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {config_path}: {exc}") from exc

    _validate_required_fields(config)

    _config = config
    return _config


# ---------------------------------------------------------------------------
# Convenience accessors
# ---------------------------------------------------------------------------

def get_platform() -> str:
    """Return the normalised platform identifier (e.g. ``'shopify'``).

    Returns
    -------
    str
        Lowercase platform string from the loaded config.
    """
    return load_config()["platform"].lower()


def get_threshold(key: str, default: Any = None) -> Any:
    """Look up a value in the ``thresholds`` section of the config.

    Parameters
    ----------
    key:
        Threshold key name (e.g. ``'min_sessions'``).
    default:
        Value to return when the key is absent.  Defaults to ``None``.

    Returns
    -------
    Any
        The threshold value or *default*.
    """
    return load_config().get("thresholds", {}).get(key, default)


def get_cap(key: str, default: Any = None) -> Any:
    """Look up a value in the ``weekly_caps`` section of the config.

    Parameters
    ----------
    key:
        Cap key name (e.g. ``'new_pages'``).
    default:
        Value to return when the key is absent.  Defaults to ``None``.

    Returns
    -------
    Any
        The cap value or *default*.
    """
    return load_config().get("weekly_caps", {}).get(key, default)


def get_ga4_config() -> dict:
    """Return the ``ga4`` section of the site config.

    Returns
    -------
    dict
        GA4 configuration dictionary.
    """
    return load_config().get("ga4", {})


def get_gsc_config() -> dict:
    """Return the ``gsc`` (Google Search Console) section of the site config.

    Returns
    -------
    dict
        GSC configuration dictionary.
    """
    return load_config().get("gsc", {})


def get_platform_config() -> dict:
    """Return the configuration section for the active platform.

    For example, if ``platform`` is ``'shopify'``, this returns the
    ``config["shopify"]`` dictionary.

    Returns
    -------
    dict
        Platform-specific configuration dictionary.
    """
    cfg = load_config()
    platform = cfg["platform"].lower()
    return cfg.get(platform, {})
