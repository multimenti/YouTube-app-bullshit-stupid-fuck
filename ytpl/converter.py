"""Download/convert engine built on yt-dlp + ffmpeg.

Deliberately free of any GUI imports so it can be unit tested and reused.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
from dataclasses import dataclass
from typing import Any, Callable

AUDIO_BITRATES = ["128", "192", "256", "320"]
VIDEO_HEIGHTS = ["2160", "1440", "1080", "720", "480", "360"]
FORMATS = ["mp3", "mp4", "flac"]

ARCHIVE_NAME = ".downloaded.txt"


class Cancelled(Exception):
    """Raised inside yt-dlp hooks to abort an in-flight download."""


@dataclass
class Job:
    url: str
    output_dir: str
    fmt: str = "mp3"
    audio_quality: str = "192"
    video_quality: str = "1080"
    playlist_subfolder: bool = True
    number_tracks: bool = True
    embed_metadata: bool = True
    embed_thumbnail: bool = True
    skip_existing: bool = True
    playlist_items: str = ""


def find_ffmpeg() -> str | None:
    """Return a directory containing ffmpeg, or None if it cannot be found.

    Looks next to the app first (so a bundled ffmpeg wins), then on PATH.
    """
    roots = []
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(sys.executable))
    roots.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for root in roots:
        for candidate in (os.path.join(root, "ffmpeg", "bin"), os.path.join(root, "ffmpeg"), root):
            for exe in ("ffmpeg.exe", "ffmpeg"):
                if os.path.isfile(os.path.join(candidate, exe)):
                    return candidate
    found = shutil.which("ffmpeg")
    if found:
        return os.path.dirname(found)
    return None


def build_outtmpl(job: Job) -> str:
    """Build the yt-dlp output template for a job.

    ``%(playlist_index&{:02d} - |)s`` numbers playlist entries and collapses to
    nothing for standalone videos, so the same template serves both.
    """
    parts = [job.output_dir]
    if job.playlist_subfolder:
        parts.append("%(playlist_title|Single Videos)s")
    name = "%(playlist_index&{:02d} - |)s" if job.number_tracks else ""
    name += "%(title)s.%(ext)s"
    parts.append(name)
    return os.path.join(*parts)


def build_format_selector(job: Job) -> str:
    if job.fmt == "mp4":
        h = job.video_quality
        return (
            f"bestvideo[height<=?{h}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<=?{h}]+bestaudio/"
            f"best[height<=?{h}]/best"
        )
    return "bestaudio/best"


def build_postprocessors(job: Job) -> list[dict[str, Any]]:
    pps: list[dict[str, Any]] = []
    if job.fmt in ("mp3", "flac"):
        pps.append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": job.fmt,
                # Ignored for flac (lossless), used as the bitrate for mp3.
                "preferredquality": job.audio_quality if job.fmt == "mp3" else "0",
            }
        )
    if job.embed_metadata:
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
    if job.embed_thumbnail:
        pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
    return pps


def build_ydl_opts(job: Job, *, ffmpeg_dir: str | None = None, **extra: Any) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "format": build_format_selector(job),
        "outtmpl": build_outtmpl(job),
        "postprocessors": build_postprocessors(job),
        "writethumbnail": job.embed_thumbnail,
        "windowsfilenames": True,
        "ignoreerrors": True,
        "noplaylist": False,
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "consoletitle": False,
        "retries": 5,
        "fragment_retries": 5,
    }
    if job.fmt == "mp4":
        opts["merge_output_format"] = "mp4"
    if job.playlist_items.strip():
        opts["playlist_items"] = job.playlist_items.strip()
    if job.skip_existing:
        opts["download_archive"] = os.path.join(job.output_dir, ARCHIVE_NAME)
    if ffmpeg_dir:
        opts["ffmpeg_location"] = ffmpeg_dir
    opts.update(extra)
    return opts


class _Logger:
    """Adapter that funnels yt-dlp's logging into the event callback."""

    def __init__(self, emit: Callable[..., None]):
        self._emit = emit

    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug] "):
            self._emit("log", message=msg)

    def info(self, msg: str) -> None:
        self._emit("log", message=msg)

    def warning(self, msg: str) -> None:
        self._emit("log", message=f"WARNING: {msg}")

    def error(self, msg: str) -> None:
        self._emit("log", message=f"ERROR: {msg}")


