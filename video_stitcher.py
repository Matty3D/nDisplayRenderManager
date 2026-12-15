"""Locate the bundled video tools, inspect MOV inputs and store video options."""

import json
import os
import subprocess
import tkinter as tk
from fractions import Fraction
from pathlib import Path
from tkinter import messagebox, ttk

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def executable_paths():
    """Find the tools next to this module in both a checkout and a packaged app."""
    folder = Path(__file__).resolve().parent / "bin"
    paths = [folder / name for name in ("ffmpeg.exe", "ffprobe.exe")]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(
                f"Missing bundled tool {path.name}. Restore the bin folder or reinstall the app."
            )
    return tuple(map(str, paths))


def probe_clip(ffprobe, path):
    command = [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", path]
    run = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    if run.returncode:
        raise ValueError(f"Cannot read {os.path.basename(path)}: {run.stderr.strip()}")
    info = json.loads(run.stdout)
    videos = [
        s
        for s in info.get("streams", [])
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
    ]
    if not videos:
        raise ValueError(f"No video stream in {os.path.basename(path)}.")
    stream = videos[0]
    if stream.get("codec_name") not in ("prores", "notchlc"):
        raise ValueError(f"{os.path.basename(path)} is not a ProRes or NotchLC video.")
    try:
        # A clip with a variable rate cannot be matched to the other views
        # frame for frame. Keep rates as fractions to avoid rounding drift.
        fps = Fraction(stream.get("avg_frame_rate", "0/1"))
        nominal = Fraction(stream.get("r_frame_rate", "0/1"))
        duration = float(stream.get("duration") or info.get("format", {}).get("duration"))
        width, height = int(stream["width"]), int(stream["height"])
        if fps <= 0 or nominal <= 0 or duration <= 0 or abs(float(fps - nominal)) > 0.001:
            raise ValueError()
    except ValueError, TypeError, KeyError, ZeroDivisionError:
        raise ValueError(
            f"Cannot establish a constant frame rate, duration, and dimensions for {os.path.basename(path)}."
        )
    return {
        "fps": fps,
        "duration": duration,
        "width": width,
        "height": height,
        "codec": stream["codec_name"],
        "frames": int(stream.get("nb_frames") or round(duration * fps)),
        "audio": any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
    }


class VideoTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.keep_alpha = tk.BooleanVar(value=False)
        self.keep_audio = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Add video clips or EXR frames to get started.")

    def settings_file(self):
        return os.path.join(
            os.environ.get("APPDATA") or os.path.expanduser("~"),
            "EXR Stitcher",
            "video-settings.json",
        )

    def load_settings(self):
        try:
            with open(self.settings_file(), encoding="utf-8") as f:
                settings = json.load(f)
            if not isinstance(settings, dict):
                return
            for key, var in [("keep_alpha", self.keep_alpha), ("keep_audio", self.keep_audio)]:
                if isinstance(settings.get(key), bool):
                    var.set(settings[key])
        except OSError, ValueError, TypeError:
            pass

    def save_settings(self):
        try:
            path = self.settings_file()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(
                    {"keep_alpha": self.keep_alpha.get(), "keep_audio": self.keep_audio.get()},
                    f,
                    indent=2,
                )
        except OSError as exc:
            messagebox.showwarning("Could not save video settings", str(exc), parent=self)
