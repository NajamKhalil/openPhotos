"""OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03

Background incremental library scanner.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .database import THUMB_DIR, connect
from .metadata import ALL_EXTS, SKIP_DIR_NAMES, read_metadata

MAX_FILES = 250_000
_scan_lock = threading.Lock()


def _hidden(path: str) -> bool:
    name = os.path.basename(path)
    if name.startswith(".") and name not in (".", ".."):
        return True
    try:
        attrs = os.stat(path).st_file_attributes  # type: ignore[attr-defined]
        return bool(attrs & 0x2)  # FILE_ATTRIBUTE_HIDDEN on Windows
    except (AttributeError, OSError):
        return False


def _superseded(conn, root: str) -> bool:
    """True when another scan has claimed the library since this one started."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'library_path'").fetchone()
    return bool(row and row["value"] and row["value"].lower() != root.lower())


def _clear_thumbs(photo_id: int) -> None:
    for file in THUMB_DIR.glob(f"{photo_id}_*"):
        try:
            file.unlink()
        except OSError:
            pass


def _update_task(conn, task_id: int, **fields) -> None:
    if not fields:
        return
    columns = ", ".join(f"{key} = ?" for key in fields)
    conn.execute(
        f"UPDATE tasks SET {columns} WHERE id = ?",
        (*fields.values(), task_id),
    )


def _collect_files(root: str, recursive: bool, include_hidden: bool) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        normalized_dirnames = []
        for name in dirnames:
            full = os.path.join(dirpath, name)
            if name.lower() in SKIP_DIR_NAMES:
                continue
            if not include_hidden and _hidden(full):
                continue
            normalized_dirnames.append(name)
        if not recursive:
            dirnames[:] = []
        else:
            dirnames[:] = normalized_dirnames

        for name in filenames:
            if Path(name).suffix.lower() not in ALL_EXTS:
                continue
            full = os.path.join(dirpath, name)
            if not include_hidden and _hidden(full):
                continue
            found.append(full)
            if len(found) >= MAX_FILES:
                return found
    return found


UPSERT_SQL = """
INSERT INTO photos (
    path, root, filename, folder, ext, kind, size, mtime, taken_at,
    width, height, camera, lens, iso, aperture, shutter, focal,
    latitude, longitude, location, title, orientation, fingerprint, indexed_at
) VALUES (
    :path, :root, :filename, :folder, :ext, :kind, :size, :mtime, :taken_at,
    :width, :height, :camera, :lens, :iso, :aperture, :shutter, :focal,
    :latitude, :longitude, :location, :title, :orientation, :fingerprint, :indexed_at
)
ON CONFLICT(path) DO UPDATE SET
    root = excluded.root,
    filename = excluded.filename,
    folder = excluded.folder,
    ext = excluded.ext,
    kind = excluded.kind,
    size = excluded.size,
    mtime = excluded.mtime,
    taken_at = excluded.taken_at,
    width = excluded.width,
    height = excluded.height,
    camera = excluded.camera,
    lens = excluded.lens,
    iso = excluded.iso,
    aperture = excluded.aperture,
    shutter = excluded.shutter,
    focal = excluded.focal,
    latitude = excluded.latitude,
    longitude = excluded.longitude,
    location = excluded.location,
    title = excluded.title,
    orientation = excluded.orientation,
    fingerprint = excluded.fingerprint,
    indexed_at = excluded.indexed_at
"""


def start_scan(path: str, recursive: bool = True, include_hidden: bool = False) -> int:
    """Queue a scan and return its task id."""
    root = os.path.normpath(os.path.abspath(path))
    with _scan_lock, connect() as conn:
        cursor = conn.execute(
            "INSERT INTO tasks(kind, status, path, message, started_at) "
            "VALUES ('scan', 'running', ?, 'Discovering files...', ?)",
            (root, time.time()),
        )
        task_id = int(cursor.lastrowid)

        # Claim the library immediately. If a previous scan was interrupted, its
        # rows may still be present; clear anything outside this root before the
        # worker starts so a half-finished scan can never repopulate the old folder.
        stale_ids = [
            int(row["id"])
            for row in conn.execute(
                "SELECT id FROM photos WHERE LOWER(root) <> LOWER(?)", (root,)
            ).fetchall()
        ]
        if stale_ids:
            conn.executemany(
                "DELETE FROM photos WHERE id = ?", [(photo_id,) for photo_id in stale_ids]
            )
            for photo_id in stale_ids:
                _clear_thumbs(photo_id)
            _update_task(conn, task_id, removed=len(stale_ids))
        conn.execute(
            "INSERT INTO settings(key, value) VALUES ('library_path', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (root,),
        )
    worker = threading.Thread(
        target=_run_scan,
        args=(task_id, root, recursive, include_hidden),
        name=f"openphotos-scan-{task_id}",
        daemon=True,
    )
    worker.start()
    return task_id


