"""OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03

Local HTTP API and static file server.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

if __package__ in (None, ""):
    # Allow `python app/server.py` as well as `python -m app.server`.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.database import APP_ROOT, all_settings, connect, get_setting, init_db, set_setting
    from app.metadata import mime_for
    from app.scanner import start_scan
    from app.thumbnails import get_thumb
else:
    from .database import APP_ROOT, all_settings, connect, get_setting, init_db, set_setting
    from .metadata import mime_for
    from .scanner import start_scan
    from .thumbnails import get_thumb

STATIC_DIR = APP_ROOT / "app" / "static"
VERSION = "1.1.0"

VIEWS = {
    "photos", "search", "albums", "album", "favorites", "videos", "documents",
    "archive", "trash", "places", "duplicates", "settings", "memories",
}

SORT_SQL = {
    "newest": "p.taken_at DESC, p.id DESC",
    "oldest": "p.taken_at ASC, p.id ASC",
    "name": "p.filename COLLATE NOCASE ASC",
    "size": "p.size DESC",
    "recent": "p.mtime DESC, p.id DESC",
}


def _hidden_dir(path: str) -> bool:
    name = os.path.basename(path.rstrip("\\/"))
    if name.startswith("."):
        return True
    try:
        attrs = os.stat(path).st_file_attributes  # type: ignore[attr-defined]
        return bool(attrs & (0x2 | 0x400))  # hidden or reparse point / junction
    except (AttributeError, OSError):
        return False


def _drive_list() -> list[str]:
    if os.name == "nt":
        try:
            import ctypes

            bits = ctypes.windll.kernel32.GetLogicalDrives()
            return [f"{chr(65 + index)}:\\" for index in range(26) if bits & (1 << index)]
        except Exception:
            return [f"{letter}:\\" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.isdir(f"{letter}:\\")]
    return ["/"]


def photo_dict(row) -> dict:
    photo_id = int(row["id"])
    return {
        "id": photo_id,
        "path": row["path"],
        "filename": row["filename"],
        "folder": row["folder"],
        "ext": row["ext"],
        "kind": row["kind"],
        "size": int(row["size"] or 0),
        "mtime": float(row["mtime"] or 0),
        "takenAt": float(row["takenAt"] if "takenAt" in row.keys() else row["taken_at"] or 0),
        "width": row["width"],
        "height": row["height"],
        "camera": row["camera"],
        "lens": row["lens"],
        "iso": row["iso"],
        "aperture": row["aperture"],
        "shutter": row["shutter"],
        "focal": row["focal"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "location": row["location"],
        "title": row["title"],
        "favorite": bool(row["favorite"]),
        "archived": bool(row["archived"]),
        "trashed": bool(row["trashed"]),
        "thumb": f"/api/photos/{photo_id}/thumb",
        "file": f"/api/photos/{photo_id}/file",
    }


def _like(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _like_clause(columns: list[str]) -> tuple[str, list[str]]:
    return "(" + " OR ".join(f"{col} LIKE ? ESCAPE '\\'" for col in columns) + ")", []


def _parse_date(value: str) -> float | None:
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).timestamp()
        except ValueError:
            continue
    return None


def _timeline_bucket(timestamp: float, level: str) -> tuple[str, str]:
    """Return (value, label) for a date bucket in the viewer's local timezone."""
    dt = datetime.fromtimestamp(float(timestamp))
    if level == "years":
        return f"{dt.year:04d}", f"{dt.year:04d}"
    if level == "months":
        return f"{dt.year:04d}-{dt.month:02d}", dt.strftime("%b")
    if level == "dates":
        return f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}", str(dt.day)
    return dt.strftime("%H:%M"), dt.strftime("%H:%M")