class Converter:
    """Runs one job. Instantiate, then call run() (typically on a thread)."""

    def __init__(self, job: Job, on_event: Callable[[dict[str, Any]], None]):
        self.job = job
        self._on_event = on_event
        self._cancel = threading.Event()
        self.completed = 0
        self.failed = 0
        self.total = 0

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _emit(self, kind: str, **payload: Any) -> None:
        payload["type"] = kind
        self._on_event(payload)

    # -- yt-dlp hooks -----------------------------------------------------
    def _progress_hook(self, d: dict[str, Any]) -> None:
        if self._cancel.is_set():
            raise Cancelled()
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            pct = (done / total * 100) if total else 0.0
            self._emit(
                "progress",
                percent=pct,
                speed=d.get("speed"),
                eta=d.get("eta"),
                filename=os.path.basename(d.get("filename") or ""),
            )
        elif status == "finished":
            self._emit("progress", percent=100.0, filename=os.path.basename(d.get("filename") or ""))
            self._emit("log", message="Converting...")
        elif status == "error":
            self.failed += 1

    def _postprocessor_hook(self, d: dict[str, Any]) -> None:
        if self._cancel.is_set():
            raise Cancelled()
        if d.get("status") == "finished" and d.get("postprocessor") == "MoveFiles":
            self.completed += 1
            info = d.get("info_dict") or {}
            self._emit(
                "item_done",
                title=info.get("title") or "",
                path=info.get("filepath") or "",
                completed=self.completed,
                total=self.total,
            )

    # -- main entry point -------------------------------------------------
    def run(self) -> dict[str, Any]:
        import yt_dlp  # imported late so the module stays importable without it

        job = self.job
        os.makedirs(job.output_dir, exist_ok=True)

        ffmpeg_dir = find_ffmpeg()
        if ffmpeg_dir is None:
            self._emit(
                "log",
                message="WARNING: ffmpeg was not found. Conversion to "
                f"{job.fmt.upper()} will fail. See the README for install steps.",
            )

        opts = build_ydl_opts(
            job,
            ffmpeg_dir=ffmpeg_dir,
            progress_hooks=[self._progress_hook],
            postprocessor_hooks=[self._postprocessor_hook],
            logger=_Logger(self._emit),
        )

        self._emit("status", message="Reading playlist...")
        try:
            with yt_dlp.YoutubeDL({**opts, "extract_flat": "in_playlist", "skip_download": True}) as ydl:
                info = ydl.extract_info(job.url, download=False, process=False)
            entries = info.get("entries") if isinstance(info, dict) else None
            self.total = len(list(entries)) if entries is not None else 1
        except Cancelled:
            return self._finish(cancelled=True)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            self._emit("log", message=f"Could not pre-scan the URL: {exc}")
            self.total = 0

        self._emit(
            "status",
            message=f"Downloading {self.total or '?'} item(s) as {job.fmt.upper()}...",
            total=self.total,
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([job.url])
        except Cancelled:
            return self._finish(cancelled=True)
        except Exception as exc:  # noqa: BLE001
            self._emit("log", message=f"ERROR: {exc}")
            return self._finish(error=str(exc))
        return self._finish()

    def _finish(self, *, cancelled: bool = False, error: str | None = None) -> dict[str, Any]:
        result = {
            "completed": self.completed,
            "total": self.total,
            "failed": self.failed,
            "cancelled": cancelled,
            "error": error,
            "output_dir": self.job.output_dir,
        }
        self._emit("done", **result)
        return result
