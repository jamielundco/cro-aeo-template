"""WordPress platform adapter using the WP REST API v2.

Authentication is handled via the ``WP_APPLICATION_PASSWORD`` environment
variable, passed as a Bearer token.  The adapter reads ``site_url`` from the
``wordpress`` section of the site configuration.

SEO metadata is managed through Yoast SEO metafields (``_yoast_wpseo_title``
and ``_yoast_wpseo_metadesc``).  JSON-LD schema is stored in a custom post
meta field (``_cro_aeo_schema``).

API reference: https://developer.wordpress.org/rest-api/
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Optional

import requests

from scripts.platforms.base import PlatformAdapter

logger = logging.getLogger(__name__)


class WordPressAdapter(PlatformAdapter):
    """Concrete adapter for WordPress sites via the WP REST API v2."""

    def __init__(self, config: dict) -> None:
        super().__init__(config)

        wp_cfg: dict = config.get("wordpress", {})
        site_url: Optional[str] = wp_cfg.get("site_url")
        if not site_url:
            raise ValueError(
                "wordpress.site_url must be set in site-config.json"
            )

        self.site_url: str = site_url.rstrip("/")
        self._api_base: str = wp_cfg.get(
            "rest_api_base", f"{self.site_url}/wp-json/wp/v2"
        )
        if not self._api_base:
            self._api_base = f"{self.site_url}/wp-json/wp/v2"

        token = os.environ.get("WP_APPLICATION_PASSWORD")
        if not token:
            raise EnvironmentError(
                "WP_APPLICATION_PASSWORD environment variable is not set. "
                "Create a WordPress Application Password and set it as "
                "'user:password' or a base64-encoded token."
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

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict] = None,
        params: Optional[dict] = None,
    ) -> dict | list:
        """Send an HTTP request to the WP REST API.

        Parameters
        ----------
        method:
            HTTP method.
        path:
            API path relative to the base (e.g. ``"/pages/42"``).
        json_body:
            Optional JSON payload.
        params:
            Optional query parameters.

        Returns
        -------
        dict | list
            Parsed JSON response body.

        Raises
        ------
        requests.HTTPError
            On non-2xx responses.
        """
        url = f"{self._api_base}{path}"
        logger.debug("%s %s", method, url)

        response = self._session.request(
            method, url, json=json_body, params=params
        )
        response.raise_for_status()

        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    @staticmethod
    def _content_type_to_endpoint(page_type: str) -> str:
        """Map a generic page type to a WP REST endpoint segment.

        Parameters
        ----------
        page_type:
            Generic type (``"page"``, ``"post"``, ``"article"``).

        Returns
        -------
        str
            The WP REST API endpoint name.
        """
        mapping = {
            "page": "pages",
            "post": "posts",
            "article": "posts",
        }
        return mapping.get(page_type.lower(), page_type.lower())

    # ------------------------------------------------------------------
    # Page CRUD
    # ------------------------------------------------------------------

    def get_page(self, page_id: str) -> dict:
        """Retrieve a WordPress page/post by ID.

        Parameters
        ----------
        page_id:
            Numeric WordPress post/page ID.

        Returns
        -------
        dict
            The WP REST API page object.
        """
        return self._request("GET", f"/pages/{page_id}")

    def create_page(self, title: str, body_html: str, meta: dict) -> dict:
        """Create a new WordPress page.

        Parameters
        ----------
        title:
            Page title.
        body_html:
            HTML content for the page body.
        meta:
            Optional metadata.  Recognised keys: ``meta_title``,
            ``meta_description``, ``status`` (default ``"draft"``).

        Returns
        -------
        dict
            The created page object.
        """
        payload: dict[str, Any] = {
            "title": title,
            "content": body_html,
            "status": meta.get("status", "draft"),
        }

        # Pass Yoast and CRO meta via the meta field
        wp_meta: dict[str, str] = {}
        if meta.get("meta_title"):
            wp_meta["_yoast_wpseo_title"] = meta["meta_title"]
        if meta.get("meta_description"):
            wp_meta["_yoast_wpseo_metadesc"] = meta["meta_description"]
        if wp_meta:
            payload["meta"] = wp_meta

        return self._request("POST", "/pages", json_body=payload)

    def update_page(self, page_id: str, updates: dict) -> dict:
        """Apply partial updates to a WordPress page.

        Parameters
        ----------
        page_id:
            Numeric WordPress page ID.
        updates:
            Fields to update.  Use ``content`` for body HTML,
            ``title`` for the title, etc.

        Returns
        -------
        dict
            The updated page object.
        """
        return self._request("PUT", f"/pages/{page_id}", json_body=updates)

    # ------------------------------------------------------------------
    # SEO metadata (Yoast)
    # ------------------------------------------------------------------

    def update_meta(self, page_id: str, title: str, description: str) -> dict:
        """Update Yoast SEO title and meta description.

        Parameters
        ----------
        page_id:
            Numeric WordPress page ID.
        title:
            New SEO title.
        description:
            New meta description.

        Returns
        -------
        dict
            The updated page object (includes meta in response).
        """
        return self._request(
            "PUT",
            f"/pages/{page_id}",
            json_body={
                "meta": {
                    "_yoast_wpseo_title": title,
                    "_yoast_wpseo_metadesc": description,
                }
            },
        )

    # ------------------------------------------------------------------
    # Structured data (JSON-LD schema)
    # ------------------------------------------------------------------

    def update_schema(self, page_id: str, schema: dict) -> dict:
        """Store JSON-LD schema as a custom meta field on the page.

        The schema is serialised to JSON and stored in the
        ``_cro_aeo_schema`` post meta field.

        Parameters
        ----------
        page_id:
            Numeric WordPress page ID.
        schema:
            JSON-LD schema dictionary.

        Returns
        -------
        dict
            The updated page object.
        """
        return self._request(
            "PUT",
            f"/pages/{page_id}",
            json_body={
                "meta": {
                    "_cro_aeo_schema": json.dumps(schema),
                }
            },
        )

    def get_schema(self, page_id: str) -> dict:
        """Retrieve the JSON-LD schema from the page's meta field.

        Parameters
        ----------
        page_id:
            Numeric WordPress page ID.

        Returns
        -------
        dict
            The parsed JSON-LD schema, or an empty dict if not set.
        """
        page = self.get_page(page_id)
        meta = page.get("meta", {})
        raw = meta.get("_cro_aeo_schema", "")
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            logger.warning(
                "Could not parse _cro_aeo_schema meta for page %s", page_id
            )
            return {}

    # ------------------------------------------------------------------
    # Metafields (post meta)
    # ------------------------------------------------------------------

    def set_metafield(
        self,
        resource_type: str,
        resource_id: str,
        namespace: str,
        key: str,
        value: str,
    ) -> dict:
        """Set a custom post meta field via the WP REST API.

        WordPress does not have a separate namespace concept, so the
        namespace is prefixed to the key (e.g. ``"cro_schema_json"``).

        Parameters
        ----------
        resource_type:
            WordPress content type (``"page"``, ``"post"``).
        resource_id:
            Numeric resource ID.
        namespace:
            Logical namespace (used as key prefix: ``namespace_key``).
        key:
            Meta key.
        value:
            Meta value.

        Returns
        -------
        dict
            The updated resource object.
        """
        endpoint = self._content_type_to_endpoint(resource_type)
        meta_key = f"_{namespace}_{key}" if namespace else f"_{key}"
        return self._request(
            "PUT",
            f"/{endpoint}/{resource_id}",
            json_body={"meta": {meta_key: value}},
        )

    def get_metafields(
        self,
        resource_type: str,
        resource_id: str,
        namespace: str,
    ) -> list:
        """Retrieve post meta fields matching a namespace prefix.

        Parameters
        ----------
        resource_type:
            WordPress content type.
        resource_id:
            Numeric resource ID.
        namespace:
            Logical namespace.  Only meta keys starting with
            ``_{namespace}_`` are returned.

        Returns
        -------
        list[dict]
            List of metafield-like dicts with ``namespace``, ``key``,
            and ``value`` keys for compatibility with the base interface.
        """
        endpoint = self._content_type_to_endpoint(resource_type)
        data = self._request("GET", f"/{endpoint}/{resource_id}")
        meta: dict = data.get("meta", {})

        prefix = f"_{namespace}_"
        results: list[dict] = []
        for meta_key, meta_value in meta.items():
            if meta_key.startswith(prefix):
                results.append(
                    {
                        "namespace": namespace,
                        "key": meta_key[len(prefix):],
                        "value": meta_value,
                    }
                )
        return results

    # ------------------------------------------------------------------
    # Listing
    # ------------------------------------------------------------------

    def list_pages(self, page_type: str = "page") -> list:
        """List all WordPress pages or posts.

        Parameters
        ----------
        page_type:
            ``"page"`` or ``"post"``/``"article"``.

        Returns
        -------
        list[dict]
            List of page/post objects.
        """
        endpoint = self._content_type_to_endpoint(page_type)
        all_items: list[dict] = []
        page_num = 1

        while True:
            batch = self._request(
                "GET",
                f"/{endpoint}",
                params={"per_page": 100, "page": page_num},
            )
            if not isinstance(batch, list) or not batch:
                break
            all_items.extend(batch)
            if len(batch) < 100:
                break
            page_num += 1

        return all_items

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------

    def snapshot_page(self, page_id: str) -> dict:
        """Capture a full snapshot of a WordPress page.

        Parameters
        ----------
        page_id:
            Numeric WordPress page ID.

        Returns
        -------
        dict
            A snapshot dictionary containing the full page object.
        """
        page = self.get_page(page_id)
        return {
            "page": page,
            "meta": page.get("meta", {}),
        }

    def restore_page(self, page_id: str, snapshot: dict) -> dict:
        """Restore a WordPress page from a snapshot.

        Parameters
        ----------
        page_id:
            Numeric WordPress page ID.
        snapshot:
            Snapshot dictionary as returned by :meth:`snapshot_page`.

        Returns
        -------
        dict
            The restored page data.
        """
        page_data = snapshot.get("page", {})

        restore_payload: dict[str, Any] = {}

        # Restore title
        title = page_data.get("title", {})
        if isinstance(title, dict):
            restore_payload["title"] = title.get("rendered", title.get("raw", ""))
        elif isinstance(title, str):
            restore_payload["title"] = title

        # Restore content
        content = page_data.get("content", {})
        if isinstance(content, dict):
            restore_payload["content"] = content.get("raw", content.get("rendered", ""))
        elif isinstance(content, str):
            restore_payload["content"] = content

        # Restore status
        if "status" in page_data:
            restore_payload["status"] = page_data["status"]

        # Restore slug
        if "slug" in page_data:
            restore_payload["slug"] = page_data["slug"]

        # Restore meta fields
        meta = snapshot.get("meta", {})
        if meta:
            restore_payload["meta"] = meta

        return self.update_page(page_id, restore_payload)

    # ------------------------------------------------------------------
    # Internal linking
    # ------------------------------------------------------------------

    def add_internal_link(
        self,
        source_page_id: str,
        target_url: str,
        anchor_text: str,
    ) -> dict:
        """Append an internal link to the page body.

        Parameters
        ----------
        source_page_id:
            Numeric WordPress page ID.
        target_url:
            URL the link should point to.
        anchor_text:
            Visible link text.

        Returns
        -------
        dict
            The updated page object.
        """
        page = self.get_page(source_page_id)
        content = page.get("content", {})
        if isinstance(content, dict):
            body = content.get("raw", content.get("rendered", ""))
        else:
            body = str(content)

        link_html = f'<p><a href="{target_url}">{anchor_text}</a></p>'
        updated_body = f"{body}\n{link_html}"
        return self.update_page(source_page_id, {"content": updated_body})

    def remove_internal_link(
        self,
        source_page_id: str,
        target_url: str,
    ) -> dict:
        """Remove all links to *target_url* from the page body.

        Parameters
        ----------
        source_page_id:
            Numeric WordPress page ID.
        target_url:
            The URL to remove links for.

        Returns
        -------
        dict
            The updated page object.
        """
        page = self.get_page(source_page_id)
        content = page.get("content", {})
        if isinstance(content, dict):
            body = content.get("raw", content.get("rendered", ""))
        else:
            body = str(content)

        escaped_url = re.escape(target_url)

        # Remove <p> wrappers that contain only the link
        body = re.sub(
            rf'<p>\s*<a\s+[^>]*href="{escaped_url}"[^>]*>.*?</a>\s*</p>',
            "",
            body,
            flags=re.IGNORECASE | re.DOTALL,
        )
        # Remove standalone <a> tags with this URL
        body = re.sub(
            rf'<a\s+[^>]*href="{escaped_url}"[^>]*>.*?</a>',
            "",
            body,
            flags=re.IGNORECASE | re.DOTALL,
        )

        return self.update_page(source_page_id, {"content": body.strip()})
