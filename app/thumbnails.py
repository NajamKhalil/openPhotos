"""OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03

Thumbnail generation and graceful placeholders.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

from .database import THUMB_DIR

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None
    ImageOps = None


def placeholder_svg(label: str = "", kind: str = "video", color: str = "#1f2937") -> bytes:
    safe = escape((label or "")[:28])
    if kind == "video":
        glyph = '<path d="M50 35 L72 50 L50 65 Z" fill="#fff"/>'
    elif kind == "document":
        glyph = (
            '<rect x="39" y="28" width="22" height="44" rx="4" fill="none" stroke="#fff" '
            'stroke-width="3"/><path d="M45 40h12M45 48h12M45 56h8" stroke="#fff" stroke-width="3"/>'
        )
    else:
        glyph = (
            '<rect x="34" y="32" width="32" height="36" rx="4" fill="none" stroke="#fff" '
            'stroke-width="3"/><circle cx="44" cy="43" r="4" fill="#fff"/>'
            '<path d="M36 64l12-12 9 9 7-6v15H36z" fill="#fff"/>'
        )
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400" viewBox="0 0 100 100">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="{escape(color)}"/><stop offset="1" stop-color="#111827"/>
</linearGradient></defs>
<rect width="100" height="100" fill="url(#g)"/>{glyph}
<text x="50" y="86" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif"
 font-size="7" fill="#e5e7eb">{safe}</text></svg>"""
    return svg.encode("utf-8")


def get_thumb(conn, photo_id: int, size: int = 420) -> tuple[bytes, str]:
    """Return (bytes, content-type) for a cached or freshly rendered thumbnail."""
    size = max(80, min(1200, int(size)))
    row = conn.execute(
        "SELECT path, kind, ext, mtime, filename FROM photos WHERE id = ?", (photo_id,)
    ).fetchone()
    if not row:
        return placeholder_svg("Missing", "photo"), "image/svg+xml"

    if row["kind"] != "photo":
        return placeholder_svg(row["ext"].lstrip(".").upper(), row["kind"]), "image/svg+xml"

    stamp = int(row["mtime"] or 0)
    cache = THUMB_DIR / f"{photo_id}_{size}_{stamp}.jpg"
    if cache.exists():
        return cache.read_bytes(), "image/jpeg"

    if Image is None:
        try:
            return Path(row["path"]).read_bytes(), "application/octet-stream"
        except OSError:
            return placeholder_svg("Preview", "photo"), "image/svg+xml"

    try:
        with Image.open(row["path"]) as source:
            image = ImageOps.exif_transpose(source)
            image.thumbnail((size, size), getattr(Image.Resampling, "LANCZOS", 3))
            if image.mode not in ("RGB", "L"):
                background = Image.new("RGB", image.size, (255, 255, 255))
                alpha = image.convert("RGBA").getchannel("A")
                background.paste(image.convert("RGBA"), mask=alpha)
                image = background
            image.convert("RGB").save(cache, "JPEG", quality=82, optimize=True)
        return cache.read_bytes(), "image/jpeg"
    except Exception:
        return placeholder_svg(row["ext"].lstrip(".").upper() or "Preview", "photo"), "image/svg+xml"
