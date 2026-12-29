"""HTML sanitizing for rich text content (allowlist based, nh3).

Rich text is stored as HTML and served publicly by the delivery API. It is
therefore sanitized on every write: only the allowlisted tags/attributes
survive, links are restricted to http(s)/mailto and get
``rel="noopener noreferrer"``; styles and classes are stripped.
"""
import nh3

ALLOWED_TAGS: set[str] = {
    "p",
    "br",
    "strong",
    "em",
    "u",
    "s",
    "ul",
    "ol",
    "li",
    "h2",
    "h3",
    "h4",
    "a",
    "blockquote",
    "code",
}

ALLOWED_ATTRIBUTES: dict[str, set[str]] = {
    "a": {"href"},
}


def _filter_link_href(tag: str, attribute: str, value: str) -> str | None:
    """Allow only absolute http(s):// and mailto: links (no relative or //).

    Passing the existing rel value through keeps nh3's ``link_rel`` behaviour
    (it only adds rel when it is missing or empty).
    """
    if attribute == "rel":
        return value
    lowered = value.strip().lower()
    if lowered.startswith(("http://", "https://", "mailto:")):
        return value.strip()
    return None


def sanitize_html(value: str) -> str:
    """Return a sanitized copy of ``value`` (allowlist, no styles/classes)."""
    return nh3.clean(
        value,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer",
        attribute_filter=_filter_link_href,
    )
