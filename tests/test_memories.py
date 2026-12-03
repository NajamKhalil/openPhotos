"""OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03

Exercise date-based memories through the local HTTP API with synthetic data.
"""

from __future__ import annotations

import gc
import json
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import urlopen

from app import database, server


class MemoriesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="openphotos-test-")
        root = Path(cls.temp.name)
        cls.storage = patch.multiple(
            database, DATA_DIR=root, THUMB_DIR=root / "thumbs", DB_PATH=root / "library.db",
        )
        cls.storage.start()
        database.init_db()
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), server.OpenPhotosHandler)
        cls.http.daemon_threads = True
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.http.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.thread.join()
        cls.storage.stop()
        # SQLite's transaction context does not close its connection; release
        # remaining collected connections before removing files on Windows.
        gc.collect()
        cls.temp.cleanup()

    def setUp(self):
        self.clock = Mock(wraps=datetime)
        self.clock.now.return_value = datetime(2026, 12, 3, 12)
        self.clock_patch = patch.object(server, "datetime", self.clock)
        self.clock_patch.start()
        self.addCleanup(self.clock_patch.stop)
        with database.connect() as conn:
            conn.execute("DELETE FROM photos")

    def add_photo(self, name, date, kind="photo", archived=0, trashed=0):
        with database.connect() as conn:
            conn.execute(
                "INSERT INTO photos(path, filename, taken_at, kind, archived, trashed) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (name, name, date.timestamp(), kind, archived, trashed),
            )

    def get(self, endpoint):
        with urlopen(self.base_url + endpoint, timeout=5) as response:
            return json.load(response)

    def test_only_matching_past_dates_and_visible_media_are_returned(self):
        self.add_photo("older.jpg", datetime(2020, 12, 3))
        self.add_photo("video.mp4", datetime(2025, 12, 3, 23, 59), kind="video")
        self.add_photo("today.jpg", datetime(2026, 12, 3))
        self.add_photo("future.jpg", datetime(2027, 12, 3))
        self.add_photo("other-day.jpg", datetime(2025, 12, 2, 23, 59))
        self.add_photo("other-month.jpg", datetime(2025, 11, 3))
        self.add_photo("archived.jpg", datetime(2025, 12, 3), archived=1)
        self.add_photo("trashed.jpg", datetime(2025, 12, 3), trashed=1)
        self.add_photo("document.pdf", datetime(2025, 12, 3), kind="document")
        result = self.get("/api/photos?view=memories")
        self.assertEqual(result["total"], 2)
        self.assertEqual([item["filename"] for item in result["items"]], ["video.mp4", "older.jpg"])

    def test_timeline_and_pagination_use_the_same_memory_filter(self):
        self.add_photo("older.jpg", datetime(2020, 12, 3))
        self.add_photo("newer.jpg", datetime(2025, 12, 3))
        self.add_photo("unrelated.jpg", datetime(2024, 1, 1))
        first = self.get("/api/photos?view=memories&limit=1")
        second = self.get(f"/api/photos?view=memories&limit=1&offset={first['nextOffset']}")
        self.assertEqual(first["items"][0]["filename"], "newer.jpg")
        self.assertEqual(second["items"][0]["filename"], "older.jpg")
        self.assertIsNone(second["nextOffset"])
        timeline = self.get("/api/timeline?view=memories&level=years")
        self.assertEqual([item["value"] for item in timeline["items"]], ["2025", "2020"])
        filtered = self.get("/api/photos?view=memories&year=2020")
        self.assertEqual(filtered["total"], 1)

    def test_leap_day_matches_only_prior_leap_days(self):
        self.clock.now.return_value = datetime(2028, 2, 29, 12)
        self.add_photo("leap.jpg", datetime(2024, 2, 29))
        self.add_photo("february.jpg", datetime(2027, 2, 28))
        self.add_photo("march.jpg", datetime(2027, 3, 1))
        self.add_photo("current.jpg", datetime(2028, 2, 29))
        result = self.get("/api/photos?view=memories")
        self.assertEqual([item["filename"] for item in result["items"]], ["leap.jpg"])

    def test_year_boundary_and_empty_results(self):
        self.clock.now.return_value = datetime(2026, 1, 1, 0, 1)
        self.assertEqual(self.get("/api/photos?view=memories")["items"], [])
        self.add_photo("previous.jpg", datetime(2025, 1, 1))
        self.add_photo("current.jpg", datetime(2026, 1, 1))
        self.add_photo("last-night.jpg", datetime(2025, 12, 31, 23, 59))
        result = self.get("/api/photos?view=memories")
        self.assertEqual([item["filename"] for item in result["items"]], ["previous.jpg"])

    def test_archive_search_cannot_reveal_archived_memories(self):
        self.add_photo("archived.jpg", datetime(2025, 12, 3), archived=1)
        self.assertEqual(self.get("/api/photos?view=memories&q=archived:true")["total"], 0)
        self.assertEqual(self.get("/api/photos?view=archive")["total"], 1)

    def test_legacy_developer_setting_is_removed(self):
        database.set_setting("developer", "Legacy personal attribution")
        database.init_db()
        self.assertNotIn("developer", self.get("/api/settings"))
        status = self.get("/api/status")
        self.assertNotIn("developer", status)
        self.assertEqual(status["version"], "1.1.0")


if __name__ == "__main__":
    unittest.main()
