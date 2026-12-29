"""Shared enum values for models and schemas.

Enum *names* (e.g. ``ADMIN``) are stable technical keys; the *values* are
English technical identifiers (no display labels – German labels live in the
CMS frontend).
"""
from enum import Enum


class Role(str, Enum):
    """Roles of CMS users."""

    ADMIN = "admin"
    EDITOR = "editor"


class ContentStatus(str, Enum):
    """Publication status of pages and collection entries."""

    DRAFT = "draft"
    PUBLISHED = "published"


class ElementKind(str, Enum):
    """Kinds of content elements inside a page slot."""

    TEXT = "text"
    IMAGE = "image"
    COMPONENT = "component"
    COLLECTION = "collection"
    COLLECTION_ITEM = "collection_item"
