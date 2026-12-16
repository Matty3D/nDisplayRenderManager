"""On-demand thumbnails and a full-resolution panorama for the selected job."""

import io
import subprocess
import threading
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

import video_stitcher as video


def panorama(paths, color_options):
    """Decode the chosen stills or first movie frames in the current stitch order."""
    import Imath
    import numpy as np
    import OpenEXR

    from stitcher import convert_rgb

    tiles = []
    for path in paths:
        if str(path).lower().endswith(".mov"):
            ff = video.executable_paths()[0]
            data = subprocess.check_output(
                [
                    ff,
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-",
                ],
                creationflags=video.CREATE_NO_WINDOW,
                stderr=subprocess.PIPE,
            )
            tile = Image.open(io.BytesIO(data)).convert("RGB")
        else:
            f = OpenEXR.InputFile(str(path))
            try:
                b = f.header()["dataWindow"]
                w = b.max.x - b.min.x + 1
                h = b.max.y - b.min.y + 1
                rgb = np.stack(
                    [
                        np.frombuffer(
                            f.channel(ch, Imath.PixelType(Imath.PixelType.FLOAT)), np.float32
                        ).reshape(h, w)
                        for ch in "RGB"
                    ],
                    axis=-1,
                )
                tile = Image.fromarray(convert_rgb(rgb, color_options))
            finally:
                f.close()
        if tiles and tile.height != tiles[0].height:
            raise ValueError("Different viewport heights")
        tiles.append(tile)
    result = Image.new("RGB", (sum(t.width for t in tiles), tiles[0].height))
    x = 0
    for tile in tiles:
        result.paste(tile, (x, 0))
        x += tile.width
    return result


class Preview:
    def __init__(self, q):
        self.q = q
        self.token = 0
        self.image = None
        self.win = tk.Toplevel(q.app)
        self.win.title("Panorama preview")
        self.win.geometry("1080x530")
        self.label = ttk.Label(self.win, text="")
        self.label.pack(anchor="w", padx=10, pady=6)
        self.canvas = c = tk.Canvas(self.win, bg="#121820", highlightthickness=0)
        c.pack(fill="both", expand=True)
        c.bind("<Configure>", self.fit)
        c.bind("<Double-1>", self.fit)
        c.bind("<MouseWheel>", self.zoom)
        c.bind(
            "<Button-1>",
            lambda e: setattr(self, "anchor", (e.x - self.x, e.y - self.y)) if self.image else None,
        )
        c.bind("<B1-Motion>", self.pan)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.reload()

    def close(self):
        self.token += 1
        self.q.preview = None
        self.win.destroy()

    def reload(self, *args):
        self.token += 1
        token = self.token
        self.label.config(text="Loading preview…")
        self.image = None
        self.canvas.delete("all")
        q = self.q
        a = q.app
        settings = a.color_options()
        try:
            paths = q.preview_paths()
        except ValueError as exc:
            self.label.config(text=str(exc))
            return

        def work():
            try:
                result = panorama(paths, settings)
            except Exception as exc:  # noqa: BLE001 - Return decoder errors to the preview window.
                result = str(exc)
            if token == self.token:
                a.after(0, self.show, token, result)

        threading.Thread(target=work, daemon=True).start()

    def show(self, token, result):
        if token != self.token:
            return
        if isinstance(result, str):
            self.label.config(text=result)
            return
        self.image = result
        self.fit()

    def fit(self, *args):
        if not self.image:
            return
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.scale = min(w / self.image.width, h / self.image.height)
        self.x = (w - self.image.width * self.scale) / 2
        self.y = (h - self.image.height * self.scale) / 2
        self.draw()

    def zoom(self, e):
        if not self.image:
            return
        scale = max(0.005, min(12, self.scale * (1.25 if e.delta > 0 else 0.8)))
        self.x = e.x - (e.x - self.x) * scale / self.scale
        self.y = e.y - (e.y - self.y) * scale / self.scale
        self.scale = scale
        self.draw()

    def pan(self, e):
        if self.image and hasattr(self, "anchor"):
            self.x = e.x - self.anchor[0]
            self.y = e.y - self.anchor[1]
            self.draw()

    def draw(self):
        c = self.canvas
        s = self.scale
        im = self.image
        w, h = c.winfo_width(), c.winfo_height()
        self.x = max(min(0, w - im.width * s), min(self.x, max(0, w - im.width * s)))
        self.y = max(min(0, h - im.height * s), min(self.y, max(0, h - im.height * s)))
        # Render just the visible rectangle at the window size. Scaling the
        # entire panorama first would use excessive memory at high zoom.
        frame = im.transform(
            (w, h),
            Image.Transform.AFFINE,
            (1 / s, 0, -self.x / s, 0, 1 / s, -self.y / s),
            Image.Resampling.BILINEAR,
            fillcolor="#121820",
        )
        self.photo = ImageTk.PhotoImage(frame)
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self.photo)
        self.label.config(
            text=f"{im.width} × {im.height}    {s:.0%}    Scroll to zoom • Drag to pan • Double-click to fit"
            + (" • First frame" if self.q.mode == "ProRes" else "")
        )


