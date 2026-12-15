"""Folder watching, review PDFs and progress controls shared by the queues."""

import os
import threading
import time
from pathlib import Path
from tkinter import filedialog, messagebox

from planning import MOV, VIEWS, Options, describe, read_folder
from review import review


def scan(root, mode, exclude, count, previous, now, warnings=None):
    """Wait for a complete set to stop changing before a watch job starts."""
    opts = Options(
        mode=mode, source=MOV if mode == "ProRes" else VIEWS, exclude=exclude, expected=count
    )
    state = {}
    ready = []
    waiting = 0
    for base, _, _ in os.walk(root):
        # Use the same naming rules as a manual import. Media is decoded later
        # by the render worker, once all the files have finished arriving.
        for key, paths in read_folder(Path(base), opts).items():
            _, error = describe(key, paths, opts)
            if error:
                waiting += 1
                if warnings is not None and not warnings:
                    warnings.append(f"{paths[0].name} — {error}")
                continue
            entries = []
            for path in paths:
                info = path.stat()
                entries.append((path, info.st_size, info.st_mtime_ns))
            signature = tuple(entries)
            if not all(size for _, size, _ in signature):
                continue
            # A change in size or write time starts a new 30-second wait.
            # None marks a set that has already been handed to the queue.
            start = previous.get(signature, now)
            state[signature] = start
            if start is None:
                continue
            if now - start >= 30:
                ready.append((signature, paths))
            else:
                waiting += 1
    return state, ready, waiting


class Tools:
    def pdf(self):
        folder = filedialog.askdirectory(
            title="Choose a folder of merged images and optional top views"
        )
        if not folder:
            return
        folder = Path(folder)
        path = any(folder.glob("HighresScreenshot00000.*")) and messagebox.askyesno(
            "Path overview",
            "Use screenshot 00000 as the opening Path page? Remaining screenshots pair in numeric order.",
        )
        output = filedialog.asksaveasfilename(
            initialdir=str(folder),
            initialfile=(
                folder.parent.name if folder.name.lower() in ("jpg", "jpeg", "png") else folder.name
            )
            + " renders.pdf",
            defaultextension=".pdf",
            filetypes=[("PDF", "*.pdf")],
        )
        if not output:
            return
        if Path(output).suffix.lower() != ".pdf":
            return messagebox.showerror("Review PDF", "Choose a .pdf filename.")
        self.owner.status.set("Creating review PDF…")

        def work():
            try:
                n = review(folder, Path(output), path)
                self.app.after(0, messagebox.showinfo, "Review PDF", f"Saved {n} pages\n{output}")
            except Exception as e:  # noqa: BLE001 - Show PDF and image library errors in Tk.
                self.app.after(0, messagebox.showerror, "Review PDF", str(e))
            finally:
                self.app.after(0, self.owner.status.set, "PDF task finished")

        threading.Thread(target=work).start()

    def toggle(self):
        if self.watch:
            self.watch = None
            self.watchbtn.config(text="Watch folder…")
            self.watchlabel.config(text="")
            self.update_fields()
            return
        if self.busy:
            return
        if not self.count():
            return messagebox.showinfo("Watch folder", "Choose an exact VP count first.")
        folder = filedialog.askdirectory(
            title="Watch this folder and all subfolders for complete VP sets"
        )
        if not folder:
            return
        self.watch = (folder, self.count(), object())
        self.state = {}
        self.update_fields()
        self.watchbtn.config(text="Stop watching")
        self.watchlabel.config(text=f"{self.count()} VPs • " + Path(folder).name[:18])
        self.poll(self.watch)

    def poll(self, watch):
        if self.watch != watch:
            return
        if self.busy or self.other_busy():
            return self.app.after(5000, self.poll, watch)
        exclude = self.app.batch_exclude.get()
        warnings = []

        def work():
            try:
                result = scan(
                    watch[0], self.mode, exclude, watch[1], self.state, time.monotonic(), warnings
                )
            except (OSError, ValueError, RuntimeError) as exc:
                result = str(exc)
            self.app.after(0, self.scanned, watch, result, warnings)

        threading.Thread(target=work, daemon=True).start()

    def scanned(self, watch, result, warnings):
        if self.watch != watch:
            return
        self.app.after(5000, self.poll, watch)
        if self.busy:
            return
        if isinstance(result, str):
            self.owner.status.set(result)
            return
        self.state, ready, waiting = result
        self.watchlabel.config(
            text=f"{watch[1]} VPs • {waiting} waiting • " + Path(watch[0]).name[:15]
        )
        if warnings:
            self.owner.status.set("Watch warning — " + warnings[0])
        elif self.owner.status.get().startswith("Watch warning"):
            self.owner.status.set("Watching for new files.")
        if ready:
            if self.other_busy():
                return
            if self.launch(watch_items=[paths for _, paths in ready]):
                for sig, _ in ready:
                    self.state[sig] = None

    def progress(self, value):
        self.bar.config(value=value * 100)
        elapsed = time.monotonic() - self.started
        eta = elapsed * (1 - value) / value if value else 0
        self.timing.config(
            text=f"{value:.0%} complete    "
            + (
                f"Estimated remaining {int(eta) // 60}m {int(eta) % 60}s"
                if value
                else "Estimating…"
            )
        )
