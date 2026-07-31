# YouTube Playlist Converter

A small Windows desktop app that takes a YouTube **playlist** (or a single video)
and saves every item to a folder you choose as **MP3**, **FLAC**, or **MP4**.

## Features

- Paste a playlist URL, pick a folder, hit **Start**.
- MP3 (128/192/256/320 kbps), FLAC (lossless), or MP4 video (capped at the
  height you pick, up to 4K).
- One subfolder per playlist, tracks numbered `01 - Title` in playlist order.
- Title/artist metadata and the video thumbnail embedded as cover art.
- Remembers already-downloaded items, so re-running a playlist only fetches
  what's new.
- Download a slice of a playlist (`1-10`, `3,7,12`).
- Live progress, per-file and overall, with a cancel button and a log pane.
- Your folder and settings are remembered between runs.

## Setup (first time, ~3 minutes)

**1. Install Python** — https://www.python.org/downloads/ (3.9 or newer).
Tick **"Add python.exe to PATH"** in the installer.

**2. Install ffmpeg** — this is what actually converts the audio/video.
Easiest way, in PowerShell:

```powershell
winget install Gyan.FFmpeg
```

Then close and reopen PowerShell. Alternatively, download a build from
https://www.gyan.dev/ffmpeg/builds/ and either put `ffmpeg.exe` on your PATH or
drop it in an `ffmpeg\bin\` folder next to `run.bat` — the app looks there first.

**3. Run it** — double-click **`run.bat`**. The first launch creates a virtual
environment and installs `yt-dlp`; after that it starts straight away.

## Build a standalone .exe (optional)

Double-click **`build_exe.bat`**. It produces
`dist\YouTubePlaylistConverter.exe`, which runs on any Windows PC with no Python
installed. If you put `ffmpeg\bin\ffmpeg.exe` next to the script before
building, ffmpeg is baked into the exe too, so the result is fully
self-contained.

## Using it

| Field | What it does |
|---|---|
| **URL** | Any YouTube playlist or video link. Playlists are expanded automatically. |
| **Save to folder** | Where files land. Defaults to `Music\YouTube Downloads`. |
| **Format** | MP3, FLAC, or MP4. The quality dropdown changes to match. |
| **Subfolder per playlist** | Files go into `<folder>\<Playlist name>\`. Single videos go into `Single Videos`. |
| **Number tracks** | Prefixes `01 - `, `02 - ` … in playlist order. |
| **Skip already downloaded** | Keeps a `.downloaded.txt` index in the output folder. |
| **Items** | Blank for everything, or a range like `1-10` / `3,7,12`. |

Cancel stops after the file in flight finishes downloading — anything already
saved stays put.

## Running from source / on Mac & Linux

The GUI is plain Tkinter and the engine has no OS-specific code, so it works
anywhere Python does:

```bash
pip install -r requirements.txt
python -m ytpl
```

(On Linux you may need `sudo apt install python3-tk`.)

## Tests

```bash
pip install pytest yt-dlp
python -m pytest tests -q
```

## Layout

```
ytpl/converter.py   download + conversion engine (no GUI imports, unit tested)
ytpl/gui.py         Tkinter window, threading, progress plumbing
ytpl/config.py      settings persisted to %APPDATA%\YouTubePlaylistConverter
launcher.py         entry point for PyInstaller
run.bat             set up venv and launch
build_exe.bat       build the standalone .exe
```

## Note

Downloading is subject to YouTube's Terms of Service and copyright law in your
country. Use it for content you own or that is licensed for download.
