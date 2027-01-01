"""Helpers for generating real (valid) test images with Pillow."""
from io import BytesIO

from PIL import Image


def make_image(
    fmt: str = "PNG",
    size: tuple[int, int] = (8, 8),
    color: tuple[int, int, int] = (200, 30, 30),
    mode: str = "RGB",
    exif: bool = False,
) -> bytes:
    """Return a minimal valid image in the requested Pillow format."""
    image = Image.new(mode, size, color)
    buffer = BytesIO()
    kwargs: dict = {}
    if exif and fmt in ("JPEG", "PNG", "WEBP"):
        exif_data = Image.Exif()
        exif_data[0x0112] = 1  # Orientation
        exif_data[0x010F] = "TestCamera"  # Make (must be stripped)
        exif_data[0x8825] = {1: "N", 2: 52.52, 3: "E", 4: 13.405}  # GPS
        kwargs["exif"] = exif_data.tobytes()
    image.save(buffer, format=fmt, **kwargs)
    return buffer.getvalue()


PNG = make_image("PNG")
JPEG = make_image("JPEG")
WEBP = make_image("WEBP")
