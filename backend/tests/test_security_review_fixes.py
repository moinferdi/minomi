"""Regression tests for the 2026-12-30 security review findings."""
from io import BytesIO
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from app import initial_data
from app.core.config import (
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_SECRET_KEY,
    InsecureConfigurationError,
    Settings,
    validate_production_config,
)
from app.core.security import create_access_token
from app.enums import Role
from app.main import MAX_REQUEST_BODY_BYTES
from app.models import User
from tests.conftest import login_headers, make_user
from tests.images import JPEG, PNG, WEBP, make_image


# --- Finding 1: placeholder secret / default admin password ------------------
@pytest.mark.parametrize("secret", [DEFAULT_SECRET_KEY, "", "too-short", "x" * 31])
def test_insecure_secret_key_is_rejected(secret: str) -> None:
    with pytest.raises(InsecureConfigurationError) as exc_info:
        validate_production_config(Settings(secret_key=secret))
    assert "APP_SECRET_KEY" in str(exc_info.value)


def test_long_random_secret_key_is_accepted() -> None:
    validate_production_config(Settings(secret_key="a" * 64))


@pytest.mark.parametrize("password", [DEFAULT_ADMIN_PASSWORD, "", "short"])
def test_initial_admin_refuses_weak_password(
    monkeypatch, db: Session, password: str
) -> None:
    monkeypatch.setattr(initial_data.settings, "admin_password", password)
    with pytest.raises(InsecureConfigurationError) as exc_info:
        initial_data.create_initial_admin()
    assert "APP_ADMIN_PASSWORD" in str(exc_info.value)


# --- Finding 3: rate-limit key ignores attacker-controlled XFF entries -------
def test_client_ip_uses_only_the_proxy_appended_entry() -> None:
    from app.core.rate_limit import client_ip

    class FakeRequest:
        def __init__(self, forwarded: str) -> None:
            self.client = type("Client", (), {"host": "172.18.0.4"})()
            self.headers = {"x-forwarded-for": forwarded}

    # The attacker prepends arbitrary IPs; the proxy-appended last entry wins.
    assert client_ip(FakeRequest("9.9.9.9, 8.8.8.8, 203.0.113.7")) == "203.0.113.7"
    assert client_ip(FakeRequest("203.0.113.7")) == "203.0.113.7"
    # Public peers never get to use the header.
    public = FakeRequest("203.0.113.7")
    public.client = type("Client", (), {"host": "8.8.8.8"})()
    assert client_ip(public) == "8.8.8.8"


# --- Finding 4: targeted session revocation -----------------------------------
def test_logout_revokes_existing_tokens(client: TestClient, editor: User) -> None:
    headers = login_headers(client, editor.email)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    logout = client.post("/api/v1/auth/logout", headers=headers)
    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    # The revoked token cannot be used to log out again either.
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 401

    # A fresh login works and is not affected by the old revocation.
    fresh = login_headers(client, editor.email)
    assert client.get("/api/v1/auth/me", headers=fresh).status_code == 200


def test_password_change_revokes_existing_tokens(
    client: TestClient, admin_headers: dict[str, str], editor: User
) -> None:
    old_headers = login_headers(client, editor.email)
    response = client.patch(
        f"/api/v1/users/{editor.id}",
        headers=admin_headers,
        json={"password": "NewPassword123!"},
    )
    assert response.status_code == 200
    assert client.get("/api/v1/auth/me", headers=old_headers).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login",
            data={"username": editor.email, "password": "Password123!"},
        ).status_code
        == 401
    )
    assert client.get(
        "/api/v1/auth/me", headers=login_headers(client, editor.email, "NewPassword123!")
    ).status_code == 200


