import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ytpl.config import Settings  # noqa: E402
from ytpl.converter import (  # noqa: E402
    Job,
    build_format_selector,
    build_outtmpl,
    build_postprocessors,
    build_ydl_opts,
)


def job(**kw):
    defaults = dict(url="https://example.com/playlist", output_dir=os.path.join("C:", "out"))
    defaults.update(kw)
    return Job(**defaults)


def test_outtmpl_numbers_playlist_items_and_uses_subfolder():
    tmpl = build_outtmpl(job(playlist_subfolder=True, number_tracks=True))
    assert "%(playlist_title|Single Videos)s" in tmpl
    assert "%(playlist_index&{:02d} - |)s%(title)s.%(ext)s" in tmpl


def test_outtmpl_without_options_is_flat():
    tmpl = build_outtmpl(job(playlist_subfolder=False, number_tracks=False))
    assert tmpl.endswith("%(title)s.%(ext)s")
    assert "playlist_title" not in tmpl


@pytest.mark.parametrize("fmt", ["mp3", "flac"])
def test_audio_formats_extract_audio(fmt):
    pps = build_postprocessors(job(fmt=fmt, audio_quality="320"))
    extract = pps[0]
    assert extract["key"] == "FFmpegExtractAudio"
    assert extract["preferredcodec"] == fmt
    assert extract["preferredquality"] == ("320" if fmt == "mp3" else "0")
    assert build_format_selector(job(fmt=fmt)) == "bestaudio/best"


def test_mp4_selector_respects_max_height_and_merges():
    opts = build_ydl_opts(job(fmt="mp4", video_quality="720"))
    assert "height<=?720" in opts["format"]
    assert opts["merge_output_format"] == "mp4"
    assert not any(p["key"] == "FFmpegExtractAudio" for p in opts["postprocessors"])


def test_optional_postprocessors_can_be_disabled():
    pps = build_postprocessors(job(embed_metadata=False, embed_thumbnail=False))
    keys = {p["key"] for p in pps}
    assert "FFmpegMetadata" not in keys and "EmbedThumbnail" not in keys


def test_archive_and_playlist_items_are_wired():
    opts = build_ydl_opts(job(skip_existing=True, playlist_items=" 1-10 "))
    assert opts["download_archive"].endswith(".downloaded.txt")
    assert opts["playlist_items"] == "1-10"
    assert "download_archive" not in build_ydl_opts(job(skip_existing=False))


def test_ffmpeg_location_only_set_when_found():
    assert build_ydl_opts(job(), ffmpeg_dir="/usr/bin")["ffmpeg_location"] == "/usr/bin"
    assert "ffmpeg_location" not in build_ydl_opts(job(), ffmpeg_dir=None)


def test_settings_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    Settings(output_dir=str(tmp_path), fmt="flac", number_tracks=False).save(str(path))
    loaded = Settings.load(str(path))
    assert loaded.fmt == "flac" and loaded.number_tracks is False
    assert Settings.load(str(tmp_path / "missing.json")).fmt == "mp3"


def test_outtmpl_renders_with_real_yt_dlp():
    """The `&{:02d}` template must number playlist items and vanish otherwise."""
    yt_dlp = pytest.importorskip("yt_dlp")
    tmpl = build_outtmpl(job(output_dir="out"))
    ydl = yt_dlp.YoutubeDL({"outtmpl": tmpl, "windowsfilenames": True, "quiet": True})

    in_playlist = ydl.prepare_filename(
        {"title": "Song", "ext": "mp3", "playlist_index": 3, "playlist_title": "My Mix", "id": "x"}
    )
    assert in_playlist == os.path.join("out", "My Mix", "03 - Song.mp3")

    standalone = ydl.prepare_filename({"title": "Song", "ext": "mp3", "id": "x"})
    assert standalone == os.path.join("out", "Single Videos", "Song.mp3")
