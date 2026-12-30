"""Media helpers: magic-byte detection, image sanitizing, file storage."""
import uuid
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import get_settings

EXTENSIONS: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

#: Upper bound for decoded pixels (decompression-bomb protection).
MAX_IMAGE_PIXELS = 40_000_000
#: Upper bound for either image dimension.
MAX_IMAGE_SIDE = 12_000

# Configure Pillow once (thread-safe; no per-call mutation of the global).
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_PIL_FORMATS: dict[str, str] = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


def sanitize_image(data: bytes) -> tuple[bytes, str] | None:
    """Decode an uploaded image and re-encode it without metadata.

    Returns ``(clean_bytes, content_type)`` for JPEG/PNG/WebP, or ``None`` when
    the data is not a fully decodable, supported, reasonably sized image.
    EXIF/GPS/XMP/comments/ICC profiles and embedded thumbnails are dropped by
    re-encoding the pixels into a fresh image; EXIF orientation is applied
    before it is removed so photos stay upright.
    """
    try:
        with Image.open(BytesIO(data)) as image:
            content_type = _PIL_FORMATS.get(image.format or "")
            if content_type is None:
                return None
            if getattr(image, "is_animated", False) or getattr(image, "n_frames", 1) != 1:
                return None
            if (
                image.width > MAX_IMAGE_SIDE
                or image.height > MAX_IMAGE_SIDE
                or image.width * image.height > MAX_IMAGE_PIXELS
            ):
                return None
            # Full decode: truncated or corrupt pixel data is rejected.
            image.load()
            oriented = ImageOps.exif_transpose(image)

            # Rebuild from raw pixels so no metadata survives.
            if oriented.mode in ("RGBA", "LA") or (
                oriented.mode == "P" and "transparency" in oriented.info
            ):
                target_mode = "RGBA"
            else:
                target_mode = "RGB"
            converted = oriented.convert(target_mode)
            clean = Image.frombytes(target_mode, converted.size, converted.tobytes())
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        return None

    buffer = BytesIO()
    if content_type == "image/jpeg":
        clean.save(buffer, format="JPEG", quality=90, optimize=True)
    elif content_type == "image/png":
        clean.save(buffer, format="PNG", optimize=True)
    else:
        clean.save(buffer, format="WEBP", quality=90, method=4)
    return buffer.getvalue(), content_type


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