def test_logout_only_revokes_the_current_user(
    client: TestClient, admin: User, editor: User
) -> None:
    admin_headers = login_headers(client, admin.email)
    editor_headers = login_headers(client, editor.email)
    assert client.post("/api/v1/auth/logout", headers=editor_headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/auth/me", headers=editor_headers).status_code == 401


def test_invalid_token_version_claim_is_rejected(
    client: TestClient, editor: User
) -> None:
    import jwt

    from app.core.config import get_settings

    settings = get_settings()
    for version in ("0", True, -1, [0]):
        token = jwt.encode(
            {
                "sub": str(editor.id),
                "role": "editor",
                "ver": version,
                "iat": datetime.now(timezone.utc),
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            settings.secret_key,
            algorithm=settings.algorithm,
        )
        response = client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 401, version

    # Tokens without a "ver" claim (pre-upgrade) count as version 0.
    token = create_access_token(editor.id, Role.EDITOR)
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    ).status_code == 200


# --- Finding 7: user enumeration via timing -----------------------------------
def test_login_unknown_email_still_runs_password_check(
    client: TestClient, monkeypatch
) -> None:
    from app.api.v1.endpoints import auth as auth_endpoint

    calls: list[str] = []
    original = auth_endpoint.verify_password

    def recording_verify(password: str, password_hash: str) -> bool:
        calls.append(password_hash)
        return original(password, password_hash)

    monkeypatch.setattr(auth_endpoint, "verify_password", recording_verify)
    response = client.post(
        "/api/v1/auth/login",
        data={"username": "nobody@minomi.example", "password": "whatever"},
    )
    assert response.status_code == 401
    assert calls, "verify_password must also run for unknown e-mail addresses"
    assert calls[0].startswith("$2")


# --- Finding 5: upload metadata is stripped -----------------------------------
@pytest.mark.parametrize(
    "data, content_type, extension",
    [(JPEG, "image/jpeg", ".jpg"), (PNG, "image/png", ".png"), (WEBP, "image/webp", ".webp")],
)
def test_uploaded_images_are_reencoded_without_metadata(
    client: TestClient,
    editor_headers: dict[str, str],
    data: bytes,
    content_type: str,
    extension: str,
) -> None:
    tagged = make_image({"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[content_type], exif=True)
    assert b"TestCamera" in tagged
    response = client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("foto" + extension, tagged, content_type)},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["content_type"] == content_type
    assert body["size_bytes"] < len(tagged)

    from pathlib import Path

    from app.core.config import get_settings

    stored = (Path(get_settings().media_dir) / body["filename"]).read_bytes()
    assert b"TestCamera" not in stored
    assert b"Exif" not in stored
    with Image.open(BytesIO(stored)) as image:
        assert image.size == (8, 8)
        assert not image.getexif()


def test_upload_applies_exif_orientation_and_removes_it(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    image = Image.new("RGB", (20, 10), (10, 20, 30))
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees
    buffer = BytesIO()
    image.save(buffer, format="JPEG", exif=exif.tobytes())

    response = client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("quer.jpg", buffer.getvalue(), "image/jpeg")},
    )
    assert response.status_code == 201, response.text

    from pathlib import Path

    from app.core.config import get_settings

    stored = (Path(get_settings().media_dir) / response.json()["filename"]).read_bytes()
    with Image.open(BytesIO(stored)) as clean:
        assert clean.size == (10, 20)
        assert not clean.getexif()


def test_upload_rejects_corrupt_images_and_bombs(
    client: TestClient, editor_headers: dict[str, str], monkeypatch
) -> None:
    # Magic bytes alone are not a valid image any more.
    for payload in (b"\xff\xd8\xff\xe0" + b"\x00" * 20, b"\x89PNG\r\n\x1a\n" + b"0" * 10):
        response = client.post(
            "/api/v1/media",
            headers=editor_headers,
            files={"file": ("kaputt.png", payload, "image/png")},
        )
        assert response.status_code == 422

    # Animated images are rejected.
    frames = [Image.new("RGB", (4, 4), (i * 100, 0, 0)) for i in range(2)]
    buffer = BytesIO()
    frames[0].save(buffer, format="WEBP", save_all=True, append_images=frames[1:])
    animated = client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("anim.webp", buffer.getvalue(), "image/webp")},
    )
    assert animated.status_code == 422

    # Pixel/dimension limits reject decompression bombs.
    from app.services import media as media_service

    monkeypatch.setattr(media_service, "MAX_IMAGE_SIDE", 4)
    too_big = client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("gross.png", PNG, "image/png")},
    )
    assert too_big.status_code == 422

    # An image whose decoded pixel count exceeds the limit is rejected too.
    monkeypatch.setattr(media_service, "MAX_IMAGE_SIDE", 12_000)
    monkeypatch.setattr(media_service, "MAX_IMAGE_PIXELS", 10)
    too_many_pixels = client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("viele.png", PNG, "image/png")},
    )
    assert too_many_pixels.status_code == 422

    # Unsupported formats (magic bytes are fine, Pillow knows the type) are
    # rejected by the format allowlist.
    gif = BytesIO()
    Image.new("RGB", (4, 4), (1, 2, 3)).save(gif, format="GIF")
    assert media_service.sanitize_image(gif.getvalue()) is None


def test_sanitize_image_handles_palette_and_alpha(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    from app.services.media import sanitize_image

    palette = BytesIO()
    Image.new("RGB", (6, 6), (10, 20, 30)).convert("P").save(palette, format="PNG")
    cleaned = sanitize_image(palette.getvalue())
    assert cleaned is not None
    with Image.open(BytesIO(cleaned[0])) as image:
        assert image.mode == "RGB"

    rgba = BytesIO()
    Image.new("RGBA", (6, 6), (255, 0, 0, 128)).save(rgba, format="PNG")
    cleaned = sanitize_image(rgba.getvalue())
    assert cleaned is not None
    with Image.open(BytesIO(cleaned[0])) as image:
        assert image.mode == "RGBA"

    transparent_palette = BytesIO()
    Image.new("RGBA", (6, 6), (0, 255, 0, 100)).convert("P").save(
        transparent_palette, format="PNG"
    )
    cleaned = sanitize_image(transparent_palette.getvalue())
    assert cleaned is not None
    with Image.open(BytesIO(cleaned[0])) as image:
        assert image.mode in ("RGBA", "RGB")


def test_request_body_limit_rejects_huge_payloads(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        content=b"x" * (MAX_REQUEST_BODY_BYTES + 1),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 413


# --- Finding 6: self-hosted docs assets ---------------------------------------
def test_docs_use_self_hosted_assets(client: TestClient) -> None:
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "/docs-assets/swagger-ui-bundle.js" in docs.text
    assert "cdn.jsdelivr.net" not in docs.text
    assert "https://" not in docs.text
    csp = docs.headers["content-security-policy"]
    assert "script-src 'self' 'unsafe-eval'" in csp
    assert "default-src 'none'" in csp
    assert client.get("/docs-assets/swagger-ui-bundle.js").status_code == 200
    assert client.get("/docs-assets/swagger-ui.css").status_code == 200
    assert client.get("/docs-assets/swagger-ui-init.js").status_code == 200

    redoc = client.get("/redoc")
    assert redoc.status_code == 200
    assert "/docs-assets/redoc.standalone.js" in redoc.text
    assert "https://" not in redoc.text
    assert "script-src 'self' 'unsafe-eval'" in redoc.headers["content-security-policy"]
    assert client.get("/docs-assets/redoc.standalone.js").status_code == 200

    assert client.get("/openapi.json").status_code == 200
