"""Unit tests for security helpers, sanitizing and rate-limit client IP."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core.config import get_settings
from app.core.rate_limit import client_ip
from app.core.sanitize import sanitize_html
from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.enums import Role


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("Secret123!")
    assert hashed != "Secret123!"
    assert verify_password("Secret123!", hashed) is True
    assert verify_password("wrong", hashed) is False


def test_verify_password_with_invalid_hash() -> None:
    assert verify_password("anything", "not-a-bcrypt-hash") is False


def test_access_token_roundtrip() -> None:
    token = create_access_token(7, Role.ADMIN)
    payload = decode_token(token)
    assert payload["sub"] == "7"
    assert payload["role"] == "admin"
    assert payload["exp"] > payload["iat"]


def test_expired_token_raises() -> None:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "1",
            "role": "admin",
            "iat": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
        },
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(token)


def test_sanitize_html_strips_scripts_and_styles() -> None:
    html = (
        '<p style="color:red" onclick="x()">Hi <strong>du</strong></p>'
        "<script>alert(1)</script>"
        '<a href="javascript:alert(1)">bad</a>'
        '<a href="https://example.com" target="_blank">good</a>'
        '<img src="x" onerror="y()">'
        '<h1 class="x">Titel</h1>'
    )
    cleaned = sanitize_html(html)
    assert "script" not in cleaned
    assert "onclick" not in cleaned
    assert "style" not in cleaned
    assert "javascript:" not in cleaned
    assert "onerror" not in cleaned
    assert "<img" not in cleaned
    assert "<h1" not in cleaned
    assert "<p>Hi <strong>du</strong></p>" in cleaned
    assert '<a href="https://example.com" rel="noopener noreferrer">good</a>' in cleaned
    assert "Titel" in cleaned

    links = sanitize_html('<a href="/rel">r</a><a href="//evil.example">p</a><a href="https://ok.example">o</a>')
    assert 'href="/rel"' not in links
    assert "evil.example" not in links
    assert 'href="https://ok.example"' in links


def test_sanitize_html_keeps_allowed_formatting() -> None:
    html = (
        "<h2>H2</h2><h3>H3</h3><h4>H4</h4><ul><li>a</li></ul><ol><li>b</li></ol>"
        "<blockquote>z</blockquote><code>c</code><br><em>e</em><u>u</u><s>s</s>"
        '<a href="mailto:a@b.de">mail</a>'
    )
    cleaned = sanitize_html(html)
    for tag in ("h2", "h3", "h4", "ul", "ol", "li", "blockquote", "code", "br", "em", "u", "s"):
        assert f"<{tag}" in cleaned
    assert 'href="mailto:a@b.de"' in cleaned


class _FakeRequest:
    def __init__(self, peer: str, forwarded: str | None = None) -> None:
        self.client = type("Client", (), {"host": peer})()
        self.headers = {"x-forwarded-for": forwarded} if forwarded else {}


def test_client_ip_ignores_forwarded_header_from_public_peer() -> None:
    request = _FakeRequest("8.8.8.8", "1.2.3.4")
    assert client_ip(request) == "8.8.8.8"


def test_client_ip_uses_forwarded_header_from_private_peer() -> None:
    # Only the right-most (proxy-appended) entry is trusted; attacker-supplied
    # leading entries are ignored.
    request = _FakeRequest("172.18.0.5", "1.2.3.4, 172.18.0.5")
    assert client_ip(request) == "172.18.0.5"
    spoofed = _FakeRequest("172.18.0.5", "6.6.6.6, 1.2.3.4")
    assert client_ip(spoofed) == "1.2.3.4"
    assert client_ip(_FakeRequest("172.18.0.5", " , ")) == "172.18.0.5"


def test_client_ip_falls_back_to_peer() -> None:
    assert client_ip(_FakeRequest("10.0.0.1")) == "10.0.0.1"
    assert client_ip(_FakeRequest("unknown-host")) == "unknown-host"
    empty = type("Empty", (), {"client": None, "headers": {}})()
    assert client_ip(empty) == "unknown"
