<!--
  OpenPhotos | Maintainer: OpenPhotos contributors | Updated: 2026-12-03
  Project overview, setup and local data storage.
-->
# OpenPhotos

A local photo library inspired by the Google Photos web app.

OpenPhotos reads photos and videos directly from a folder you choose on your computer and presents them in a fast browser interface. Nothing is uploaded anywhere.

![OpenPhotos header](app/static/favicon.svg)

## What it does

The feature set is based on research of the Google Photos web experience (timeline, search, albums, places, favorites, archive, trash, videos, documents, sharing/download and cleanup), adapted to a local folder.

| Feature | Details |
| --- | --- |
| Folder scanning | Type a path or use the **Browse…** folder picker, include subfolders, skip hidden files, incremental re-scan |
| Folder picker | Navigate drives and folders visually from the welcome screen or Settings — no manual typing needed |
| Timeline | Photos grouped by month and year, newest first; a scrollable Year / Month / Date / Time rail lets you drill down to any moment |
| On this day | Rediscover photos and videos from today's month and day in previous years, excluding archived and trashed items |
| Smart search | Filename, title, folder, camera, EXIF location, date, year, extension; filters such as `type:video`, `favorite:true`, `camera:Canon`, `folder:2026`, `before:2025-01-01` |
| Albums | Create, rename, delete and add selected photos; cover collage built from album contents |
| Favorites | Star individual photos or a selection |
| Places | Read GPS from EXIF and plot photos on a world map; click a pin to see photos from that place |
| Videos | Video tiles with first-frame preview and a full-screen player |
| Documents | PDF and camera RAW files shown as document tiles |
| Duplicates | Groups likely duplicate files using size + content-sample fingerprints |
| Archive & Trash | Hide items without deleting the original files; restore at any time |
| Photo viewer | Full-screen lightbox, filmstrip, slideshow, detail panel with EXIF metadata, zoom, download and keyboard navigation |
| Details | Camera, lens, aperture, shutter, ISO, focal length, dimensions, size, folder and map link |
| Dark mode | Polished light and dark themes, persisted between runs |
| Shortcuts | `/` search, `←`/`→` navigate, `F` favorite, `I` info, `Space` slideshow, `Esc` close |

## Requirements

- Windows for the double-click launcher; the Python server also runs on macOS and Linux
- Python 3.10+
- Pillow (optional but recommended for thumbnails and EXIF): `pip install -r requirements.txt`

## Run

Double-click `run.bat`, or run this manually from the project folder:

```powershell
py -3 app\server.py
```

Then open <http://127.0.0.1:8765> (the app opens it automatically).

On macOS or Linux, install the requirements and run:

```sh
python3 -m pip install -r requirements.txt
python3 -m app.server
```

On the welcome screen, enter a folder path and click **Scan folder**, or press **Browse…** to select one visually. Folder shortcuts are discovered from the current user's home folder. Progress is shown live. After the first scan the library opens on the timeline. Click **Open photo folder** in the sidebar, or use **Settings → Browse…**, to switch to a different path.

Choose **On this day** in the sidebar to revisit memories from the same calendar date in earlier years. Dates use the server computer's local timezone and the photo's capture date (or file modification date when capture metadata is unavailable). February 29 matches only February 29 in earlier leap years.

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| `/` | Focus search |
| `←` / `→` | Previous / next photo in the viewer |
| `F` | Toggle favorite in the viewer |
| `I` | Toggle photo details |
| `Space` | Start / stop slideshow |
| `Esc` | Close viewer, modal or selection |

## Search examples

```text
beach
year:2025
type:video
favorite:true
camera:Canon
folder:Holiday
before:2024-01-01
ext:jpg
place:Beach
```

Search terms are combined with AND. Quote phrases for an exact fragment, for example `"IMG_2043"`.

## How it works

- `app/server.py` — local HTTP API and static file server; supports byte-range requests for video playback.
- `app/scanner.py` — background incremental folder scanner with progress tracking.
- `app/metadata.py` — supported extensions, EXIF/GPS extraction and duplicate fingerprints.
- `app/thumbnails.py` — cached JPEG thumbnails with SVG fallbacks for videos, documents and unsupported images.
- `app/database.py` — SQLite schema for photos, albums, settings and scan tasks.
- `app/static/` — the single-page interface (HTML, CSS, vanilla JavaScript).

## Local data and privacy

Private library data is stored **outside the source checkout** by default:

- Windows: `%LOCALAPPDATA%\OpenPhotos`
- macOS: `~/Library/Application Support/OpenPhotos`
- Linux: `$XDG_DATA_HOME/openphotos` (or `~/.local/share/openphotos`)

The folder contains `openphotos.db` and generated `thumbs/`. The database includes local file paths and photo metadata, along with favorite/archive/trash flags and albums. Keep this folder private. Set `OPENPHOTOS_DATA_DIR` to use a different location.

If upgrading from a version that used the project's `data/` directory, stop the server and move that directory's contents to the data location above before restarting.

Original files are never modified or deleted by OpenPhotos. The server binds to `127.0.0.1`; no account or cloud upload is required. Source control excludes databases, thumbnails, environment files and logs.

## Checks

```sh
python -m unittest discover -s tests
node --check app/static/app.js
```

## Acknowledgment

The interface is inspired by Google Photos. This independent project is not affiliated with Google.
