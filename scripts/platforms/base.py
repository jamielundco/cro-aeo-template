"""Abstract base class for all platform adapters.

Every CMS integration must subclass :class:`PlatformAdapter` and implement
**all** abstract methods.  Methods that a given platform genuinely cannot
support should raise :class:`NotImplementedError` with a clear explanation.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class PlatformAdapter(ABC):
    """Base interface that all platform adapters must implement.

    Parameters
    ----------
    config:
        The full site-config dictionary.  Concrete adapters extract the
        platform-specific section they need (e.g. ``config["shopify"]``).
    """

    def __init__(self, config: dict) -> None:
        self.config = config

    # ------------------------------------------------------------------
    # Page CRUD
    # ------------------------------------------------------------------

    @abstractmethod
    def get_page(self, page_id: str) -> dict:
        """Retrieve a single page by its platform-specific identifier.

        Parameters
        ----------
        page_id:
            The unique identifier for the page on the platform.

        Returns
        -------
        dict
            A dictionary containing the page data.
        """

    @abstractmethod
    def create_page(self, title: str, body_html: str, meta: dict) -> dict:
        """Create a new page on the platform.

        Parameters
        ----------
        title:
            Page title / heading.
        body_html:
            HTML body content of the page.
        meta:
            Additional metadata (e.g. ``{"meta_title": ..., "meta_description": ...}``).

        Returns
        -------
        dict
            The created page data including the new page identifier.
        """

    @abstractmethod
    def update_page(self, page_id: str, updates: dict) -> dict:
        """Apply partial updates to an existing page.

        Parameters
        ----------
        page_id:
            The unique identifier for the page.
        updates:
            A dictionary of fields to update (keys are field names,
            values are the new values).

        Returns
        -------
        dict
            The updated page data.
        """

    # ------------------------------------------------------------------
    # SEO metadata
    # ------------------------------------------------------------------

    @abstractmethod
    def update_meta(self, page_id: str, title: str, description: str) -> dict:
        """Update the SEO meta title and description for a page.

        Parameters
        ----------
        page_id:
            The unique identifier for the page.
        title:
            New meta / SEO title.
        description:
            New meta description.

        Returns
        -------
        dict
            Confirmation or updated metadata.
        """

    # ------------------------------------------------------------------
    # Structured data (JSON-LD schema)
    # ------------------------------------------------------------------

    @abstractmethod
    def update_schema(self, page_id: str, schema: dict) -> dict:
        """Set or replace the JSON-LD schema markup for a page.

        Parameters
        ----------
        page_id:
            The unique identifier for the page.
        schema:
            A JSON-LD schema dictionary.

        Returns
        -------
        dict
            Confirmation or the stored schema.
        """

    @abstractmethod
    def get_schema(self, page_id: str) -> dict:
        """Retrieve the current JSON-LD schema for a page.

        Parameters
        ----------
        page_id:
            The unique identifier for the page.

        Returns
        -------
        dict
            The JSON-LD schema dictionary, or an empty dict if none is set.
        """

    # ------------------------------------------------------------------
    # Metafields / custom fields
    # ------------------------------------------------------------------

    @abstractmethod
    def set_metafield(
        self,
        resource_type: str,
        resource_id: str,
        namespace: str,
        key: str,
        value: str,
    ) -> dict:
        """Create or update a metafield on a resource.

        Parameters
        ----------
        resource_type:
            The type of resource (e.g. ``"page"``, ``"product"``).
        resource_id:
            The resource's unique identifier.
        namespace:
            Metafield namespace.
        key:
            Metafield key.
        value:
            Metafield value (always stored as a string).

        Returns
        -------
        dict
            The created or updated metafield.
        """

    @abstractmethod
    def get_metafields(
        self,
        resource_type: str,
        resource_id: str,
        namespace: str,
    ) -> list:
        """List all metafields for a resource within a namespace.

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
            A list of metafield dictionaries.
        """

    # ------------------------------------------------------------------
    # Listing
    # ------------------------------------------------------------------

    @abstractmethod
    def list_pages(self, page_type: str = "page") -> list:
        """Return all pages of a given type.

        Parameters
        ----------
        page_type:
            Content type to list (e.g. ``"page"``, ``"article"``,
            ``"post"``).  Defaults to ``"page"``.

        Returns
        -------
        list[dict]
            A list of page summary dictionaries.
        """

    # ------------------------------------------------------------------
    # Snapshots (backup / restore)
    # ------------------------------------------------------------------

    @abstractmethod
    def snapshot_page(self, page_id: str) -> dict:
        """Capture a complete snapshot of a page for rollback purposes.

        Parameters
        ----------
        page_id:
            The unique identifier for the page.

        Returns
        -------
        dict
            A serialisable snapshot that can later be passed to
            :meth:`restore_page`.
        """

    @abstractmethod
    def restore_page(self, page_id: str, snapshot: dict) -> dict:
        """Restore a page to a previous state from a snapshot.

        Parameters
        ----------
        page_id:
            The unique identifier for the page.
        snapshot:
            A snapshot dictionary as returned by :meth:`snapshot_page`.

        Returns
        -------
        dict
            The restored page data.
        """

    # ------------------------------------------------------------------
    # Internal linking
    # ------------------------------------------------------------------

    @abstractmethod
    def add_internal_link(
        self,
        source_page_id: str,
        target_url: str,
        anchor_text: str,
    ) -> dict:
        """Append an internal link to the body of a page.

        Parameters
        ----------
        source_page_id:
            The page to which the link will be added.
        target_url:
            The URL the link should point to.
        anchor_text:
            Visible text for the link.

        Returns
        -------
        dict
            Confirmation or the updated page data.
        """

    @abstractmethod
    def remove_internal_link(
        self,
        source_page_id: str,
        target_url: str,
    ) -> dict:
        """Remove all internal links to a target URL from a page's body.

        Parameters
        ----------
        source_page_id:
            The page from which the link(s) will be removed.
        target_url:
            The URL to remove links for.

        Returns
        -------
        dict
            Confirmation or the updated page data.
        """
