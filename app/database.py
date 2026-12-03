"""OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03

SQLite storage and local application data.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent


def default_data_dir() -> Path:
    """Keep private library metadata outside the source checkout."""
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "OpenPhotos"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "OpenPhotos"
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "openphotos"


DATA_DIR = Path(os.environ.get("OPENPHOTOS_DATA_DIR") or default_data_dir())
THUMB_DIR = DATA_DIR / "thumbs"
DB_PATH = DATA_DIR / "openphotos.db"

_write_lock = threading.RLock()


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)


def connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS photos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    path         TEXT NOT NULL UNIQUE,
    root         TEXT NOT NULL DEFAULT '',
    filename     TEXT NOT NULL,
    folder       TEXT NOT NULL DEFAULT '',
    ext          TEXT NOT NULL DEFAULT '',
    kind         TEXT NOT NULL DEFAULT 'photo',
    size         INTEGER NOT NULL DEFAULT 0,
    mtime        REAL NOT NULL DEFAULT 0,
    taken_at     REAL NOT NULL DEFAULT 0,
    width        INTEGER,
    height       INTEGER,
    camera       TEXT NOT NULL DEFAULT '',
    lens         TEXT NOT NULL DEFAULT '',
    iso          INTEGER,
    aperture     TEXT NOT NULL DEFAULT '',
    shutter      TEXT NOT NULL DEFAULT '',
    focal        TEXT NOT NULL DEFAULT '',
    latitude     REAL,
    longitude    REAL,
    location     TEXT NOT NULL DEFAULT '',
    title        TEXT NOT NULL DEFAULT '',
    orientation  INTEGER NOT NULL DEFAULT 0,
    fingerprint  TEXT NOT NULL DEFAULT '',
    favorite     INTEGER NOT NULL DEFAULT 0,
    archived     INTEGER NOT NULL DEFAULT 0,
    trashed      INTEGER NOT NULL DEFAULT 0,
    indexed_at   REAL NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_photos_taken_at ON photos(taken_at DESC);
CREATE INDEX IF NOT EXISTS idx_photos_kind ON photos(kind);
CREATE INDEX IF NOT EXISTS idx_photos_folder ON photos(folder);
CREATE INDEX IF NOT EXISTS idx_photos_flags ON photos(favorite, archived, trashed);
CREATE INDEX IF NOT EXISTS idx_photos_fingerprint ON photos(fingerprint);
CREATE INDEX IF NOT EXISTS idx_photos_root ON photos(root);

CREATE TABLE IF NOT EXISTS albums (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS album_photos (
    album_id  INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    photo_id  INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    added_at  REAL NOT NULL,
    PRIMARY KEY (album_id, photo_id)
);

CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL DEFAULT 'scan',
    status       TEXT NOT NULL DEFAULT 'running',
    path         TEXT NOT NULL DEFAULT '',
    total        INTEGER NOT NULL DEFAULT 0,
    processed    INTEGER NOT NULL DEFAULT 0,
    added        INTEGER NOT NULL DEFAULT 0,
    updated      INTEGER NOT NULL DEFAULT 0,
    removed      INTEGER NOT NULL DEFAULT 0,
    message      TEXT NOT NULL DEFAULT '',
    started_at   REAL NOT NULL,
    finished_at  REAL
);
"""


def init_db() -> None:
    ensure_dirs()
    with _write_lock, connect() as conn:
        conn.executescript(SCHEMA)
        conn.execute(
            "UPDATE tasks SET status = 'error', message = 'Interrupted by restart', "
            "finished_at = ? WHERE status = 'running'",
            (time.time(),),
        )
        defaults = {
            "library_path": "",
            "scan_recursive": "1",
            "include_hidden": "0",
            "last_scan": "",
            "last_scan_count": "0",
            "version": "1.1.0",
        }
        conn.execute("DELETE FROM settings WHERE key = 'developer'")
        conn.execute("UPDATE settings SET value = '1.1.0' WHERE key = 'version'")
        for key, value in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                (key, value),
            )


def get_setting(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with _write_lock, connect() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )


def all_settings() -> dict[str, str]:
    with connect() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def json_dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
