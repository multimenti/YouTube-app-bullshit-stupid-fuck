"""Persisted user settings (output folder, last used format, options)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields

APP_NAME = "YouTubePlaylistConverter"


def default_output_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Music", "YouTube Downloads")


def config_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, APP_NAME)


def config_path() -> str:
    return os.path.join(config_dir(), "settings.json")


@dataclass
class Settings:
    output_dir: str = ""
    fmt: str = "mp3"
    audio_quality: str = "192"
    video_quality: str = "1080"
    playlist_subfolder: bool = True
    number_tracks: bool = True
    embed_metadata: bool = True
    embed_thumbnail: bool = True
    skip_existing: bool = True

    def __post_init__(self) -> None:
        if not self.output_dir:
            self.output_dir = default_output_dir()

    @classmethod
    def load(cls, path: str | None = None) -> "Settings":
        path = path or config_path()
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self, path: str | None = None) -> None:
        path = path or config_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(asdict(self), fh, indent=2)
        except OSError:
            pass  # settings are a convenience; never block the app on them