def _apply_search(where: list[str], args: list, query: str) -> None:
    for token in re.findall(r'"[^"]+"|\S+', query or ""):
        raw = token.strip('"')
        low = raw.lower()
        if ":" in low:
            key, value = low.split(":", 1)
            value = value.strip('"')
            truth = value in ("true", "1", "yes", "y")
            if key in ("favorite", "fav"):
                where.append("p.favorite = ?")
                args.append(1 if truth else 0)
            elif key in ("archived", "archive"):
                where.append("p.archived = ?")
                args.append(1 if truth else 0)
            elif key in ("trashed", "trash"):
                where.append("p.trashed = ?")
                args.append(1 if truth else 0)
            elif key in ("type", "kind"):
                kind = {
                    "image": "photo", "images": "photo", "photo": "photo", "photos": "photo",
                    "video": "video", "videos": "video", "movie": "video",
                    "doc": "document", "docs": "document", "document": "document",
                    "documents": "document",
                }.get(value)
                if kind:
                    where.append("p.kind = ?")
                    args.append(kind)
            elif key == "ext":
                where.append("p.ext = ?")
                args.append("." + value.lstrip("."))
            elif key in ("name", "file"):
                where.append("p.filename LIKE ? ESCAPE '\\'")
                args.append(_like(value))
            elif key in ("folder", "path"):
                where.append("p.folder LIKE ? ESCAPE '\\'")
                args.append(_like(value))
            elif key in ("camera", "model", "make"):
                where.append("p.camera LIKE ? ESCAPE '\\'")
                args.append(_like(value))
            elif key in ("place", "city", "location"):
                clause, _ = _like_clause(["p.location", "p.folder", "p.title"])
                where.append(clause)
                args.extend([_like(value)] * 3)
            elif key == "year" and value.isdigit():
                year = int(value)
                start = datetime(year, 1, 1).timestamp()
                end = datetime(min(year + 1, 9999), 1, 1).timestamp()
                where.append("p.taken_at >= ? AND p.taken_at < ?")
                args.extend([start, end])
            elif key in ("before", "after", "date"):
                stamp = _parse_date(value)
                if stamp is not None:
                    op = "<" if key == "before" else ">" if key == "after" else "="
                    if key == "date":
                        where.append("p.taken_at >= ? AND p.taken_at < ?")
                        args.extend([stamp, stamp + 86400])
                    else:
                        where.append(f"p.taken_at {op} ?")
                        args.append(stamp)
            else:
                clause, _ = _like_clause(["p.filename", "p.title", "p.folder"])
                where.append(clause)
                args.extend([_like(raw)] * 3)
        else:
            clause, _ = _like_clause(
                ["p.filename", "p.title", "p.folder", "p.camera", "p.location", "p.ext"]
            )
            where.append(clause)
            args.extend([_like(raw)] * 6)


def _apply_timeline_filters(
    where: list[str], args: list, params: dict[str, list[str]], through: str | None
) -> None:
    """Apply year/month/date/time drill-down filters up to ``through``."""
    levels = ("year", "month", "date", "time")
    depth = levels.index(through) if through in levels else -1
    expressions = {
        "year": (r"^\d{4}$", "strftime('%Y', p.taken_at, 'unixepoch', 'localtime') = ?"),
        "month": (r"^\d{4}-\d{2}$", "strftime('%Y-%m', p.taken_at, 'unixepoch', 'localtime') = ?"),
        "date": (r"^\d{4}-\d{2}-\d{2}$", "strftime('%Y-%m-%d', p.taken_at, 'unixepoch', 'localtime') = ?"),
        "time": (r"^\d{2}:\d{2}$", "strftime('%H:%M', p.taken_at, 'unixepoch', 'localtime') = ?"),
    }
    for index, level in enumerate(levels):
        if index > depth:
            break
        value = (params.get(level, [""])[0] or "").strip()
        pattern, expression = expressions[level]
        if re.fullmatch(pattern, value):
            where.append(expression)
            args.append(value)


