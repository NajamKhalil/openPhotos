"""OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03

File discovery, EXIF reading and lightweight fingerprints.
"""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:  # Pillow is optional; the app still works with browser-native files.
    Image = None
    ImageOps = None

IMAGE_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff",
    ".heic", ".heif", ".avif", ".jfif", ".ico",
}
VIDEO_EXTS = {
    ".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".flv", ".mpeg", ".mpg", ".3gp",
}
DOC_EXTS = {".pdf", ".eps", ".psd", ".raw", ".cr2", ".nef", ".arw", ".dng"}
ALL_EXTS = IMAGE_EXTS | VIDEO_EXTS | DOC_EXTS

SKIP_DIR_NAMES = {
    "$recycle.bin", "system volume information", "node_modules", ".git", "__pycache__",
    "appdata", "temp", "thumbs.db",
}

_DATE_FORMATS = ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y:%m:%d", "%Y-%m-%d")


def kind_for_ext(ext: str) -> str:
    ext = ext.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in DOC_EXTS:
        return "document"
    return "photo"


def mime_for(path: str) -> str:
    ext = Path(path).suffix.lower()
    extra = {
        ".heic": "image/heic", ".heif": "image/heif", ".avif": "image/avif",
        ".mkv": "video/x-matroska", ".m4v": "video/mp4", ".psd": "image/vnd.adobe.photoshop",
        ".raw": "image/x-raw", ".cr2": "image/x-canon-cr2", ".nef": "image/x-nikon-nef",
        ".arw": "image/x-sony-arw", ".dng": "image/x-adobe-dng",
    }
    return extra.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def clean_title(stem: str) -> str:
    title = re.sub(r"[_-]+", " ", stem)
    title = re.sub(r"\s+", " ", title).strip()
    return title[:180]


def _parse_exif_date(value) -> float | None:
    if value is None:
        return None
    text = str(value).strip().split(".")[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    return None


def _to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _gps_value(values, ref) -> float | None:
    try:
        deg, minutes, seconds = values
        d = _to_float(deg) or 0.0
        m = _to_float(minutes) or 0.0
        s = _to_float(seconds) or 0.0
        result = d + m / 60.0 + s / 3600.0
        if str(ref).upper().strip() in ("S", "W"):
            result = -result
        return round(result, 6)
    except (TypeError, ValueError):
        return None


def _format_shutter(value) -> str:
    v = _to_float(value)
    if not v:
        return ""
    if v < 1:
        return f"1/{max(1, round(1 / v))}s"
    return f"{v:.1f}s"


def compute_fingerprint(path: str, size: int) -> str:
    """Fast near-content hash: file size plus samples from the head and tail."""
    h = hashlib.blake2b(str(size).encode("ascii"), digest_size=16)
    chunk = 8 * 1024
    try:
        with open(path, "rb") as f:
            h.update(f.read(chunk))
            if size > chunk * 2:
                f.seek(-chunk, os.SEEK_END)
                h.update(f.read(chunk))
    except OSError:
        return ""
    return h.hexdigest()


def read_metadata(path: str, *, include_fingerprint: bool = True) -> dict:
    p = Path(path)
    stat = p.stat()
    ext = p.suffix.lower()
    result = {
        "path": str(p),
        "filename": p.name,
        "folder": str(p.parent),
        "ext": ext,
        "kind": kind_for_ext(ext),
        "size": int(stat.st_size),
        "mtime": float(stat.st_mtime),
        "taken_at": float(stat.st_mtime),
        "width": None,
        "height": None,
        "camera": "",
        "lens": "",
        "iso": None,
        "aperture": "",
        "shutter": "",
        "focal": "",
        "latitude": None,
        "longitude": None,
        "location": "",
        "title": clean_title(p.stem),
        "orientation": 0,
        "fingerprint": compute_fingerprint(path, int(stat.st_size)) if include_fingerprint else "",
    }

    if Image is None or result["kind"] != "photo":
        return result

    try:
        with Image.open(path) as img:
            result["width"] = int(img.width)
            result["height"] = int(img.height)
            exif = img.getexif()
            if not exif:
                return result

            result["orientation"] = int(exif.get(274, 0) or 0)
            make = str(exif.get(271, "") or "").strip()
            model = str(exif.get(272, "") or "").strip()
            camera = f"{make} {model}".strip()
            if camera and model.lower() in make.lower():
                camera = make
            result["camera"] = camera[:120]
            result["lens"] = str(exif.get(42036, "") or "").strip()[:120]
            result["iso"] = int(exif.get(34855, 0) or 0) or None

            aperture = _to_float(exif.get(33437))
            if aperture:
                result["aperture"] = f"f/{aperture:.1f}"
            result["shutter"] = _format_shutter(exif.get(33434))
            focal = _to_float(exif.get(37386))
            if focal:
                result["focal"] = f"{focal:.0f} mm"

            for tag in (36867, 36868, 306):
                parsed = _parse_exif_date(exif.get(tag))
                if parsed:
                    result["taken_at"] = parsed
                    break

            gps = exif.get_ifd(0x8825) if hasattr(exif, "get_ifd") else {}
            if gps:
                lat = _gps_value(gps.get(2), gps.get(1, "N"))
                lon = _gps_value(gps.get(4), gps.get(3, "E"))
                if lat is not None and lon is not None:
                    result["latitude"] = lat
                    result["longitude"] = lon
                    result["location"] = f"{lat:.4f}, {lon:.4f}"
    except Exception:
        # Corrupt or unsupported images remain in the library with basic metadata.
        pass

    return result
