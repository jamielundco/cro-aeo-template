"""Custom/webhook-based platform adapter for headless CMS or generic REST APIs.

This adapter reads endpoint URLs from ``config["custom"]["endpoints"]`` and
dispatches each operation as an HTTP request to the corresponding endpoint.
If an endpoint is not configured, the method raises :class:`NotImplementedError`
with a descriptive message explaining which endpoint key is needed.

Authentication is handled via the ``CUSTOM_API_TOKEN`` environment variable,
sent as a Bearer token in the ``Authorization`` header.

Example ``custom`` config section in site-config.json::

    "custom": {
        "endpoints": {
            "get_page":           "https://api.example.com/pages/{page_id}",
            "create_page":        "https://api.example.com/pages",
            "update_page":        "https://api.example.com/pages/{page_id}",
            "update_meta":        "https://api.example.com/pages/{page_id}/meta",
            "update_schema":      "https://api.example.com/pages/{page_id}/schema",
            "get_schema":         "https://api.example.com/pages/{page_id}/schema",
            "set_metafield":      "https://api.example.com/metafields/{resource_type}/{resource_id}",
            "get_metafields":     "https://api.example.com/metafields/{resource_type}/{resource_id}",
            "list_pages":         "https://api.example.com/pages",
            "snapshot_page":      "https://api.example.com/pages/{page_id}/snapshot",
            "restore_page":       "https://api.example.com/pages/{page_id}/restore",
            "add_internal_link":  "https://api.example.com/pages/{page_id}/links",
            "remove_internal_link": "https://api.example.com/pages/{page_id}/links"
        }
    }
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Optional

import requests

from scripts.platforms.base import PlatformAdapter

logger = logging.getLogger(__name__)


class CustomAdapter(PlatformAdapter):
    """Webhook-based adapter for headless CMS or any REST API."""

    def __init__(self, config: dict) -> None:
        super().__init__(config)

        custom_cfg: dict = config.get("custom", {})
        self.endpoints: dict[str, str] = custom_cfg.get("endpoints", {})

        token = os.environ.get("CUSTOM_API_TOKEN")
        if not token:
            raise EnvironmentError(
                "CUSTOM_API_TOKEN environment variable is not set. "
                "Set the API token for your custom CMS / headless API."
            )

        self._session = requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_endpoint(self, operation: str) -> str:
        """Return the configured URL for *operation*, or raise.

        Parameters
        ----------
        operation:
            The logical operation name matching a key in the
            ``endpoints`` dictionary (e.g. ``"get_page"``).

        Returns
        -------
        str
            The endpoint URL template.

        Raises
        ------
        NotImplementedError
            If the endpoint is not configured.
        """
        url = self.endpoints.get(operation)
        if not url:
            raise NotImplementedError(
                f"The '{operation}' endpoint is not configured in "
                f"site-config.json under custom.endpoints. "
                f"Add a '{operation}' key with the target URL to enable "
                f"this operation."
            )
        return url

    def _request(
        self,
        method: str,
        url: str,
        *,
        json_body: Optional[dict] = None,
        params: Optional[dict] = None,
    ) -> dict | list:
        """Send an HTTP request to a custom API endpoint.

        Parameters
        ----------
        method:
            HTTP method.
        url:
            Fully-resolved endpoint URL.
        json_body:
            Optional JSON payload.
        params:
            Optional query parameters.

        Returns
        -------
        dict | list
            Parsed JSON response.

        Raises
        ------
        requests.HTTPError
            On non-2xx responses.
        """
        logger.debug("%s %s", method, url)
        response = self._session.request(
            method, url, json=json_body, params=params
        )
        response.raise_for_status()

        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    # ------------------------------------------------------------------
    # Page CRUD
    # ------------------------------------------------------------------

    def get_page(self, page_id: str) -> dict:
        """Retrieve a page from the custom API.

        Parameters
        ----------
        page_id:
            Platform-specific page identifier.

        Returns
        -------
        dict
            The page data.

        Raises
        ------
        NotImplementedError
            If the ``get_page`` endpoint is not configured.
        """
        url = self._get_endpoint("get_page").format(page_id=page_id)
        return self._request("GET", url)

    def create_page(self, title: str, body_html: str, meta: dict) -> dict:
        """Create a new page via the custom API.

        Parameters
        ----------
        title:
            Page title.
        body_html:
            HTML body content.
        meta:
            Additional metadata dictionary.

        Returns
        -------
        dict
            The created page data.

        Raises
        ------
        NotImplementedError
            If the ``create_page`` endpoint is not configured.
        """
        url = self._get_endpoint("create_page")
        payload: dict[str, Any] = {
            "title": title,
            "body_html": body_html,
            "meta": meta,
        }
        return self._request("POST", url, json_body=payload)

    def update_page(self, page_id: str, updates: dict) -> dict:
        """Update a page via the custom API.

        Parameters
        ----------
        page_id:
            Platform-specific page identifier.
        updates:
            Fields to update.

        Returns
        -------
        dict
            The updated page data.

        Raises
        ------
        NotImplementedError
            If the ``update_page`` endpoint is not configured.
        """
        url = self._get_endpoint("update_page").format(page_id=page_id)
        return self._request("PUT", url, json_body=updates)

    # ------------------------------------------------------------------
    # SEO metadata
    # ------------------------------------------------------------------

    def update_meta(self, page_id: str, title: str, description: str) -> dict:
        """Update SEO metadata via the custom API.

        Parameters
        ----------
        page_id:
            Platform-specific page identifier.
        title:
            New SEO title.
        description:
            New meta description.

        Returns
        -------
        dict
            Confirmation or updated metadata.

        Raises
        ------
        NotImplementedError
            If the ``update_meta`` endpoint is not configured.
        """
        url = self._get_endpoint("update_meta").format(page_id=page_id)
        payload = {"title": title, "description": description}
        return self._request("PUT", url, json_body=payload)

    # ------------------------------------------------------------------
    # Structured data (JSON-LD schema)
    # ------------------------------------------------------------------

    def update_schema(self, page_id: str, schema: dict) -> dict:
        """Set or replace JSON-LD schema via the custom API.

        Parameters
        ----------
        page_id:
            Platform-specific page identifier.
        schema:
            JSON-LD schema dictionary.

        Returns
        -------
        dict
            Confirmation or the stored schema.

        Raises
        ------
        NotImplementedError
            If the ``update_schema`` endpoint is not configured.
        """
        url = self._get_endpoint("update_schema").format(page_id=page_id)
        return self._request("PUT", url, json_body={"schema": schema})

    def get_schema(self, page_id: str) -> dict:
        """Retrieve JSON-LD schema from the custom API.

        Parameters
        ----------
        page_id:
            Platform-specific page identifier.

        Returns
        -------
        dict
            The JSON-LD schema dictionary, or an empty dict.

        Raises
        ------
        NotImplementedError
            If the ``get_schema`` endpoint is not configured.
        """
        url = self._get_endpoint("get_schema").format(page_id=page_id)
        result = self._request("GET", url)
        return result if isinstance(result, dict) else {}

    # ------------------------------------------------------------------
    # Metafields
    # ------------------------------------------------------------------

    def set_metafield(
        self,
        resource_type: str,
        resource_id: str,
        namespace: str,
        key: str,
        value: str,
    ) -> dict:
        """Create or update a metafield via the custom API.

        Parameters
        ----------
        resource_type:
            The type of resource.
        resource_id:
            The resource's unique identifier.
        namespace:
            Metafield namespace.
        key:
            Metafield key.
        value:
            Metafield value.

        Returns
        -------
        dict
            The created or updated metafield.

        Raises
        ------
        NotImplementedError
            If the ``set_metafield`` endpoint is not configured.
        """
        url = self._get_endpoint("set_metafield").format(
            resource_type=resource_type,
            resource_id=resource_id,
        )
        payload = {
            "namespace": namespace,
            "key": key,
            "value": value,
        }
        return self._request("POST", url, json_body=payload)

    def get_metafields(
        self,
        resource_type: str,
        resource_id: str,
        namespace: str,
    ) -> list:
        """List metafields via the custom API.

        Parameters
        ----------
        resource_type:
            The type of resource.
        resource_id:
            The resource's unique identifier.
        namespace:
            Metafield namespace to filter by.

        Returns
        -------
        list[dict]
            List of metafield dictionaries.

        Raises
        ------
        NotImplementedError
            If the ``get_metafields`` endpoint is not configured.
        """
        url = self._get_endpoint("get_metafields").format(
            resource_type=resource_type,
            resource_id=resource_id,
        )
        result = self._request("GET", url, params={"namespace": namespace})
        return result if isinstance(result, list) else []

    # ------------------------------------------------------------------
    # Listing
    # ------------------------------------------------------------------

    def list_pages(self, page_type: str = "page") -> list:
        """List all pages via the custom API.

        Parameters
        ----------
        page_type:
            Content type to list.

        Returns
        -------
        list[dict]
            List of page dictionaries.

        Raises
        ------
        NotImplementedError
            If the ``list_pages`` endpoint is not configured.
        """
        url = self._get_endpoint("list_pages")
        result = self._request("GET", url, params={"type": page_type})
        return result if isinstance(result, list) else []

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------

    def snapshot_page(self, page_id: str) -> dict:
        """Capture a page snapshot via the custom API.

        Parameters
        ----------
        page_id:
            Platform-specific page identifier.

        Returns
        -------
        dict
            A serialisable snapshot dictionary.

        Raises
        ------
        NotImplementedError
            If the ``snapshot_page`` endpoint is not configured.
        """
        url = self._get_endpoint("snapshot_page").format(page_id=page_id)
        return self._request("GET", url)

    def restore_page(self, page_id: str, snapshot: dict) -> dict:
        """Restore a page from a snapshot via the custom API.

        Parameters
        ----------
        page_id:
            Platform-specific page identifier.
        snapshot:
            Snapshot dictionary as returned by :meth:`snapshot_page`.

        Returns
        -------
        dict
            The restored page data.

        Raises
        ------
        NotImplementedError
            If the ``restore_page`` endpoint is not configured.
        """
        url = self._get_endpoint("restore_page").format(page_id=page_id)
        return self._request("POST", url, json_body=snapshot)

    # ------------------------------------------------------------------
    # Internal linking
    # ------------------------------------------------------------------

    def add_internal_link(
        self,
        source_page_id: str,
        target_url: str,
        anchor_text: str,
    ) -> dict:
        """Add an internal link via the custom API.

        Parameters
        ----------
        source_page_id:
            The page to which the link will be added.
        target_url:
            URL the link should point to.
        anchor_text:
            Visible link text.

        Returns
        -------
        dict
            Confirmation or updated page data.

        Raises
        ------
        NotImplementedError
            If the ``add_internal_link`` endpoint is not configured.
        """
        url = self._get_endpoint("add_internal_link").format(
            page_id=source_page_id
        )
        payload = {
            "target_url": target_url,
            "anchor_text": anchor_text,
        }
        return self._request("POST", url, json_body=payload)

    def remove_internal_link(
        self,
        source_page_id: str,
        target_url: str,
    ) -> dict:
        """Remove an internal link via the custom API.

        Parameters
        ----------
        source_page_id:
            The page from which the link will be removed.
        target_url:
            The URL to remove links for.

        Returns
        -------
        dict
            Confirmation or updated page data.

        Raises
        ------
        NotImplementedError
            If the ``remove_internal_link`` endpoint is not configured.
        """
        url = self._get_endpoint("remove_internal_link").format(
            page_id=source_page_id
        )
        return self._request("DELETE", url, json_body={"target_url": target_url})
