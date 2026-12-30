"""Media endpoint tests: upload, list/search, update, delete guards."""
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.enums import ContentStatus, ElementKind
from app.models import (
    Collection,
    CollectionEntry,
    Layout,
    Media,
    Page,
    PageElement,
)

from tests.images import JPEG, PNG, WEBP


def _media_dir() -> Path:
    directory = Path(get_settings().media_dir)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _upload(
    client: TestClient,
    headers: dict[str, str],
    data: bytes = PNG,
    filename: str = "Bild.png",
    content_type: str = "image/png",
    alt_text: str | None = None,
):
    form = {"alt_text": alt_text} if alt_text is not None else {}
    return client.post(
        "/api/v1/media",
        headers=headers,
        files={"file": (filename, data, content_type)},
        data=form,
    )


def test_media_requires_auth_and_role(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/media").status_code == 401
    assert _upload(client, {}).status_code == 401
    assert client.get("/api/v1/media/1").status_code == 401
    assert client.patch("/api/v1/media/1", json={}).status_code == 401
    assert client.delete("/api/v1/media/1").status_code == 401
    # Editors and admins are allowed.
    assert client.get("/api/v1/media", headers=editor_headers).status_code == 200


def test_upload_png_and_jpeg_and_webp(
    client: TestClient, editor_headers: dict[str, str], editor
) -> None:
    for data, content_type, extension in [
        (PNG, "image/png", ".png"),
        (JPEG, "image/jpeg", ".jpg"),
        (WEBP, "image/webp", ".webp"),
    ]:
        response = _upload(
            client,
            editor_headers,
            data=data,
            filename="../../etc/passwd/Mein Bild.png",
            content_type="application/octet-stream",
            alt_text="Ein Bild",
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["filename"].endswith(extension)
        assert body["filename"] != "Mein Bild.png"
        assert len(body["filename"]) == 32 + len(extension)
        assert body["original_filename"] == "Mein Bild.png"
        assert body["content_type"] == content_type
        assert body["alt_text"] == "Ein Bild"
        assert body["url"] == f"/media/{body['filename']}"
        stored = _media_dir() / body["filename"]
        stored_bytes = stored.read_bytes()
        # The upload is re-encoded without metadata, so the stored file is a
        # fresh, valid image of the same format and pixel content.
        assert body["size_bytes"] == len(stored_bytes)
        from io import BytesIO

        from PIL import Image

        with Image.open(BytesIO(stored_bytes)) as stored_image:
            assert stored_image.format == {
                "image/png": "PNG",
                "image/jpeg": "JPEG",
                "image/webp": "WEBP",
            }[content_type]
            assert stored_image.size == (8, 8)
            pixel = stored_image.getpixel((0, 0))[:3]
            assert all(abs(channel - expected) <= 12 for channel, expected in zip(pixel, (200, 30, 30)))
        stored.unlink()


def test_upload_creates_media_row_with_uploader(
    client: TestClient, editor_headers: dict[str, str], editor, db: Session
) -> None:
    response = _upload(client, editor_headers, filename="test.png")
    assert response.status_code == 201
    media = db.get(Media, response.json()["id"])
    assert media is not None
    assert media.uploaded_by_id == editor.id
    assert media.alt_text is None
    (_media_dir() / media.filename).unlink(missing_ok=True)


def test_upload_rejects_invalid_files(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    empty = _upload(client, editor_headers, data=b"")
    assert empty.status_code == 422
    assert "leer" in empty.json()["detail"]

    for payload in [
        b"not an image",
        b"\x89PNG\r\n\x1a\n"[:7],
        b"\xff\xd8",
        b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 10,
    ]:
        response = _upload(client, editor_headers, data=payload)
        assert response.status_code == 422
        assert "JPEG" in response.json()["detail"]


def test_upload_rejects_too_large_file(
    client: TestClient, editor_headers: dict[str, str], monkeypatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "media_max_size_mb", 0)
    response = _upload(client, editor_headers, data=PNG)
    assert response.status_code == 413


def test_upload_rejects_long_alt_text(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    response = _upload(client, editor_headers, alt_text="x" * 501)
    assert response.status_code == 422


def test_upload_without_filename_has_no_original(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("   ", PNG, "image/png")},
    )
    assert response.status_code == 201
    assert response.json()["original_filename"] is None
    (_media_dir() / response.json()["filename"]).unlink(missing_ok=True)


def test_upload_truncates_original_filename(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    response = _upload(client, editor_headers, filename="a" * 300 + ".png")
    assert response.status_code == 201
    assert len(response.json()["original_filename"]) == 255
    (_media_dir() / response.json()["filename"]).unlink(missing_ok=True)


def test_list_media_search_and_pagination(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    created = []
    for name, alt in [("eins.png", "Katze"), ("zwei.png", "Hund"), ("drei.png", None)]:
        response = _upload(client, editor_headers, filename=name, alt_text=alt)
        assert response.status_code == 201
        created.append(response.json())

    response = client.get("/api/v1/media", headers=editor_headers)
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()]
    assert ids == [created[2]["id"], created[1]["id"], created[0]["id"]]

    search_alt = client.get("/api/v1/media?q=hund", headers=editor_headers)
    assert [item["id"] for item in search_alt.json()] == [created[1]["id"]]

    search_name = client.get("/api/v1/media?q=ZWEI", headers=editor_headers)
    assert [item["id"] for item in search_name.json()] == [created[1]["id"]]

    search_filename = client.get(
        f"/api/v1/media?q={created[0]['filename'][:8]}", headers=editor_headers
    )
    assert [item["id"] for item in search_filename.json()] == [created[0]["id"]]

    paged = client.get("/api/v1/media?limit=1&offset=1", headers=editor_headers)
    assert [item["id"] for item in paged.json()] == [created[1]["id"]]

    for item in created:
        (_media_dir() / item["filename"]).unlink(missing_ok=True)


def test_read_media_and_404(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    created = _upload(client, editor_headers).json()
    response = client.get(f"/api/v1/media/{created['id']}", headers=editor_headers)
    assert response.status_code == 200
    assert response.json()["filename"] == created["filename"]

    missing = client.get("/api/v1/media/9999", headers=editor_headers)
    assert missing.status_code == 404
    assert "9999" in missing.json()["detail"]
    (_media_dir() / created["filename"]).unlink(missing_ok=True)


def test_patch_media(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    created = _upload(client, editor_headers, alt_text="Alt").json()
    media_id = created["id"]

    response = client.patch(
        f"/api/v1/media/{media_id}",
        headers=editor_headers,
        json={"alt_text": "Neu", "original_filename": "neu.png"},
    )
    assert response.status_code == 200
    assert response.json()["alt_text"] == "Neu"
    assert response.json()["original_filename"] == "neu.png"

    # Partial update leaves the other field untouched; null clears.
    response = client.patch(
        f"/api/v1/media/{media_id}",
        headers=editor_headers,
        json={"alt_text": None},
    )
    assert response.status_code == 200
    assert response.json()["alt_text"] is None
    assert response.json()["original_filename"] == "neu.png"

    too_long = client.patch(
        f"/api/v1/media/{media_id}",
        headers=editor_headers,
        json={"alt_text": "x" * 501},
    )
    assert too_long.status_code == 422

    missing = client.patch(
        "/api/v1/media/9999", headers=editor_headers, json={"alt_text": "x"}
    )
    assert missing.status_code == 404
    (_media_dir() / created["filename"]).unlink(missing_ok=True)


def test_delete_media_removes_file(
    client: TestClient, editor_headers: dict[str, str]
) -> None:
    created = _upload(client, editor_headers).json()
    path = _media_dir() / created["filename"]
    assert path.exists()

    response = client.delete(
        f"/api/v1/media/{created['id']}", headers=editor_headers
    )
    assert response.status_code == 204
    assert not path.exists()
    assert (
        client.get(f"/api/v1/media/{created['id']}", headers=editor_headers).status_code
        == 404
    )
    missing = client.delete("/api/v1/media/9999", headers=editor_headers)
    assert missing.status_code == 404


def _make_media(db: Session, name: str = "ref.png") -> Media:
    media = Media(
        filename=name,
        original_filename=name,
        content_type="image/png",
        size_bytes=10,
    )
    db.add(media)
    db.commit()
    db.refresh(media)
    return media


def test_delete_media_blocked_by_og_image(
    client: TestClient, editor_headers: dict[str, str], db: Session
) -> None:
    media = _make_media(db)
    layout = Layout(key="standard", name="Standard", slots=[])
    db.add(layout)
    db.commit()
    db.refresh(layout)
    page = Page(
        title="Startseite",
        slug="startseite",
        layout_id=layout.id,
        status=ContentStatus.DRAFT,
        og_image_id=media.id,
    )
    db.add(page)
    db.commit()

    response = client.delete(f"/api/v1/media/{media.id}", headers=editor_headers)
    assert response.status_code == 409
    assert "Startseite" in response.json()["detail"]
    assert "OG-Bild" in response.json()["detail"]


def test_delete_media_blocked_by_page_element(
    client: TestClient, editor_headers: dict[str, str], db: Session
) -> None:
    media = _make_media(db)
    layout = Layout(key="standard", name="Standard", slots=[])
    db.add(layout)
    db.commit()
    db.refresh(layout)
    page = Page(
        title="Seite",
        slug="seite",
        layout_id=layout.id,
        status=ContentStatus.DRAFT,
    )
    db.add(page)
    db.commit()
    db.refresh(page)
    db.add(
        PageElement(
            page_id=page.id,
            slot_key="main",
            position=0,
            kind=ElementKind.IMAGE,
            data={"media_id": media.id},
        )
    )
    db.commit()

    response = client.delete(f"/api/v1/media/{media.id}", headers=editor_headers)
    assert response.status_code == 409
    assert "Element" in response.json()["detail"]


def test_delete_media_blocked_by_entry_data(
    client: TestClient, editor_headers: dict[str, str], db: Session
) -> None:
    media = _make_media(db)
    collection = Collection(
        key="courses",
        name="Kurse",
        fields=[
            {
                "key": "image",
                "label": "Bild",
                "type": "media",
                "required": False,
                "help_text": None,
                "default": None,
                "options": {},
            }
        ],
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)
    entry = CollectionEntry(
        collection_id=collection.id,
        data={"image": media.id},
    )
    db.add(entry)
    db.commit()

    response = client.delete(f"/api/v1/media/{media.id}", headers=editor_headers)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Kurse" in detail
    assert "image" in detail

    # Entry with null image does not block.
    other = _make_media(db, "other.png")
    entry.data = {"image": None}
    db.commit()
    assert (
        client.delete(f"/api/v1/media/{other.id}", headers=editor_headers).status_code
        == 204
    )


def test_media_service_helpers(monkeypatch, tmp_path) -> None:
    import pytest

    from app.services.media import (
        delete_media_file,
        sanitize_original_filename,
        store_media_file,
    )

    with pytest.raises(ValueError):
        store_media_file(b"x", "image/gif")
    assert sanitize_original_filename("a\x00b\nc.png") == "abc.png"
    assert sanitize_original_filename("   ") is None
    assert sanitize_original_filename(None) is None
    assert sanitize_original_filename("") is None

    settings = get_settings()
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    filename = store_media_file(PNG, "image/png")
    assert (tmp_path / filename).read_bytes() == PNG
    delete_media_file(filename)
    assert not (tmp_path / filename).exists()
    # Deleting a missing file does not raise.
    delete_media_file("missing.png")