def _run_scan(task_id: int, root: str, recursive: bool, include_hidden: bool) -> None:
    conn = connect()
    initial = conn.execute("SELECT removed FROM tasks WHERE id = ?", (task_id,)).fetchone()
    removed = int(initial["removed"] or 0) if initial else 0
    added = updated = processed = 0
    try:
        if _superseded(conn, root):
            with conn:
                _update_task(
                    conn, task_id, status="error",
                    message="Superseded by a newer library scan",
                    finished_at=time.time(),
                )
            return

        candidates = _collect_files(root, recursive, include_hidden)
        with conn:
            _update_task(
                conn, task_id, total=len(candidates), message="Reading photo metadata..."
            )

        existing = {
            row["path"]: row
            for row in conn.execute(
                "SELECT id, path, mtime, size FROM photos WHERE root = ?", (root,)
            ).fetchall()
        }
        seen_ids: set[int] = set()
        now = time.time()
        workers = min(8, max(2, (os.cpu_count() or 2) * 2))

        def prepare(file_path: str):
            """Read a file in a worker thread; SQLite writes stay on this thread."""
            old = existing.get(file_path)
            try:
                stat = os.stat(file_path)
                if old and abs(float(old["mtime"]) - stat.st_mtime) < 0.5 and int(old["size"]) == stat.st_size:
                    return file_path, old, None
                meta = read_metadata(file_path)
                meta["root"] = root
                meta["indexed_at"] = now
                return file_path, old, meta
            except (OSError, ValueError):
                # Keep the existing record when a file is temporarily unreadable.
                return file_path, old, None

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for start in range(0, len(candidates), 200):
                batch = candidates[start:start + 200]
                futures = [pool.submit(prepare, file_path) for file_path in batch]
                for future in as_completed(futures):
                    file_path, old, meta = future.result()
                    processed += 1
                    try:
                        if meta is None:
                            if old:
                                seen_ids.add(int(old["id"]))
                            continue
                        conn.execute(UPSERT_SQL, meta)
                        row = conn.execute(
                            "SELECT id FROM photos WHERE path = ?", (file_path,)
                        ).fetchone()
                        if row:
                            seen_ids.add(int(row["id"]))
                            _clear_thumbs(int(row["id"]))
                        if old:
                            updated += 1
                        else:
                            added += 1
                    except Exception:
                        # A failed write must not make the scanner think the file vanished.
                        if old:
                            seen_ids.add(int(old["id"]))
                with conn:
                    _update_task(
                        conn,
                        task_id,
                        processed=processed,
                        added=added,
                        updated=updated,
                    )
            if _superseded(conn, root):
                with conn:
                    _update_task(
                        conn, task_id, status="error",
                        message="Superseded by a newer library scan",
                        finished_at=time.time(),
                    )
                return

        with conn:
            _update_task(conn, task_id, processed=processed, message="Cleaning up...")

        current_ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM photos WHERE root = ?", (root,)).fetchall()
        ]
        stale_ids = [photo_id for photo_id in current_ids if photo_id not in seen_ids]
        if stale_ids:
            conn.executemany(
                "DELETE FROM photos WHERE id = ?", [(photo_id,) for photo_id in stale_ids]
            )
            for photo_id in stale_ids:
                _clear_thumbs(photo_id)
            removed += len(stale_ids)

        # A library has exactly one root. Remove records from any other folder,
        # even if the settings path was changed before the scan started.
        other_ids = [
            int(r["id"])
            for r in conn.execute(
                "SELECT id FROM photos WHERE LOWER(root) <> LOWER(?)", (root,)
            ).fetchall()
        ]
        if other_ids:
            conn.executemany("DELETE FROM photos WHERE id = ?", [(photo_id,) for photo_id in other_ids])
            for photo_id in other_ids:
                _clear_thumbs(photo_id)
            removed += len(other_ids)

        count = conn.execute("SELECT COUNT(*) AS n FROM photos").fetchone()["n"]
        with conn:
            conn.executemany(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                [
                    ("library_path", root),
                    ("last_scan", str(now)),
                    ("last_scan_count", str(count)),
                    ("scan_recursive", "1" if recursive else "0"),
                    ("include_hidden", "1" if include_hidden else "0"),
                ],
            )
            _update_task(
                conn,
                task_id,
                status="done",
                processed=processed,
                total=len(candidates),
                added=added,
                updated=updated,
                removed=removed,
                message=f"Indexed {count:,} items from {root}",
                finished_at=time.time(),
            )
    except Exception as exc:  # Keep the task record useful when a scan fails.
        with conn:
            _update_task(
                conn,
                task_id,
                status="error",
                processed=processed,
                added=added,
                updated=updated,
                removed=removed,
                message=str(exc)[:500],
                finished_at=time.time(),
            )
    finally:
        conn.close()
