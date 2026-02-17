"""Platform adapter factory.

Provides :func:`get_adapter` which returns a concrete
:class:`~scripts.platforms.base.PlatformAdapter` instance for the
platform specified in the site configuration.

Usage::

    from scripts.lib.config import load_config
    from scripts.platforms import get_adapter

    config = load_config()
    adapter = get_adapter(config)
    pages = adapter.list_pages()
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from scripts.platforms.shopify_adapter import ShopifyAdapter
from scripts.platforms.wordpress_adapter import WordPressAdapter
from scripts.platforms.custom_adapter import CustomAdapter

if TYPE_CHECKING:
    from scripts.platforms.base import PlatformAdapter

_ADAPTER_MAP: dict[str, type] = {
    "shopify": ShopifyAdapter,
    "wordpress": WordPressAdapter,
    "custom": CustomAdapter,
}


def get_adapter(config: dict) -> "PlatformAdapter":
    """Instantiate and return the correct platform adapter.

    Parameters
    ----------
    config:
        The full site-config dictionary (as returned by
        :func:`scripts.lib.config.load_config`).

    Returns
    -------
    PlatformAdapter
        A concrete adapter for the configured platform.

    Raises
    ------
    ValueError
        If the ``platform`` value in *config* is not supported.
    """
    platform = config.get("platform", "").lower()
    adapter_cls = _ADAPTER_MAP.get(platform)
    if adapter_cls is None:
        supported = ", ".join(sorted(_ADAPTER_MAP))
        raise ValueError(
            f"Unsupported platform '{platform}'. "
            f"Supported platforms: {supported}"
        )
    return adapter_cls(config)