class Monitor:
    """Decode just the current selection, with at most one worker per queue."""

    def __init__(self, parent, q):
        self.q = q
        self.canvas = c = tk.Canvas(
            parent, bg="#0d1116", height=110, width=150, highlightthickness=0
        )
        self.tiles = {}
        self.token = 0
        self.loading = False
        self.timer = None
        self.waiting = False
        self.drag = None
        self.note = ""
        self.rects = []
        c.bind("<Configure>", self.draw)
        c.bind("<ButtonPress-1>", self.press)
        c.bind("<B1-Motion>", self.motion)
        c.bind("<ButtonRelease-1>", self.release)
        c.bind("<Double-Button-1>", lambda e: q.open_preview() if self.tiles else None)

    def reset(self):
        # Invalidating the token tells a worker that the selection changed.
        # Its late result must never replace a newer preview.
        self.token += 1
        if self.timer is not None:
            self.canvas.after_cancel(self.timer)
            self.timer = None
        self.waiting = False
        self.tiles = {}
        self.note = ""
        self.drag = None
        self.draw()

    def has_selection(self):
        selected = self.q.tree.selection()
        return (
            self.q.app.auto_preview.get()
            and len(selected) == 1
            and self.q.job_row(selected[0])
            and self.canvas.winfo_ismapped()
        )

    def schedule(self):
        # A short delay lets fast clicks and arrow-key navigation settle.
        # Folder headers and an unselected queue never trigger decoding.
        if self.has_selection():
            self.timer = self.canvas.after(125, self.load_selection)

    def load_selection(self):
        self.timer = None
        if not self.has_selection():
            return
        if self.loading:
            # A previous decode is still finishing. Keep only the newest request.
            self.waiting = True
        else:
            self.load()

    def load(self):
        if self.loading:
            return
        try:
            paths = self.q.preview_paths()
        except ValueError as exc:
            self.note = str(exc)
            self.draw()
            return
        config = self.q.app.color_options()
        self.token += 1
        token = self.token
        self.loading = True
        self.tiles = {}
        self.note = "Loading selected views…"
        self.draw()

        def work():
            tiles = {}
            try:
                for p in paths:
                    if token != self.token:
                        break
                    tile = panorama([p], config)
                    # Keep the true dimensions for the size readout and use
                    # the smaller copy for fast redraws while dragging.
                    original = tile.size
                    tile.thumbnail((1500, 650), Image.Resampling.LANCZOS)
                    tiles[p] = (tile, original)
                note = ""
            except Exception as exc:  # noqa: BLE001 - Clear incomplete tiles if any decoder fails.
                tiles = {}
                note = str(exc)
            try:
                self.q.app.after(0, self.loaded, token, tiles, note)
            except tk.TclError, RuntimeError:
                pass

        threading.Thread(target=work, daemon=True).start()

    def loaded(self, token, tiles, note):
        self.loading = False
        if self.waiting:
            self.waiting = False
            self.load_selection()
            return
        if token == self.token:
            self.tiles = tiles
            self.note = note
        self.draw()

    def draw(self, event=None):
        c = self.canvas
        c.delete("all")
        self.rects = []
        self.photos = []
        w, h = c.winfo_width(), c.winfo_height()
        if w < 5 or h < 5:
            return
        if not self.tiles:
            self.q.dimensions.config(text="")
            for x in range(w // 2 % 32, w, 32):
                c.create_line(x, 0, x, h, fill="#141b23")
            for y in range(h // 2 % 32, h, 32):
                c.create_line(0, y, w, y, fill="#141b23")
            mid = w // 2
            cy = h // 2 - 17
            for i in (-1, 0, 1):
                x = mid + i * 62
                dy = 7 if i else 0
                a = dy if i == -1 else 0
                b = dy if i == 1 else 0
                c.create_polygon(
                    x - 29,
                    cy - 15 - a,
                    x + 29,
                    cy - 15 - b,
                    x + 29,
                    cy + 15 + b,
                    x - 29,
                    cy + 15 + a,
                    fill="#152a32",
                    outline="#42716e" if i else "#52d6b6",
                    width=1,
                )
                c.create_line(
                    x - 26,
                    cy + 7,
                    x - 11,
                    cy - 3,
                    x + 2,
                    cy + 3,
                    x + 13,
                    cy - 7,
                    x + 26,
                    cy + 1,
                    fill="#538e88",
                )
            if not self.q.tree.get_children():
                msg = "Drop files or folders here"
            elif not self.q.app.auto_preview.get():
                msg = "Auto preview is off   •   Use Expand for a single job"
            else:
                msg = "Select a job to preview it"
            msg = self.note or msg
            c.create_text(
                mid,
                cy + 42,
                text=msg,
                fill="#b1c3d4",
                font=("Segoe UI", -13),
                width=w - 24,
                justify="center",
            )
            return
        paths = list(self.tiles)
        total = sum(self.tiles[p][1][0] for p in paths)
        height = max(self.tiles[p][1][1] for p in paths)
        self.q.dimensions.config(
            text=f"{total} × {height}" + ("    Drag views to reorder" if len(paths) > 1 else "")
        )
        scale = min((w - 14 - 4 * len(paths)) / total, (h - 40) / height)
        x = (w - total * scale - 4 * (len(paths) - 1)) / 2
        for i, p in enumerate(paths):
            tile, (tw, th) = self.tiles[p]
            width = max(1, round(tw * scale))
            hh = max(1, round(th * scale))
            image = ImageTk.PhotoImage(tile.resize((width, hh), Image.Resampling.BILINEAR))
            self.photos.append(image)
            c.create_image(x + width / 2, (h - 22) / 2, image=image)
            self.rects.append((x, x + width))
            label = p.stem
            if len(label) > max(6, width // 8):
                label = "…" + label[-max(4, width // 8 - 2) :]
            c.create_text(x + width / 2, h - 15, text=label, fill="#b7c8d9", font=("Segoe UI", -12))
            x += width + 4

    def index(self, x):
        return next((i for i, (left, right) in enumerate(self.rects) if left <= x <= right), None)

    def press(self, e):
        if self.q.busy:
            return
        if not self.tiles:
            if not self.q.tree.get_children():
                self.q.pick()
        else:
            self.drag = self.index(e.x)

    def motion(self, e):
        self.canvas.delete("target")
        dest = self.index(e.x)
        if self.drag is not None and dest is not None:
            x, right = self.rects[dest]
            self.canvas.create_rectangle(
                x,
                3,
                right,
                self.canvas.winfo_height() - 3,
                outline="#5ce0c4",
                width=2,
                tags="target",
            )

    def release(self, e):
        self.canvas.delete("target")
        first, self.drag = self.drag, None
        last = self.index(e.x)
        if first is None or last is None or first == last or self.q.busy:
            return
        paths = list(self.tiles)
        paths.insert(last, paths.pop(first))
        self.q.reorder(paths)
