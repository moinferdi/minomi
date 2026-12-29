"""Media helpers: magic-byte detection, file storage, filename sanitizing."""
import uuid
from pathlib import Path

from app.core.config import get_settings

EXTENSIONS: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def detect_image_type(data: bytes) -> str | None:
    """Detect JPEG/PNG/WebP from magic bytes; return MIME type or ``None``."""
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def max_upload_bytes() -> int:
    """Maximum allowed upload size in bytes (from settings)."""
    return get_settings().media_max_size_mb * 1024 * 1024


def _media_dir() -> Path:
    return Path(get_settings().media_dir)


def store_media_file(data: bytes, content_type: str) -> str:
    """Write ``data`` under a fresh UUID filename; return the filename."""
    extension = EXTENSIONS.get(content_type)
    if extension is None:
        raise ValueError(f"Unsupported media type: {content_type}")
    filename = f"{uuid.uuid4().hex}{extension}"
    directory = _media_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_bytes(data)
    return filename


def delete_media_file(filename: str) -> None:
    """Remove a stored file from the media directory (ignores missing files)."""
    (_media_dir() / filename).unlink(missing_ok=True)


def sanitize_original_filename(name: str | None) -> str | None:
    """Reduce a client filename to a safe basename, truncated to 255 chars."""
    if not name:
        return None
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ord(ch) >= 32 and ord(ch) != 127)
    base = base.strip()
    if not base:
        return None
    return base[:255]
