"""Drives Converter.run() against a stubbed yt-dlp to check the event flow."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from ytpl.converter import Converter, Job  # noqa: E402


class FakeYDL:
    """Minimal stand-in that replays two playlist items through the hooks."""

    items = 2

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False, process=False):
        return {"entries": [{"id": f"v{i}"} for i in range(self.items)]}

    def download(self, urls):
        for i in range(self.items):
            name = f"track{i}.mp3"
            for hook in self.opts.get("progress_hooks", []):
                hook({"status": "downloading", "downloaded_bytes": 5, "total_bytes": 10, "filename": name})
                hook({"status": "finished", "filename": name})
            for hook in self.opts.get("postprocessor_hooks", []):
                hook(
                    {
                        "status": "finished",
                        "postprocessor": "MoveFiles",
                        "info_dict": {"title": f"Track {i}", "filepath": name},
                    }
                )


@pytest.fixture
def fake_yt_dlp(monkeypatch):
    module = types.ModuleType("yt_dlp")
    module.YoutubeDL = FakeYDL
    monkeypatch.setitem(sys.modules, "yt_dlp", module)
    return module


def run_job(tmp_path, on_event=None):
    events = []

    def sink(event):
        events.append(event)
        if on_event:
            on_event(conv, event)

    conv = Converter(Job(url="u", output_dir=str(tmp_path), fmt="mp3"), sink)
    result = conv.run()
    return result, events


def test_full_run_reports_progress_and_completion(tmp_path, fake_yt_dlp):
    result, events = run_job(tmp_path)
    kinds = [e["type"] for e in events]
    assert "progress" in kinds and "item_done" in kinds
    assert kinds[-1] == "done"
    assert result == {
        "completed": 2,
        "total": 2,
        "failed": 0,
        "cancelled": False,
        "error": None,
        "output_dir": str(tmp_path),
    }
    assert max(e["percent"] for e in events if e["type"] == "progress") == 100.0


def test_cancel_mid_download_stops_cleanly(tmp_path, fake_yt_dlp):
    def cancel_on_first_progress(conv, event):
        if event["type"] == "progress":
            conv.cancel()

    result, events = run_job(tmp_path, cancel_on_first_progress)
    assert result["cancelled"] is True
    assert result["completed"] < 2
    assert events[-1]["type"] == "done"


def test_output_dir_is_created(tmp_path, fake_yt_dlp):
    target = tmp_path / "nested" / "downloads"
    Converter(Job(url="u", output_dir=str(target), fmt="flac"), lambda e: None).run()
    assert target.is_dir()
