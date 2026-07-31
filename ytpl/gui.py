"""Tkinter desktop UI for the playlist converter (Windows-first, runs anywhere)."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from .config import Settings
from .converter import AUDIO_BITRATES, FORMATS, VIDEO_HEIGHTS, Converter, Job, find_ffmpeg

POLL_MS = 100


class App(ttk.Frame):
    def __init__(self, master: tk.Tk):
        super().__init__(master, padding=12)
        self.master = master
        self.settings = Settings.load()
        self.events: queue.Queue[dict] = queue.Queue()
        self.converter: Converter | None = None
        self.worker: threading.Thread | None = None

        master.title("YouTube Playlist Converter")
        master.minsize(720, 560)
        self.grid(row=0, column=0, sticky="nsew")
        master.columnconfigure(0, weight=1)
        master.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        self._build_widgets()
        self._sync_quality_widget()
        self.after(POLL_MS, self._drain_events)
        master.protocol("WM_DELETE_WINDOW", self._on_close)

        if find_ffmpeg() is None:
            self._log(
                "ffmpeg was not found on this PC. Downloads will work but "
                "MP3/FLAC/MP4 conversion will not. See README.md for a 2-minute fix."
            )

    # -- layout -----------------------------------------------------------
    def _build_widgets(self) -> None:
        row = 0
        ttk.Label(self, text="Playlist or video URL").grid(row=row, column=0, sticky="w", pady=(0, 4))
        self.url_var = tk.StringVar()
        url_entry = ttk.Entry(self, textvariable=self.url_var)
        url_entry.grid(row=row, column=1, columnspan=2, sticky="ew", pady=(0, 4))
        url_entry.focus_set()

        row += 1
        ttk.Label(self, text="Save to folder").grid(row=row, column=0, sticky="w", pady=4)
        self.dir_var = tk.StringVar(value=self.settings.output_dir)
        ttk.Entry(self, textvariable=self.dir_var).grid(row=row, column=1, sticky="ew", pady=4)
        ttk.Button(self, text="Browse...", command=self._choose_dir).grid(row=row, column=2, sticky="ew", padx=(8, 0))

        row += 1
        fmt_box = ttk.LabelFrame(self, text="Output format", padding=8)
        fmt_box.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(12, 4))
        self.fmt_var = tk.StringVar(value=self.settings.fmt)
        for i, (value, label) in enumerate(
            [("mp3", "MP3 (audio)"), ("flac", "FLAC (lossless audio)"), ("mp4", "MP4 (video)")]
        ):
            ttk.Radiobutton(
                fmt_box, text=label, value=value, variable=self.fmt_var, command=self._sync_quality_widget
            ).grid(row=0, column=i, sticky="w", padx=(0, 16))
        self.quality_label = ttk.Label(fmt_box, text="Bitrate")
        self.quality_label.grid(row=0, column=3, sticky="e", padx=(16, 6))
        self.quality_var = tk.StringVar(value=self.settings.audio_quality)
        self.quality_combo = ttk.Combobox(fmt_box, textvariable=self.quality_var, width=8, state="readonly")
        self.quality_combo.grid(row=0, column=4, sticky="e")
        fmt_box.columnconfigure(3, weight=1)

        row += 1
        opt_box = ttk.LabelFrame(self, text="Options", padding=8)
        opt_box.grid(row=row, column=0, columnspan=3, sticky="ew", pady=4)
        self.subfolder_var = tk.BooleanVar(value=self.settings.playlist_subfolder)
        self.number_var = tk.BooleanVar(value=self.settings.number_tracks)
        self.metadata_var = tk.BooleanVar(value=self.settings.embed_metadata)
        self.thumbnail_var = tk.BooleanVar(value=self.settings.embed_thumbnail)
        self.skip_var = tk.BooleanVar(value=self.settings.skip_existing)
        checks = [
            ("Create a subfolder per playlist", self.subfolder_var),
            ("Number tracks (01 - Title)", self.number_var),
            ("Embed title/artist metadata", self.metadata_var),
            ("Embed thumbnail as cover art", self.thumbnail_var),
            ("Skip items already downloaded", self.skip_var),
        ]
        for i, (label, var) in enumerate(checks):
            ttk.Checkbutton(opt_box, text=label, variable=var).grid(
                row=i // 2, column=i % 2, sticky="w", padx=(0, 24), pady=2
            )
        ttk.Label(opt_box, text="Items (e.g. 1-10, blank = all)").grid(
            row=3, column=0, sticky="w", pady=(6, 0)
        )
        self.items_var = tk.StringVar()
        ttk.Entry(opt_box, textvariable=self.items_var, width=16).grid(
            row=3, column=1, sticky="w", pady=(6, 0)
        )

        row += 1
        btns = ttk.Frame(self)
        btns.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(12, 4))
        self.start_btn = ttk.Button(btns, text="Start download", command=self._start)
        self.start_btn.grid(row=0, column=0, sticky="w")
        self.cancel_btn = ttk.Button(btns, text="Cancel", command=self._cancel, state="disabled")
        self.cancel_btn.grid(row=0, column=1, padx=8)
        ttk.Button(btns, text="Open folder", command=self._open_folder).grid(row=0, column=2)

        row += 1
        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(self, textvariable=self.status_var).grid(row=row, column=0, columnspan=3, sticky="w", pady=(8, 2))

        row += 1
        self.file_progress = ttk.Progressbar(self, maximum=100)
        self.file_progress.grid(row=row, column=0, columnspan=3, sticky="ew", pady=2)

        row += 1
        self.total_progress = ttk.Progressbar(self, maximum=100)
        self.total_progress.grid(row=row, column=0, columnspan=3, sticky="ew", pady=2)

        row += 1
        log_frame = ttk.Frame(self)
        log_frame.grid(row=row, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
        self.rowconfigure(row, weight=1)
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=12, wrap="word", state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scroll.set)

    # -- helpers ----------------------------------------------------------
    def _sync_quality_widget(self) -> None:
        if self.fmt_var.get() == "mp4":
            self.quality_label.configure(text="Max height")
            self.quality_combo.configure(values=VIDEO_HEIGHTS, state="readonly")
            self.quality_var.set(self.settings.video_quality)
        elif self.fmt_var.get() == "flac":
            self.quality_label.configure(text="Lossless")
            self.quality_combo.configure(values=["lossless"], state="disabled")
            self.quality_var.set("lossless")
        else:
            self.quality_label.configure(text="Bitrate (kbps)")
            self.quality_combo.configure(values=AUDIO_BITRATES, state="readonly")
            self.quality_var.set(self.settings.audio_quality)

    def _choose_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.dir_var.get() or os.path.expanduser("~"))
        if chosen:
            self.dir_var.set(chosen)

    def _open_folder(self) -> None:
        path = self.dir_var.get()
        if not path:
            return
        os.makedirs(path, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            webbrowser.open(f"file://{path}")

    def _log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message.rstrip() + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _current_settings(self) -> Settings:
        fmt = self.fmt_var.get()
        return Settings(
            output_dir=self.dir_var.get().strip(),
            fmt=fmt,
            audio_quality=self.quality_var.get() if fmt == "mp3" else self.settings.audio_quality,
            video_quality=self.quality_var.get() if fmt == "mp4" else self.settings.video_quality,
            playlist_subfolder=self.subfolder_var.get(),
            number_tracks=self.number_var.get(),
            embed_metadata=self.metadata_var.get(),
            embed_thumbnail=self.thumbnail_var.get(),
            skip_existing=self.skip_var.get(),
        )

    # -- run control ------------------------------------------------------
    def _start(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("No URL", "Paste a YouTube playlist or video URL first.")
            return
        settings = self._current_settings()
        if not settings.output_dir:
            messagebox.showwarning("No folder", "Choose a folder to save the files in.")
            return
        try:
            os.makedirs(settings.output_dir, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Bad folder", f"Cannot use that folder:\n{exc}")
            return
        self.settings = settings
        settings.save()

        job = Job(
            url=url,
            output_dir=settings.output_dir,
            fmt=settings.fmt,
            audio_quality=settings.audio_quality,
            video_quality=settings.video_quality,
            playlist_subfolder=settings.playlist_subfolder,
            number_tracks=settings.number_tracks,
            embed_metadata=settings.embed_metadata,
            embed_thumbnail=settings.embed_thumbnail,
            skip_existing=settings.skip_existing,
            playlist_items=self.items_var.get(),
        )
        self.converter = Converter(job, self.events.put)
        self.worker = threading.Thread(target=self._run_worker, daemon=True)
        self.start_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.file_progress["value"] = 0
        self.total_progress["value"] = 0
        self._log(f"Starting: {url}")
        self.worker.start()

    def _run_worker(self) -> None:
        assert self.converter is not None
        try:
            self.converter.run()
        except Exception as exc:  # noqa: BLE001 - reported in the UI
            self.events.put({"type": "done", "error": str(exc), "completed": 0, "total": 0, "cancelled": False})

    def _cancel(self) -> None:
        if self.converter:
            self.converter.cancel()
            self.status_var.set("Cancelling after the current file...")
            self.cancel_btn.configure(state="disabled")

    # -- event pump -------------------------------------------------------
    def _drain_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                self._handle_event(event)
        except queue.Empty:
            pass
        self.after(POLL_MS, self._drain_events)

    def _handle_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "log":
            self._log(event.get("message", ""))
        elif kind == "status":
            self.status_var.set(event.get("message", ""))
        elif kind == "progress":
            self.file_progress["value"] = event.get("percent", 0)
            name = event.get("filename") or ""
            speed = event.get("speed")
            suffix = f" - {speed / 1_000_000:.1f} MB/s" if speed else ""
            if name:
                self.status_var.set(f"{name}{suffix}")
        elif kind == "item_done":
            completed = event.get("completed", 0)
            total = event.get("total") or 0
            self.total_progress["value"] = (completed / total * 100) if total else 0
            self._log(f"Saved [{completed}/{total or '?'}]: {event.get('title', '')}")
        elif kind == "done":
            self._on_done(event)

    def _on_done(self, event: dict) -> None:
        self.start_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.file_progress["value"] = 0
        if event.get("cancelled"):
            self.status_var.set(f"Cancelled. {event.get('completed', 0)} file(s) saved.")
        elif event.get("error"):
            self.status_var.set("Finished with errors - see the log below.")
            self._log(f"ERROR: {event['error']}")
        else:
            total = event.get("total") or event.get("completed", 0)
            self.total_progress["value"] = 100
            self.status_var.set(
                f"Done. {event.get('completed', 0)} of {total or '?'} item(s) saved to {event.get('output_dir', '')}"
            )
        self.converter = None

    def _on_close(self) -> None:
        if self.converter and not self.converter.cancelled:
            if not messagebox.askokcancel("Quit", "A download is running. Stop it and quit?"):
                return
            self.converter.cancel()
        self._current_settings().save()
        self.master.destroy()


def main() -> int:
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.2)
    except tk.TclError:
        pass
    App(root)
    root.mainloop()
    return 0