def _build_photo_query(
    params: dict[str, list[str]], timeline_through: str | None = "time"
) -> tuple[str, list, str, list]:
    view = (params.get("view", ["photos"])[0] or "photos").lower()
    if view not in VIEWS:
        view = "photos"
    query = params.get("q", [""])[0] or ""
    where: list[str] = []
    args: list = []
    joins = ""

    if view == "trash":
        where.append("p.trashed = 1")
    else:
        where.append("p.trashed = 0")
        has_archived_filter = bool(re.search(r"(?:^|\s)archived:(?:true|1|yes)", query, re.I))
        if view == "archive":
            where.append("p.archived = 1")
        elif not has_archived_filter:
            where.append("p.archived = 0")

    if view == "favorites":
        where.append("p.favorite = 1")
    elif view == "memories":
        today = datetime.now()
        where.append("p.kind IN ('photo', 'video')")
        where.append("p.archived = 0")
        where.append("strftime('%m-%d', p.taken_at, 'unixepoch', 'localtime') = ?")
        where.append("p.taken_at < ?")
        args.extend([today.strftime("%m-%d"), datetime(today.year, 1, 1).timestamp()])
    elif view in ("videos", "video"):
        where.append("p.kind = 'video'")
    elif view == "documents":
        where.append("p.kind = 'document'")
    elif view == "photos":
        where.append("p.kind IN ('photo', 'video')")

    album_id = params.get("album_id", [""])[0]
    if album_id and str(album_id).isdigit():
        joins = "JOIN album_photos ap ON ap.photo_id = p.id AND ap.album_id = ?"
        args.append(int(album_id))

    fingerprint = params.get("fingerprint", [""])[0]
    if fingerprint:
        where.append("p.fingerprint = ?")
        args.append(fingerprint)

    place_key = params.get("place_key", [""])[0]
    if place_key and "|" in place_key:
        lat, lon = place_key.split("|", 1)
        try:
            where.append("ROUND(p.latitude, 2) = ? AND ROUND(p.longitude, 2) = ?")
            args.extend([float(lat), float(lon)])
        except ValueError:
            pass

    if query:
        _apply_search(where, args, query)
    _apply_timeline_filters(where, args, params, timeline_through)

    sort = params.get("sort", ["newest"])[0]
    order = SORT_SQL.get(sort, SORT_SQL["newest"])
    return " AND ".join(where), args, order, joins


def _album_dict(conn, row) -> dict:
    album_id = int(row["id"])
    keys = row.keys()
    covers = conn.execute(
        "SELECT p.id FROM album_photos ap JOIN photos p ON p.id = ap.photo_id "
        "WHERE ap.album_id = ? ORDER BY p.taken_at DESC LIMIT 4",
        (album_id,),
    ).fetchall()
    return {
        "id": album_id,
        "name": row["name"],
        "description": row["description"],
        "createdAt": float(row["created_at"] or 0),
        "count": int((row["count"] if "count" in keys else 0) or 0),
        "startAt": row["start_at"] if "start_at" in keys else None,
        "endAt": row["end_at"] if "end_at" in keys else None,
        "covers": [f"/api/photos/{int(c['id'])}/thumb?size=260" for c in covers],
    }


def _credentials_for_file(row) -> tuple[bytes, str, str]:
    path = row["path"]
    mime = mime_for(path)
    name = row["filename"]
    disposition = "attachment" if row["kind"] == "document" else "inline"
    return path, mime, f'{disposition}; filename*=UTF-8\'\'{name}'


class OpenPhotosHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"OpenPhotos/{VERSION}"
    sys_version = ""

    # ---------- low-level helpers ----------

    def log_message(self, fmt: str, *args) -> None:
        if os.environ.get("OPENPHOTOS_VERBOSE"):
            sys.stderr.write(f"[OpenPhotos] {fmt % args}\n")

    def _send_bytes(self, data: bytes, content_type: str, status: int = 200, headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD" and data:
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_json(self, data, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status)

    def _error(self, message: str, status: int = 400) -> None:
        self._send_json({"error": message}, status)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    def _serve_static(self, path: str) -> None:
        relative = path.lstrip("/") or "index.html"
        if relative.endswith("/"):
            relative += "index.html"
        target = (STATIC_DIR / unquote(relative)).resolve()
        root = STATIC_DIR.resolve()
        if root not in target.parents and target != root:
            self._error("Forbidden", 403)
            return
        if not target.is_file():
            target = STATIC_DIR / "index.html"
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "image/svg+xml"):
            content_type += "; charset=utf-8"
        try:
            self._send_bytes(target.read_bytes(), content_type)
        except OSError:
            self._error("Not found", 404)

    # ---------- routes ----------

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        params = parse_qs(parsed.query, keep_blank_values=True)
        try:
            if path == "/api/status" or path == "/api/health":
                return self._status()
            if path == "/api/scan/status":
                return self._scan_status(params)
            if path == "/api/settings":
                return self._send_json(all_settings())
            if path == "/api/folders":
                return self._folders(params)
            if path == "/api/photos":
                return self._list_photos(params)
            if path == "/api/timeline":
                return self._timeline(params)
            if path == "/api/albums":
                return self._list_albums()
            if path == "/api/places":
                return self._places()
            if path == "/api/duplicates":
                return self._duplicates()
            match = re.match(r"^/api/photos/(\d+)/thumb$", path)
            if match:
                return self._thumb(int(match.group(1)), params)
            match = re.match(r"^/api/photos/(\d+)/file$", path)
            if match:
                return self._file(int(match.group(1)), params)
            match = re.match(r"^/api/photos/(\d+)/info$", path)
            if match:
                return self._info(int(match.group(1)))
            if path.startswith("/api/"):
                return self._error("Unknown endpoint", 404)
            return self._serve_static(path)
        except Exception as exc:  # noqa: BLE001 - keep the local server alive
            self._error(str(exc)[:500], 500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json()
        try:
            if path == "/api/scan":
                return self._scan(body)
            if path == "/api/settings":
                allowed = {
                    "library_path", "scan_recursive", "include_hidden", "theme",
                    "layout", "sort", "grid_size",
                }
                with connect() as conn:
                    for key, value in body.items():
                        if key in allowed:
                            conn.execute(
                                "INSERT INTO settings(key, value) VALUES (?, ?) "
                                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                                (key, str(value)),
                            )
                return self._send_json(all_settings())
            if path == "/api/photos/bulk":
                return self._bulk(body)
            if path == "/api/albums":
                return self._create_album(body)
            match = re.match(r"^/api/albums/(\d+)/photos$", path)
            if match:
                return self._add_to_album(int(match.group(1)), body)
            return self._error("Unknown endpoint", 404)
        except Exception as exc:  # noqa: BLE001
            self._error(str(exc)[:500], 500)

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json()
        try:
            match = re.match(r"^/api/photos/(\d+)$", path)
            if match:
                return self._patch_photo(int(match.group(1)), body)
            match = re.match(r"^/api/albums/(\d+)$", path)
            if match:
                return self._patch_album(int(match.group(1)), body)
            return self._error("Unknown endpoint", 404)
        except Exception as exc:  # noqa: BLE001
            self._error(str(exc)[:500], 500)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            match = re.match(r"^/api/albums/(\d+)/photos/(\d+)$", path)
            if match:
                with connect() as conn:
                    conn.execute(
                        "DELETE FROM album_photos WHERE album_id = ? AND photo_id = ?",
                        (int(match.group(1)), int(match.group(2))),
                    )
                return self._send_json({"ok": True})
            match = re.match(r"^/api/albums/(\d+)$", path)
            if match:
                with connect() as conn:
                    conn.execute("DELETE FROM albums WHERE id = ?", (int(match.group(1)),))
                return self._send_json({"ok": True})
            return self._error("Unknown endpoint", 404)
        except Exception as exc:  # noqa: BLE001
            self._error(str(exc)[:500], 500)

    # ---------- implementations ----------

    def _status(self) -> None:
        with connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(kind = 'photo') AS photos, SUM(kind = 'video') AS videos, "
                "SUM(kind = 'document') AS documents, SUM(favorite = 1) AS favorites, "
                "SUM(archived = 1) AS archived, SUM(trashed = 1) AS trashed, "
                "SUM(latitude IS NOT NULL) AS places "
                "FROM photos"
            ).fetchone()
            counts = {key: int(row[key] or 0) for key in row.keys()}
        self._send_json({
            "app": "OpenPhotos",
            "version": VERSION,
            "libraryPath": get_setting("library_path"),
            "lastScan": get_setting("last_scan"),
            "counts": counts,
            "hasLibrary": bool(get_setting("library_path")),
            "pillow": _pillow_available(),
        })

    def _scan_status(self, params) -> None:
        task_id = params.get("id", [""])[0]
        with connect() as conn:
            if task_id.isdigit():
                row = conn.execute("SELECT * FROM tasks WHERE id = ?", (int(task_id),)).fetchone()
            else:
                row = conn.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return self._send_json({"task": None})
        self._send_json({
            "task": {
                "id": int(row["id"]), "status": row["status"], "path": row["path"],
                "total": int(row["total"]), "processed": int(row["processed"]),
                "added": int(row["added"]), "updated": int(row["updated"]),
                "removed": int(row["removed"]), "message": row["message"],
                "startedAt": float(row["started_at"]),
                "finishedAt": row["finished_at"],
            }
        })

    def _folders(self, params) -> None:
        """Browse directories on the local machine for folder selection."""
        requested = (params.get("path", [""])[0] or "").strip()
        target = ""
        if requested:
            target = os.path.normpath(os.path.abspath(requested))
            if not os.path.isdir(target):
                return self._error(f"Folder not found: {requested}", 404)

        entries: list[dict] = []
        truncated = False
        if target:
            try:
                with os.scandir(target) as scanner:
                    for entry in scanner:
                        try:
                            if not entry.is_dir(follow_symlinks=False) or _hidden_dir(entry.path):
                                continue
                        except OSError:
                            continue
                        entries.append({"name": entry.name, "path": entry.path})
            except OSError as exc:
                return self._error(f"Cannot open folder: {exc}", 400)
            entries.sort(key=lambda item: item["name"].lower())
            truncated = len(entries) > 1000
            entries = entries[:1000]

        parent = os.path.dirname(target) if target else ""
        if parent and os.path.normcase(parent) == os.path.normcase(target):
            parent = ""

        home = os.path.expanduser("~")
        quick_candidates = [
            ("Pictures", os.path.join(home, "Pictures")),
            ("Downloads", os.path.join(home, "Downloads")),
            ("Desktop", os.path.join(home, "Desktop")),
        ]
        quick = []
        for label, candidate in quick_candidates:
            if os.path.isdir(candidate):
                quick.append({"name": label, "path": os.path.normpath(candidate)})

        self._send_json({
            "path": target,
            "parent": parent,
            "drives": _drive_list(),
            "entries": entries,
            "quick": quick,
            "truncated": truncated,
        })

    def _scan(self, body) -> None:
        path = str(body.get("path") or get_setting("library_path") or "").strip()
        if not path:
            return self._error("Enter a photo folder path or choose one with Browse.")
        if not os.path.isdir(path):
            return self._error(f"Folder not found: {path}", 404)
        with connect() as conn:
            running = conn.execute(
                "SELECT id FROM tasks WHERE status = 'running' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if running:
            return self._send_json({"taskId": int(running["id"]), "alreadyRunning": True})
        recursive = bool(body.get("recursive", True))
        include_hidden = bool(body.get("includeHidden", False))
        task_id = start_scan(path, recursive, include_hidden)
        self._send_json({"taskId": task_id})

    def _list_photos(self, params) -> None:
        where, args, order, joins = _build_photo_query(params)
        try:
            offset = max(0, int(params.get("offset", ["0"])[0]))
            limit = min(500, max(1, int(params.get("limit", ["120"])[0])))
        except ValueError:
            offset, limit = 0, 120
        with connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS n FROM photos p {joins} WHERE {where}", args
            ).fetchone()["n"]
            rows = conn.execute(
                f"SELECT p.* FROM photos p {joins} WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ).fetchall()
        self._send_json({
            "items": [photo_dict(row) for row in rows],
            "total": int(total),
            "offset": offset,
            "limit": limit,
            "nextOffset": offset + len(rows) if offset + len(rows) < total else None,
        })

    def _timeline(self, params) -> None:
        level = (params.get("level", ["years"])[0] or "years").lower()
        if level not in ("years", "months", "dates", "times"):
            level = "years"
        through = {"years": None, "months": "year", "dates": "month", "times": "date"}[level]
        where, args, _order, joins = _build_photo_query(params, timeline_through=through)
        with connect() as conn:
            rows = conn.execute(
                f"SELECT p.taken_at FROM photos p {joins} WHERE {where}", args
            ).fetchall()
        buckets: dict[str, dict] = {}
        for row in rows:
            try:
                value, label = _timeline_bucket(float(row["taken_at"] or 0), level)
            except (OSError, OverflowError, ValueError):
                continue
            bucket = buckets.setdefault(value, {"value": value, "label": label, "count": 0})
            bucket["count"] += 1
        items = sorted(buckets.values(), key=lambda item: item["value"], reverse=level != "times")
        self._send_json({"level": level, "items": items})

    def _thumb(self, photo_id: int, params) -> None:
        try:
            size = int(params.get("size", ["420"])[0])
        except ValueError:
            size = 420
        with connect() as conn:
            data, content_type = get_thumb(conn, photo_id, size)
        self._send_bytes(data, content_type)

    def _file(self, photo_id: int, params) -> None:
        with connect() as conn:
            row = conn.execute("SELECT path, filename, kind FROM photos WHERE id = ?", (photo_id,)).fetchone()
        if not row:
            return self._error("Photo not found", 404)
        path, mime, disposition = _credentials_for_file(row)
        if not os.path.isfile(path):
            return self._error("The original file is missing", 404)
        file_size = os.path.getsize(path)
        range_header = self.headers.get("Range")
        start, end = 0, file_size - 1
        status = 200
        if range_header:
            match = re.match(r"bytes=(\d*)-(\d*)", range_header)
            if match:
                first, last = match.group(1), match.group(2)
                if first:
                    start = int(first)
                    if last:
                        end = min(int(last), file_size - 1)
                elif last:
                    start = max(0, file_size - int(last))
                if start > end or start >= file_size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206

        length = max(0, end - start + 1)
        params_query = parse_qs(urlparse(self.path).query, keep_blank_values=True)
        download = params_query.get("download", ["0"])[0] in ("1", "true")
        if download:
            disposition = f'attachment; filename*=UTF-8\'\'{row["filename"]}'
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", disposition)
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(path, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(256 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _info(self, photo_id: int) -> None:
        with connect() as conn:
            row = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
            if not row:
                return self._error("Photo not found", 404)
            albums = conn.execute(
                "SELECT a.id, a.name FROM album_photos ap JOIN albums a ON a.id = ap.album_id "
                "WHERE ap.photo_id = ? ORDER BY a.name",
                (photo_id,),
            ).fetchall()
            duplicates = conn.execute(
                "SELECT COUNT(*) AS n FROM photos WHERE fingerprint = ? AND fingerprint != '' AND id != ?",
                (row["fingerprint"], photo_id),
            ).fetchone()["n"]
        data = photo_dict(row)
        data.update({
            "albums": [{"id": int(a["id"]), "name": a["name"]} for a in albums],
            "duplicates": int(duplicates),
            "path": row["path"],
        })
        self._send_json(data)

    def _patch_photo(self, photo_id: int, body) -> None:
        fields = []
        values = []
        for key in ("favorite", "archived", "trashed"):
            if key in body:
                fields.append(f"{key} = ?")
                values.append(1 if body[key] else 0)
        if not fields:
            return self._error("Nothing to update")
        with connect() as conn:
            cursor = conn.execute(
                f"UPDATE photos SET {', '.join(fields)} WHERE id = ?", (*values, photo_id)
            )
            if cursor.rowcount == 0:
                return self._error("Photo not found", 404)
            row = conn.execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
        self._send_json(photo_dict(row))

    def _bulk(self, body) -> None:
        ids = [int(x) for x in (body.get("ids") or []) if str(x).isdigit()]
        action = str(body.get("action") or "").lower()
        if not ids:
            return self._error("Select at least one item")
        with connect() as conn:
            if action == "favorite":
                conn.executemany("UPDATE photos SET favorite = 1 WHERE id = ?", [(i,) for i in ids])
            elif action == "unfavorite":
                conn.executemany("UPDATE photos SET favorite = 0 WHERE id = ?", [(i,) for i in ids])
            elif action == "archive":
                conn.executemany("UPDATE photos SET archived = 1 WHERE id = ?", [(i,) for i in ids])
            elif action == "unarchive":
                conn.executemany("UPDATE photos SET archived = 0 WHERE id = ?", [(i,) for i in ids])
            elif action == "trash":
                conn.executemany("UPDATE photos SET trashed = 1 WHERE id = ?", [(i,) for i in ids])
            elif action == "restore":
                conn.executemany(
                    "UPDATE photos SET trashed = 0, archived = 0 WHERE id = ?", [(i,) for i in ids]
                )
            elif action == "remove":
                conn.executemany("DELETE FROM photos WHERE id = ?", [(i,) for i in ids])
            elif action == "add_to_album":
                album_id = body.get("albumId")
                if not album_id or not str(album_id).isdigit():
                    return self._error("Choose an album")
                conn.executemany(
                    "INSERT OR IGNORE INTO album_photos(album_id, photo_id, added_at) VALUES (?, ?, ?)",
                    [(int(album_id), i, time.time()) for i in ids],
                )
            else:
                return self._error("Unknown action")
        self._send_json({"ok": True, "count": len(ids)})

    def _list_albums(self) -> None:
        with connect() as conn:
            rows = conn.execute(
                "SELECT a.*, COUNT(ap.photo_id) AS count, MIN(p.taken_at) AS start_at, "
                "MAX(p.taken_at) AS end_at FROM albums a "
                "LEFT JOIN album_photos ap ON ap.album_id = a.id "
                "LEFT JOIN photos p ON p.id = ap.photo_id "
                "GROUP BY a.id ORDER BY a.created_at DESC"
            ).fetchall()
            albums = [_album_dict(conn, row) for row in rows]
        self._send_json({"items": albums})

    def _create_album(self, body) -> None:
        name = str(body.get("name") or "").strip()
        if not name:
            return self._error("Album name is required")
        photo_ids = [int(x) for x in (body.get("photoIds") or []) if str(x).isdigit()]
        now = time.time()
        with connect() as conn:
            cursor = conn.execute(
                "INSERT INTO albums(name, description, created_at) VALUES (?, ?, ?)",
                (name[:120], str(body.get("description") or "")[:500], now),
            )
            album_id = int(cursor.lastrowid)
            conn.executemany(
                "INSERT OR IGNORE INTO album_photos(album_id, photo_id, added_at) VALUES (?, ?, ?)",
                [(album_id, i, now) for i in photo_ids],
            )
            row = conn.execute(
                "SELECT a.*, COUNT(ap.photo_id) AS count, MIN(p.taken_at) AS start_at, "
                "MAX(p.taken_at) AS end_at FROM albums a "
                "LEFT JOIN album_photos ap ON ap.album_id = a.id "
                "LEFT JOIN photos p ON p.id = ap.photo_id WHERE a.id = ? GROUP BY a.id",
                (album_id,),
            ).fetchone()
            album = _album_dict(conn, row)
        self._send_json(album, 201)

    def _patch_album(self, album_id: int, body) -> None:
        fields, values = [], []
        if "name" in body:
            name = str(body["name"]).strip()
            if not name:
                return self._error("Album name is required")
            fields.append("name = ?")
            values.append(name[:120])
        if "description" in body:
            fields.append("description = ?")
            values.append(str(body["description"])[:500])
        if not fields:
            return self._error("Nothing to update")
        with connect() as conn:
            conn.execute(f"UPDATE albums SET {', '.join(fields)} WHERE id = ?", (*values, album_id))
            row = conn.execute(
                "SELECT a.*, COUNT(ap.photo_id) AS count, MIN(p.taken_at) AS start_at, "
                "MAX(p.taken_at) AS end_at FROM albums a "
                "LEFT JOIN album_photos ap ON ap.album_id = a.id "
                "LEFT JOIN photos p ON p.id = ap.photo_id WHERE a.id = ? GROUP BY a.id",
                (album_id,),
            ).fetchone()
            if not row:
                return self._error("Album not found", 404)
            album = _album_dict(conn, row)
        self._send_json(album)

    def _add_to_album(self, album_id: int, body) -> None:
        ids = [int(x) for x in (body.get("photoIds") or []) if str(x).isdigit()]
        with connect() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO album_photos(album_id, photo_id, added_at) VALUES (?, ?, ?)",
                [(album_id, i, time.time()) for i in ids],
            )
        self._send_json({"ok": True})

    def _places(self) -> None:
        with connect() as conn:
            rows = conn.execute(
                "SELECT id, filename, latitude, longitude, taken_at, path FROM photos "
                "WHERE trashed = 0 AND archived = 0 AND latitude IS NOT NULL "
                "AND longitude IS NOT NULL ORDER BY taken_at DESC"
            ).fetchall()
        clusters: dict[str, dict] = {}
        points = []
        for row in rows:
            lat, lon = float(row["latitude"]), float(row["longitude"])
            key = f"{round(lat, 2)}|{round(lon, 2)}"
            points.append({
                "id": int(row["id"]), "lat": lat, "lon": lon,
                "title": row["filename"], "takenAt": float(row["taken_at"] or 0),
            })
            cluster = clusters.setdefault(key, {
                "key": key, "lat": round(lat, 2), "lon": round(lon, 2),
                "count": 0, "cover": f"/api/photos/{int(row['id'])}/thumb?size=360",
                "label": f"{lat:.3f}°, {lon:.3f}°", "latest": float(row["taken_at"] or 0),
            })
            cluster["count"] += 1
        self._send_json({
            "points": points,
            "clusters": sorted(clusters.values(), key=lambda c: c["count"], reverse=True),
            "total": len(rows),
        })

    def _duplicates(self) -> None:
        with connect() as conn:
            groups = conn.execute(
                "SELECT fingerprint, COUNT(*) AS count, MAX(size) AS size FROM photos "
                "WHERE trashed = 0 AND fingerprint != '' GROUP BY fingerprint "
                "HAVING count > 1 ORDER BY count DESC LIMIT 200"
            ).fetchall()
            result = []
            for group in groups:
                rows = conn.execute(
                    "SELECT id, filename, size FROM photos WHERE fingerprint = ? AND trashed = 0 "
                    "ORDER BY taken_at DESC LIMIT 24",
                    (group["fingerprint"],),
                ).fetchall()
                result.append({
                    "fingerprint": group["fingerprint"],
                    "count": int(group["count"]),
                    "size": int(group["size"] or 0),
                    "cover": f"/api/photos/{int(rows[0]['id'])}/thumb?size=360",
                    "name": rows[0]["filename"],
                })
        self._send_json({"items": result})


def _pillow_available() -> bool:
    try:
        import PIL  # noqa: F401

        return True
    except ImportError:
        return False


def _free_port(preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), OpenPhotosHandler)
            server.server_close()
            return port
        except OSError:
            continue
    return preferred


def main() -> None:
    init_db()
    port = _free_port(int(os.environ.get("OPENPHOTOS_PORT", "8765")))
    url = f"http://127.0.0.1:{port}"
    server = ThreadingHTTPServer(("127.0.0.1", port), OpenPhotosHandler)
    server.daemon_threads = True
    print("\n  OpenPhotos")
    print(f"  Running at  {url}")
    print("  Press Ctrl+C to stop.\n")
    if os.environ.get("OPENPHOTOS_NO_BROWSER") != "1":
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  OpenPhotos stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
