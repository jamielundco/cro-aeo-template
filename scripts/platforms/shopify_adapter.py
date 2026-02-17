"""Shopify platform adapter using the Admin REST API.

Authentication is handled via the ``SHOPIFY_ADMIN_API_TOKEN`` environment
variable.  The adapter reads ``store_domain``, ``metafield_namespace``, and
``blog_handle`` from the ``shopify`` section of the site configuration.

API reference: https://shopify.dev/docs/api/admin-rest
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Optional

import requests

from scripts.platforms.base import PlatformAdapter

logger = logging.getLogger(__name__)

_API_VERSION = "2024-01"
_RATE_LIMIT_DELAY = 0.5  # seconds between consecutive requests


class ShopifyAdapter(PlatformAdapter):
    """Concrete adapter for Shopify stores via the Admin REST API."""

    def __init__(self, config: dict) -> None:
        super().__init__(config)

        shopify_cfg: dict = config.get("shopify", {})
        self.store_domain: str = shopify_cfg["store_domain"]
        self.metafield_namespace: str = shopify_cfg.get("metafield_namespace", "cro")

        content_types = shopify_cfg.get("content_types", {})
        self.blog_handle: str = content_types.get("blog_handle", "news")

        token = os.environ.get("SHOPIFY_ADMIN_API_TOKEN")
        if not token:
            raise EnvironmentError(
                "SHOPIFY_ADMIN_API_TOKEN environment variable is not set. "
                "Create a Shopify custom app with the required scopes and "
                "set the Admin API access token."
            )

        self._base_url = (
            f"https://{self.store_domain}/admin/api/{_API_VERSION}"
        )
        self._session = requests.Session()
        self._session.headers.update(
            {
                "X-Shopify-Access-Token": token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )
        self._last_request_time: float = 0.0

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _throttle(self) -> None:
        """Enforce a minimum delay between consecutive API requests."""
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < _RATE_LIMIT_DELAY:
            time.sleep(_RATE_LIMIT_DELAY - elapsed)

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict] = None,
        params: Optional[dict] = None,
    ) -> dict | list:
        """Send an HTTP request to the Shopify Admin API.

        Parameters
        ----------
        method:
            HTTP method (``"GET"``, ``"POST"``, ``"PUT"``, ``"DELETE"``).
        path:
            API path **without** the base URL (e.g. ``"/pages/123.json"``).
        json_body:
            Optional JSON payload for POST/PUT requests.
        params:
            Optional query parameters.

        Returns
        -------
        dict | list
            Parsed JSON response body.

        Raises
        ------
        requests.HTTPError
            On 4xx/5xx responses.
        """
        self._throttle()
        url = f"{self._base_url}{path}"
        logger.debug("%s %s", method, url)

        response = self._session.request(
            method, url, json=json_body, params=params
        )
        self._last_request_time = time.monotonic()

        # Shopify may return 429 with a Retry-After header
        if response.status_code == 429:
            retry_after = float(response.headers.get("Retry-After", "2"))
            logger.warning("Rate limited by Shopify; retrying after %.1fs", retry_after)
            time.sleep(retry_after)
            response = self._session.request(
                method, url, json=json_body, params=params
            )
            self._last_request_time = time.monotonic()

        response.raise_for_status()

        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def _resolve_blog_id(self) -> str:
        """Look up the blog ID for the configured blog handle.

        Returns
        -------
        str
            The numeric blog ID.

        Raises
        ------
        ValueError
            If the blog handle cannot be found.
        """
        data = self._request("GET", "/blogs.json")
        for blog in data.get("blogs", []):
            if blog.get("handle") == self.blog_handle:
                return str(blog["id"])
        raise ValueError(
            f"Blog with handle '{self.blog_handle}' not found on "
            f"{self.store_domain}"
        )

    # ------------------------------------------------------------------
    # Page CRUD
    # ------------------------------------------------------------------

    def get_page(self, page_id: str) -> dict:
        """Retrieve a Shopify page by ID.

        Parameters
        ----------
        page_id:
            Numeric Shopify page ID.

        Returns
        -------
        dict
            The ``page`` object from the Shopify response.
        """
        data = self._request("GET", f"/pages/{page_id}.json")
        return data.get("page", data)

    def create_page(self, title: str, body_html: str, meta: dict) -> dict:
        """Create a new Shopify page.

        Parameters
        ----------
        title:
            Page title.
        body_html:
            HTML body content.
        meta:
            Optional metadata.  Recognised keys: ``meta_title``,
            ``meta_description``, ``published`` (bool).

        Returns
        -------
        dict
            The created ``page`` object.
        """
        page_payload: dict[str, Any] = {
            "title": title,
            "body_html": body_html,
            "published": meta.get("published", True),
        }

        # Shopify uses metafields for SEO title/description
        metafields: list[dict] = []
        if meta.get("meta_title"):
            metafields.append(
                {
                    "namespace": "global",
                    "key": "title_tag",
                    "value": meta["meta_title"],
                    "type": "single_line_text_field",
                }
            )
        if meta.get("meta_description"):
            metafields.append(
                {
                    "namespace": "global",
                    "key": "description_tag",
                    "value": meta["meta_description"],
                    "type": "single_line_text_field",
                }
            )
        if metafields:
            page_payload["metafields"] = metafields

        data = self._request("POST", "/pages.json", json_body={"page": page_payload})
        return data.get("page", data)

    def update_page(self, page_id: str, updates: dict) -> dict:
        """Update an existing Shopify page.

        Parameters
        ----------
        page_id:
            Numeric Shopify page ID.
        updates:
            Fields to update (e.g. ``{"title": "...", "body_html": "..."}``).

        Returns
        -------
        dict
            The updated ``page`` object.
        """
        payload = {"page": {"id": int(page_id), **updates}}
        data = self._request("PUT", f"/pages/{page_id}.json", json_body=payload)
        return data.get("page", data)

    # ------------------------------------------------------------------
    # SEO metadata
    # ------------------------------------------------------------------

    def update_meta(self, page_id: str, title: str, description: str) -> dict:
        """Update SEO title and description via Shopify metafields.

        Shopify stores SEO overrides in the ``global.title_tag`` and
        ``global.description_tag`` metafields.

        Parameters
        ----------
        page_id:
            Numeric Shopify page ID.
        title:
            New SEO title.
        description:
            New meta description.

        Returns
        -------
        dict
            Summary of updated metafields.
        """
        results: dict[str, Any] = {}

        results["title_tag"] = self.set_metafield(
            resource_type="page",
            resource_id=page_id,
            namespace="global",
            key="title_tag",
            value=title,
        )
        results["description_tag"] = self.set_metafield(
            resource_type="page",
            resource_id=page_id,
            namespace="global",
            key="description_tag",
            value=description,
        )
        return results

    # ------------------------------------------------------------------
    # Structured data (JSON-LD schema)
    # ------------------------------------------------------------------

    def update_schema(self, page_id: str, schema: dict) -> dict:
        """Store JSON-LD schema in a metafield on the page.

        The schema is serialised to JSON and stored in the configured
        CRO namespace under the key ``schema_json``.

        Parameters
        ----------
        page_id:
            Numeric Shopify page ID.
        schema:
            JSON-LD schema dictionary.

        Returns
        -------
        dict
            The created/updated metafield.
        """
        return self.set_metafield(
            resource_type="page",
            resource_id=page_id,
            namespace=self.metafield_namespace,
            key="schema_json",
            value=json.dumps(schema),
        )

    def get_schema(self, page_id: str) -> dict:
        """Retrieve the JSON-LD schema stored in a metafield.

        Parameters
        ----------
        page_id:
            Numeric Shopify page ID.

        Returns
        -------
        dict
            The parsed JSON-LD schema, or an empty dict if not set.
        """
        metafields = self.get_metafields(
            resource_type="page",
            resource_id=page_id,
            namespace=self.metafield_namespace,
        )
        for mf in metafields:
            if mf.get("key") == "schema_json":
                try:
                    return json.loads(mf["value"])
                except (json.JSONDecodeError, KeyError):
                    logger.warning(
                        "Could not parse schema_json metafield for page %s",
                        page_id,
                    )
                    return {}
        return {}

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
        """Create or update a metafield on a Shopify resource.

        If a metafield with the same ``namespace`` and ``key`` already
        exists on the resource it will be updated; otherwise a new one is
        created.

        Parameters
        ----------
        resource_type:
            Shopify resource type (e.g. ``"page"``, ``"product"``).
        resource_id:
            Numeric resource ID.
        namespace:
            Metafield namespace.
        key:
            Metafield key.
        value:
            Metafield value.

        Returns
        -------
        dict
            The metafield object.
        """
        # Check for existing metafield to determine create vs. update
        existing = self.get_metafields(resource_type, resource_id, namespace)
        existing_mf = next(
            (mf for mf in existing if mf.get("key") == key), None
        )

        metafield_payload: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "value": value,
            "type": "single_line_text_field",
        }

        resource_plural = self._pluralise_resource(resource_type)

        if existing_mf:
            mf_id = existing_mf["id"]
            data = self._request(
                "PUT",
                f"/{resource_plural}/{resource_id}/metafields/{mf_id}.json",
                json_body={"metafield": metafield_payload},
            )
        else:
            data = self._request(
                "POST",
                f"/{resource_plural}/{resource_id}/metafields.json",
                json_body={"metafield": metafield_payload},
            )

        return data.get("metafield", data)

    def get_metafields(
        self,
        resource_type: str,
        resource_id: str,
        namespace: str,
    ) -> list:
        """List metafields on a resource filtered by namespace.

        Parameters
        ----------
        resource_type:
            Shopify resource type.
        resource_id:
            Numeric resource ID.
        namespace:
            Metafield namespace to filter by.

        Returns
        -------
        list[dict]
            List of metafield dictionaries.
        """
        resource_plural = self._pluralise_resource(resource_type)
        data = self._request(
            "GET",
            f"/{resource_plural}/{resource_id}/metafields.json",
            params={"namespace": namespace},
        )
        return data.get("metafields", [])

    @staticmethod
    def _pluralise_resource(resource_type: str) -> str:
        """Convert a singular resource type to its Shopify REST plural.

        Parameters
        ----------
        resource_type:
            Singular resource name (e.g. ``"page"``).

        Returns
        -------
        str
            Pluralised name (e.g. ``"pages"``).
        """
        resource = resource_type.lower()
        if resource.endswith("s"):
            return resource
        return f"{resource}s"

    # ------------------------------------------------------------------
    # Listing
    # ------------------------------------------------------------------

    def list_pages(self, page_type: str = "page") -> list:
        """List all pages or articles on the store.

        Parameters
        ----------
        page_type:
            ``"page"`` for Shopify pages, ``"article"`` for blog articles.

        Returns
        -------
        list[dict]
            List of page/article dictionaries.
        """
        if page_type == "article":
            blog_id = self._resolve_blog_id()
            data = self._request(
                "GET",
                f"/blogs/{blog_id}/articles.json",
                params={"limit": 250},
            )
            return data.get("articles", [])

        data = self._request("GET", "/pages.json", params={"limit": 250})
        return data.get("pages", [])

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------

    def snapshot_page(self, page_id: str) -> dict:
        """Capture a full snapshot of a Shopify page including metafields.

        The snapshot contains the page object plus all metafields in the
        configured CRO namespace.

        Parameters
        ----------
        page_id:
            Numeric Shopify page ID.

        Returns
        -------
        dict
            A dictionary with ``page`` and ``metafields`` keys.
        """
        page = self.get_page(page_id)
        metafields = self.get_metafields(
            resource_type="page",
            resource_id=page_id,
            namespace=self.metafield_namespace,
        )
        return {
            "page": page,
            "metafields": metafields,
        }

    def restore_page(self, page_id: str, snapshot: dict) -> dict:
        """Restore a Shopify page from a previously captured snapshot.

        Parameters
        ----------
        page_id:
            Numeric Shopify page ID.
        snapshot:
            Snapshot dictionary as returned by :meth:`snapshot_page`.

        Returns
        -------
        dict
            The restored page data.
        """
        page_data = snapshot.get("page", {})
        restore_fields = {
            k: v
            for k, v in page_data.items()
            if k in ("title", "body_html", "published_at", "template_suffix", "handle")
        }

        result = self.update_page(page_id, restore_fields)

        for mf in snapshot.get("metafields", []):
            self.set_metafield(
                resource_type="page",
                resource_id=page_id,
                namespace=mf.get("namespace", self.metafield_namespace),
                key=mf["key"],
                value=mf["value"],
            )

        return result

    # ------------------------------------------------------------------
    # Internal linking
    # ------------------------------------------------------------------

    def add_internal_link(
        self,
        source_page_id: str,
        target_url: str,
        anchor_text: str,
    ) -> dict:
        """Append an ``<a>`` tag to the page's body HTML.

        The link is appended inside a ``<p>`` wrapper at the end of the
        existing ``body_html``.

        Parameters
        ----------
        source_page_id:
            Numeric Shopify page ID.
        target_url:
            URL the link should point to.
        anchor_text:
            Visible link text.

        Returns
        -------
        dict
            The updated page data.
        """
        page = self.get_page(source_page_id)
        body = page.get("body_html", "") or ""
        link_html = f'<p><a href="{target_url}">{anchor_text}</a></p>'
        updated_body = f"{body}\n{link_html}"
        return self.update_page(source_page_id, {"body_html": updated_body})

    def remove_internal_link(
        self,
        source_page_id: str,
        target_url: str,
    ) -> dict:
        """Remove all ``<a>`` tags linking to *target_url* from the page body.

        Links wrapped in ``<p>`` tags where the ``<a>`` is the only child
        will have the entire ``<p>`` removed.

        Parameters
        ----------
        source_page_id:
            Numeric Shopify page ID.
        target_url:
            The URL to remove links for.

        Returns
        -------
        dict
            The updated page data.
        """
        page = self.get_page(source_page_id)
        body = page.get("body_html", "") or ""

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

        return self.update_page(source_page_id, {"body_html": body.strip()})
