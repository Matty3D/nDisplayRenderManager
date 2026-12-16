"""Queue controls, snapshot persistence and background render coordination."""

import json
import os
import threading
import time
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, ttk

from grouping import GroupEditing
from manager_tools import Tools
from media import CODECS, NOTCH, PROFILES, RATES
from planning import (
    CLIP,
    DEFAULT_NAME,
    FRAMES,
    MOV,
    VIDEO_INPUTS,
    VIEWPORT_COUNTS,
    VIEWS,
    Options,
    apply_orders,
    describe,
    destination,
    group_inputs,
    manual,
    order_key,
    output_extensions,
    plan,
    read_folder,
)
from runner import Control, Halt, process, retry_map
from studio import layout
from viewports import viewport


class Queue(GroupEditing, Tools):
    """Keep one tab's inputs and settings separate from jobs already running."""

    def __init__(self, panel, owner, mode):
        self.owner, self.mode = owner, mode
        self.app = panel.winfo_toplevel()
        self.groups = {}
        self.folders = []
        self.orders = {}
        self.banks = {}
        self.busy = False
        self.indexing = False
        self.incoming = []
        self.revision = 0
        self.preview = self.watch = None
        self.control = Control()
        self.messages = []
        self.failures = {}
        self.counts = Counter()
        self.restoring = True
        self.active = MOV if mode == "ProRes" else VIEWS
        self.source = tk.StringVar(value=self.active)
        self.expected = tk.StringVar(value="Auto")
        self.first = tk.StringVar()
        self.last = tk.StringVar()
        self.directory = tk.StringVar()
        self.template = tk.StringVar(value=DEFAULT_NAME)
        self.location = tk.StringVar(value="Source folder")
        self.overwrite = tk.BooleanVar(value=False)
        self.codec = tk.StringVar(value="ProRes")
        self.profile = tk.StringVar(value="422 HQ")
        self.fps = tk.StringVar(value="24")
        self.settings = {
            "expected": self.expected,
            "first": self.first,
            "last": self.last,
            "directory": self.directory,
            "template": self.template,
            "location": self.location,
            "codec": self.codec,
            "profile": self.profile,
            "fps": self.fps,
        }
        layout(self, panel)
        self.expected.trace_add(
            "write", lambda *_: self.refresh() if not self.restoring and not self.busy else None
        )
        self.codec.trace_add("write", lambda *_: self.update_fields())
        self.profile.trace_add("write", lambda *_: self.update_fields())
        self.update_fields()
        self.buttons()

    @property
    def ext(self):
        return ".mov" if self.active in (MOV, CLIP) else ".exr"

    def count(self):
        return 0 if self.expected.get() == "Auto" else int(self.expected.get())

    def options(self, validate=True):
        a = self.app

        def bound(var):
            text = var.get().strip()
            if not validate or not text:
                return None
            if not text.isdecimal():
                raise ValueError("Frame limits must be nonnegative integers.")
            return int(text)

        first, last = bound(self.first), bound(self.last)
        if first is not None and last is not None and first > last:
            raise ValueError("The first frame must not exceed the last.")
        directory = self.directory.get().strip() if self.location.get() == "Custom folder" else ""
        if (
            validate
            and self.location.get() == "Custom folder"
            and not Path(directory).is_absolute()
        ):
            raise ValueError("Select an absolute output folder.")
        if validate and not self.template.get().strip():
            raise ValueError("Enter a filename template.")
        alpha = not a.remove_alpha.get() if self.mode == "EXR" else a.video.keep_alpha.get()
        return Options(
            mode=self.mode,
            source=self.active,
            fmt=a.export_format.get(),
            expected=self.count(),
            exclude=a.batch_exclude.get(),
            directory=directory,
            template=self.template.get(),
            first=first,
            last=last,
            overwrite=self.overwrite.get(),
            color=a.color_options(),
            codec=self.codec.get(),
            profile=self.profile.get(),
            fps=self.fps.get(),
            alpha=alpha,
            audio=a.video.keep_audio.get(),
            orders=dict(self.orders),
            claimed={p for key, paths in self.groups.items() if manual(key) for p in paths},
        )

    def update_fields(self):
        video = self.mode == "ProRes"
        mov = self.active in (MOV, CLIP)
        self.join_btn.config(state="normal" if self.can_join() else "disabled")
        self.expected_menu.config(
            state="disabled" if self.active in (CLIP, FRAMES) or self.watch else "readonly"
        )
        self.range_hint.config(
            text=(
                "MOV frames start at 0. Leave blank for the full clip."
                if mov
                else "Inclusive file numbers. Leave blank for all frames."
            )
        )
        if not video:
            return
        notch = self.codec.get() == NOTCH
        self.profile_menu.config(state="disabled" if notch else "readonly")
        self.rate_menu.config(state="disabled" if mov else "readonly")
        self.audio_check.config(state="normal" if mov else "disabled")
        if mov:
            self.colors.pack_forget()
        elif not self.colors.winfo_manager():
            self.colors.pack(fill="x", before=self.next_section)
        self.watchbtn.config(state="normal" if self.active == MOV else "disabled")
        hint = (
            "NotchLC uses the bundled CPU encoder. Test playback on your target server."
            if notch
            else "Select 4444 or 4444 XQ for alpha."
        )
        self.codec_hint.config(text=hint)

    def switch_source(self, event=None):
        if self.busy or self.watch or self.incoming:
            self.source.set(self.active)
            self.owner.status.set("Stop the current run or folder watch before switching inputs.")
            return
        # Keep a separate input list, frame range and viewport order for each video source.
        # Changing sources should never enable overwriting in the new queue.
        self.banks[self.active] = self.snapshot()
        self.active = self.source.get()
        self.overwrite.set(False)
        self.load_snapshot(self.banks.get(self.active, {}))
        self.messages = []
        self.storage.config(text="")
        self.update_fields()
        self.buttons()
        self.refresh()

    def snapshot(self):
        return {
            "files": [
                str(p) for key, files in self.groups.items() if not manual(key) for p in files
            ],
            "manual": [
                {
                    "position": i,
                    "folder": str(key[0]),
                    "name": key[1],
                    "frame": key[2],
                    "scheme": key[3],
                    "paths": list(map(str, files)),
                }
                for i, (key, files) in enumerate(self.groups.items())
                if manual(key)
            ],
            "folders": list(map(str, self.folders)),
            "orders": dict(self.orders),
            "failed": [[list(k), sorted(v)] for k, v in self.failures.items()],
            "first": self.first.get(),
            "last": self.last.get(),
            "expected": self.expected.get(),
        }

    def load_snapshot(self, data):
        self.restoring = True
        self.undo_groups = self.reveal_key = None
        self.groups = {}
        self.folders = [Path(p) for p in data.get("folders", [])]
        self.orders = data.get("orders", {})
        self.failures = {tuple(k): set(v) for k, v in data.get("failed", [])}
        group_inputs(self.groups, [Path(p) for p in data.get("files", [])], self.active)
        if self.active in (VIEWS, MOV) and data.get("manual"):
            # Preserve manual order directly. Parsing these filenames again would
            # recreate the incorrect groups the user just fixed.
            rows = list(self.groups.items())
            for group in data["manual"]:
                key = (Path(group["folder"]), group["name"], group["frame"], group["scheme"])
                paths = list(dict.fromkeys(map(Path, group["paths"])))
                if manual(key) and paths:
                    rows.insert(group["position"], (key, paths))
            self.groups = dict(rows)
        apply_orders(self.groups, self.orders)
        self.first.set(data.get("first", ""))
        self.last.set(data.get("last", ""))
        expected = data.get("expected")
        self.expected.set(expected if expected in VIEWPORT_COUNTS else "Auto")
        self.restoring = False

    def session_file(self):
        return Path(self.app.settings_path()).parent / (self.mode.lower() + "-queue.json")

    def persist(self):
        if self.restoring:
            return
        self.banks[self.active] = self.snapshot()
        data = {
            "active": self.active,
            "queues": self.banks,
            "notify": self.app.notify.get(),
            "options": {k: v.get() for k, v in self.settings.items()},
        }
        # Save paths and choices only. Renaming a complete file keeps the previous
        # queue readable if the app is interrupted while it is writing.
        target = self.session_file()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix(".tmp")
            temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            temp.replace(target)
        except OSError as exc:
            self.owner.status.set("Could not save queue — " + str(exc))

    def restore(self):
        try:
            if self.session_file().is_file():
                data = json.loads(self.session_file().read_text(encoding="utf-8"))
                self.banks = data.get("queues", {})
                if self.mode == "ProRes" and data.get("active") in VIDEO_INPUTS:
                    self.active = data["active"]
                self.source.set(self.active)
                for key, value in data.get("options", {}).items():
                    if key in self.settings:
                        self.settings[key].set(value)
                if self.profile.get() not in PROFILES:
                    self.profile.set("422 HQ")
                if self.codec.get() not in CODECS:
                    self.codec.set("ProRes")
                if self.fps.get() not in RATES:
                    self.fps.set("24")
                self.app.notify.set(data.get("notify", True))
                self.load_snapshot(self.banks.get(self.active, {}))
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
            self.owner.status.set("Could not restore queue — " + str(exc))
        self.restoring = False
        self.update_fields()
        self.buttons()
        self.refresh(save=False)

    def add(self, paths, target=""):
        if self.busy or not paths:
            return
        if self.incoming:
            self.incoming.extend(paths)
            return
        inputs, folders = [], []
        ext = self.ext

        def identify():
            for raw in paths:
                p = Path(raw).resolve()
                if p.is_dir():
                    folders.append(p)
                elif p.is_file() and p.suffix.lower() == ext:
                    inputs.append(p)

        def added():
            queued = self.incoming[len(paths) :]
            self.incoming = []
            if target and inputs and not folders:
                self.join_into(target, inputs)
                if queued:
                    self.add(queued)
                return
            self.undo_groups = None
            self.folders = list(dict.fromkeys(self.folders + folders))
            group_inputs(self.groups, inputs, self.active)
            apply_orders(self.groups, self.orders)
            if queued:
                self.add(queued)
            else:
                self.refresh(ignored=len(paths) - len(inputs) - len(folders))

        # Looking up thousands of paths on a shared drive can block Tk.
        # Larger drops run in a worker. Later drops wait in self.incoming.
        if len(paths) > 100:
            self.revision += 1
            self.incoming = list(paths)
            self.background(identify, added)
        else:
            identify()
            added()

    def background(self, fn, done):
        """Keep filesystem work off Tk and discard results superseded by a new queue."""
        self.indexing = True
        self.owner.status.set("Reading filenames…")
        revision = self.revision
        errors = []

        def worker():
            try:
                fn()
            except (OSError, ValueError, RuntimeError) as exc:
                errors.append(str(exc))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        def poll():
            if self.revision != revision:
                return
            if thread.is_alive():
                self.app.after(30, poll)
                return
            self.indexing = False
            if errors:
                self.incoming = []
                self.owner.status.set(errors[0])
            else:
                done()

        self.app.after(15, poll)

    def refresh(self, save=True, ignored=0):
        if self.busy or self.incoming:
            return
        self.cancel_drag()
        reveal, self.reveal_key = self.reveal_key, None
        self.revision += 1
        revision = self.revision
        self.indexing = False
        t = self.tree
        t.delete(*t.get_children())
        self.rows = {}
        o = self.options(False)
        warnings = []
        self.changed()
        if save:
            self.persist()

        def insert(parent, item, key, paths, loose):
            name, error = describe(key, paths, o)
            if not key and len(paths) > 1:
                name = "Unmatched files"
            if key and key[2] is not None:
                name += "  •  " + key[2]
            if error:
                warnings.append(error)
            self.rows[item] = (key, paths)
            t.insert(
                parent,
                "end",
                item,
                text=name,
                values=(
                    ("Manual  •  " if manual(key) else "")
                    + (error or f"{len(paths)} inputs    {key[0] if key else paths[0].parent}"),
                ),
                tags=("warning",) if error else ("manual",) if manual(key) else (),
                open=loose and (len(self.groups) <= 5 or (reveal is not None and key == reveal)),
            )
            if loose:
                self.insert_files(item, paths)
            elif self.active in (MOV, VIEWS):
                t.insert(item, "end", "pending-" + item)
            if reveal is not None and key == reveal:
                t.selection_set(item)
                t.focus(item)
                t.see(item)
                t.focus_set()

        loose = list(self.groups.items())
        folders = self.folders[:]
        scanned = []

        def scan():
            for p in folders:
                if self.revision != revision:
                    return
                try:
                    scanned.append((p, read_folder(p, o)))
                except OSError:
                    scanned.append((p, None))

        def rows():
            for i, (key, paths) in enumerate(loose):
                insert("", f"g{i}", key, paths, True)
                yield
            for i, (p, groups) in enumerate(scanned):
                item = f"d{i}"
                t.insert("", "end", item, text=p.name, values=(str(p.parent),))
                if groups is None:
                    t.set(item, "source", "Folder unavailable")
                    warnings.append("Folder unavailable — " + str(p))
                    continue
                if not groups and any(path.parent == p for path in o.claimed):
                    t.set(item, "source", "Inputs moved to manual jobs")
                    continue
                t.set(item, "source", f"{len(groups)} sets    {p.parent}")
                for j, (key, paths) in enumerate(groups.items()):
                    insert(item, f"s{i}_{j}", key, paths, False)
                    yield

        pending = rows()

        def populate():
            if self.revision != revision:
                return
            until = time.monotonic() + 0.015
            for _ in pending:
                if time.monotonic() > until:
                    self.indexing = True
                    self.total.config(text=f"{len(self.rows)} sets…")
                    self.app.after(5, populate)
                    return
            self.indexing = False
            self.join_btn.config(state="normal" if self.can_join() else "disabled")
            self.monitor.draw()
            self.total.config(text=f"{len(self.rows)} sets")
            status = f"{len(self.groups)} loose sets • {len(self.folders)} folders"
            if warnings:
                status += " • Warning — " + warnings[0]
            elif not self.rows:
                status = f"Add {self.ext} files or folders to start."
            else:
                status += "    •    Ready for preflight"
            if ignored:
                status += f" • Ignored {ignored} incompatible items."
            if reveal and reveal in self.groups:
                name, error = describe(reveal, self.groups[reveal], o)
                status = f"Joined {len(self.groups[reveal])} files in {name}  •  " + (
                    error or "Drag to reorder. Ctrl+Z undoes this join."
                )
            self.owner.status.set(status)

        if folders:
            self.background(scan, populate)
        else:
            populate()

    def selected(self):
        selection = self.tree.selection()
        item = (
            selection[0] if len(selection) == 1 else self.tree.focus() or next(iter(self.rows), "")
        )
        if item.startswith("d"):
            item = next(iter(self.tree.get_children(item)), "")
        if item.startswith("f"):
            item = self.tree.parent(item)
        if item not in self.rows:
            raise ValueError("Select a set in the queue.")
        return self.rows[item]

    def preview_paths(self):
        key, paths = self.selected()
        # Seeing a partial set helps the operator find its missing views.
        # Unmatched names share a holding row, which can contain many unrelated
        # files. Only decode an individual child from that row.
        if not key and len(paths) > 1:
            selected = self.tree.selection()
            if len(selected) == 1 and selected[0].startswith("f"):
                return self.paths_for(selected[0])
            raise ValueError("Expand Unmatched files and select one file to preview it.")
        return list(paths)

    def changed(self, *args):
        if self.restoring:
            return
        self.monitor.reset()
        if self.preview:
            self.preview.close()
        if self.app.auto_preview.get():
            self.monitor.schedule()

    def preview_toggled(self):
        # Both checkboxes share a preference. Cancel work on the hidden tab too.
        for queue in (self.app.queue, self.app.video.queue):
            queue.monitor.reset()
        if self.app.auto_preview.get():
            self.monitor.schedule()

    def open_preview(self):
        from preview import Preview

        if self.preview:
            self.preview.win.lift()
        else:
            self.preview = Preview(self)

    def reorder(self, paths):
        if self.busy:
            return
        key, old = self.selected()
        if not key or len(paths) < 2 or set(paths) != set(old):
            return
        # Store viewport IDs instead of paths so every frame in the shot follows
        # the same order, including files discovered on a later folder refresh.
        if manual(key):
            old[:] = paths
        else:
            self.orders[order_key(key)] = [viewport(p).order_id for p in paths]
            apply_orders(self.groups, self.orders)
        for item, (k, files) in self.rows.items():
            if k and (k == key if manual(key) else order_key(k) == order_key(key)):
                apply_orders({k: files}, self.orders)
                for child, p in zip(self.tree.get_children(item), files):
                    if child.startswith("f"):
                        self.tree.item(child, text=p.name, values=(str(p.parent),))
        if self.monitor.tiles:
            self.monitor.tiles = {p: self.monitor.tiles[p] for p in paths}
            self.monitor.draw()
        elif self.monitor.loading:
            # A decode that started before a drag has the old tile order.
            self.monitor.reset()
            self.monitor.schedule()
        if self.preview:
            self.preview.reload()
        self.owner.status.set(
            "Updated the manual stitch order."
            if manual(key)
            else "Updated the viewport order across this shot."
        )
        self.persist()

    def pick(self):
        if not self.busy:
            self.add(filedialog.askopenfilenames(filetypes=[(self.active, "*" + self.ext)]))

    def folder(self):
        if self.busy:
            return
        p = filedialog.askdirectory()
        if p:
            self.add([p])

    def subfolders(self):
        if self.busy or self.incoming:
            return
        p = filedialog.askdirectory(title="Find folders with " + self.ext + " files")
        if p:
            found = []
            ext = self.ext

            def scan():
                found.extend(
                    base
                    for base, _, files in os.walk(p)
                    if any(f.lower().endswith(ext) for f in files)
                )

            self.revision += 1
            self.background(
                scan,
                lambda: self.add(found) if found else self.owner.status.set("No matching folders."),
            )

    def paste(self):
        try:
            self.add(
                [x.strip().strip('"') for x in self.tree.clipboard_get().splitlines() if x.strip()]
            )
        except tk.TclError:
            pass

    def remove(self):
        if self.busy:
            return
        self.undo_groups = None
        ids = self.tree.selection()
        for i, (key, files) in enumerate(list(self.groups.items())):
            files[:] = [p for j, p in enumerate(files) if f"fg{i}_{j}" not in ids]
            if not files or f"g{i}" in ids:
                del self.groups[key]
        self.folders = [p for i, p in enumerate(self.folders) if f"d{i}" not in ids]
        self.refresh()

    def clear(self):
        if self.busy:
            return
        self.undo_groups = None
        self.incoming = []
        self.groups.clear()
        self.folders.clear()
        self.orders.clear()
        self.failures = {}
        self.buttons()
        self.refresh()

    def move(self, n):
        if self.busy:
            return
        item = self.tree.focus()
        if not item or item[0] not in "gdf":
            return
        if item.startswith("f"):
            key, files = self.selected()
            i = self.tree.index(item)
            if key and 0 <= i + n < len(files):
                paths = files[:]
                paths[i], paths[i + n] = paths[i + n], paths[i]
                self.reorder(paths)
            return
        i = int(item[1:])
        seq = list(self.groups) if item[0] == "g" else self.folders
        if 0 <= i + n < len(seq):
            seq[i], seq[i + n] = seq[i + n], seq[i]
            if item[0] == "g":
                self.groups = {k: self.groups[k] for k in seq}
            self.refresh()
            new = item[0] + str(i + n)
            self.tree.focus(new)
            self.tree.selection_set(new)

    def results(self):
        from studio import TEXT, WELL

        win = tk.Toplevel(self.app)
        win.title("Render report")
        win.geometry("940x540")
        box = tk.Text(
            win,
            wrap="word",
            bg=WELL,
            fg=TEXT,
            font=("Consolas", -14),
            borderwidth=0,
            padx=18,
            pady=17,
        )
        scroll = ttk.Scrollbar(win, command=box.yview)
        scroll.pack(side="right", fill="y")
        box.configure(yscrollcommand=scroll.set)
        box.pack(fill="both", expand=True)
        for tag, color in [
            ("Failed", "#ff9589"),
            ("Warning", "#f2c27b"),
            ("Storage", "#87c8ff"),
            ("Saved", "#5ce0c4"),
        ]:
            box.tag_configure(tag, foreground=color)
        for message in self.messages:
            box.insert("end", message + "\n\n", message.split()[0])
        if not self.messages:
            box.insert("end", "Run preflight to check this queue.")
        box.configure(state="disabled")

    def buttons(self):
        self.join_btn.config(state="normal" if self.can_join() else "disabled")
        for btn in (self.go, self.check):
            btn.config(state="disabled" if self.busy else "normal")
        for btn in (self.pause_btn, self.stop_btn):
            btn.config(state="normal" if self.busy else "disabled")
        self.retry_btn.config(state="normal" if not self.busy and self.failures else "disabled")
        self.pause_btn.config(
            text="Resume" if self.busy and not self.control.ready.is_set() else "Pause"
        )

    def pause(self):
        if not self.busy:
            return
        if self.control.ready.is_set():
            self.control.ready.clear()
            self.owner.status.set("Pausing at the next file or frame boundary…")
        else:
            self.control.ready.set()
            self.owner.status.set("Processing resumed")
        self.buttons()

    def cancel(self):
        if self.busy:
            self.control.stop.set()
            self.control.ready.set()
            self.owner.status.set("Stopping after the current file or frame…")

    def other_busy(self):
        return (self.app.video.queue if self.mode == "EXR" else self.app.queue).busy

    def preflight(self):
        return self.launch(deep=True)

    def run(self):
        return self.launch()

    def retry(self):
        return self.launch(retry=self.failures)

    def launch(self, deep=False, retry=None, watch_items=None):
        if self.busy:
            return False
        if self.indexing:
            self.owner.status.set("Reading filenames. Run the queue when indexing finishes.")
            return False
        if self.other_busy():
            self.owner.status.set("The other processing tab is running.")
            return False
        try:
            # Read Tk variables on the UI thread. The worker uses this snapshot
            # even if an operator changes a setting during a long render.
            opts = self.options()
            groups = {k: list(paths) for k, paths in self.groups.items()}
            folders = self.folders[:]
            if watch_items is not None:
                groups = {}
                folders = []
                opts.watch = True
                opts.overwrite = False
                opts.expected = self.watch[1]
                for paths in watch_items:
                    group_inputs(groups, paths, self.active)
                apply_orders(groups, opts.orders)
            if not groups and not folders:
                raise ValueError("Add files or folders first.")
            overrides = {}
            if self.location.get() == "Ask for loose files" and not (deep or opts.watch):
                ext = output_extensions(self.mode, opts.fmt)[0]
                for job in plan(groups, [], opts):
                    if job.error or (retry is not None and job.identity not in retry):
                        continue
                    initial = destination(job, opts, ext)
                    path = filedialog.asksaveasfilename(
                        initialdir=str(initial.parent),
                        initialfile=initial.name,
                        defaultextension=ext,
                    )
                    if not path:
                        return False
                    if Path(path).suffix.lower() != ext:
                        raise ValueError("Choose a " + ext + " file.")
                    overrides[job.identity] = Path(path)
        except (OSError, ValueError) as exc:
            self.owner.status.set(str(exc))
            return False
        self.persist()
        self.control = Control()
        self.busy = True
        self.messages = []
        self.counts = Counter()
        self.buttons()
        self.started = time.monotonic()
        self.owner.status.set("Reading inputs and checking media…")
        self.storage.config(text="")
        self.progress(0)
        a = self.app

        def work():
            last = 0

            def progress(value):
                nonlocal last
                # Limit progress messages so fast frames cannot flood the UI queue.
                if time.monotonic() - last > 0.08:
                    a.after(0, self.progress, value)
                    last = time.monotonic()

            def report(state, text):
                a.after(0, self.report, state, text)

            failures = None
            try:
                items = plan(groups, folders, opts)
                failures = process(
                    items, opts, self.control, report, progress, deep, retry, overrides
                )
            except Halt:
                pass
            except Exception as exc:  # noqa: BLE001 - Report worker errors on the UI thread.
                report("Failed", str(exc))
            finally:
                a.after(0, self.finish, deep, failures, opts.watch)

        threading.Thread(target=work, daemon=True).start()
        return True

    def report(self, state, msg):
        self.messages.append(state + "  " + msg)
        self.counts[state] += 1
        if state == "Storage":
            self.storage.config(text=msg)
        if state == "Running":
            self.owner.status.set("Rendering   " + Path(msg).name)

    def finish(self, deep, failures, watch):
        self.busy = False
        if failures is not None and not deep and not watch:
            self.failures = retry_map(failures)
            self.persist()
        self.buttons()
        keys = (
            ("Ready", "Warning", "Skipped", "Failed")
            if deep
            else ("Saved", "Warning", "Skipped", "Failed")
        )
        summary = "Stopped" if self.control.stop.is_set() else "Preflight" if deep else "Complete"
        summary += "    " + "     ".join(f"{s} {self.counts[s]}" for s in keys)
        self.owner.status.set(summary)
        if not self.control.stop.is_set():
            self.progress(1)
        self.timing.config(text=f"{int(time.monotonic() - self.started)}s elapsed")
        if deep and not self.control.stop.is_set():
            self.results()
        elif (
            self.app.notify.get()
            and not self.control.stop.is_set()
            and (not watch or self.counts["Saved"] or self.counts["Failed"])
        ):
            self.notify(summary)

    def notify(self, summary):
        import winsound

        try:
            winsound.MessageBeep(
                winsound.MB_ICONEXCLAMATION if self.counts["Failed"] else winsound.MB_OK
            )
        except RuntimeError:
            pass
        tip = tk.Toplevel(self.app)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        ttk.Label(tip, text="nDisplay Render Manager\n" + summary, padding=17).pack()
        tip.update_idletasks()
        tip.geometry(
            f"+{tip.winfo_screenwidth() - tip.winfo_reqwidth() - 24}+{tip.winfo_screenheight() - tip.winfo_reqheight() - 72}"
        )
        tip.bind("<Button-1>", lambda e: tip.destroy())
        tip.after(6500, tip.destroy)
